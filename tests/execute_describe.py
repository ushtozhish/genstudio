"""Реальное выполнение графа «Промпт с референса (JSON)» в ComfyUI на CPU с крошечной моделью архитектуры Qwen3.5 VL.

Запуск:  <venv ComfyUI>/bin/python tests/execute_describe.py [--comfy /path/to/ComfyUI]
Проверяет механику целиком на настоящих узлах ComfyUI:
  * крошечная случайная Qwen3.5 (языковая часть + визуальный энкодер) сохраняется в раскладке ключей Comfy/HF
    (model.language_model.*, model.visual.*), режется на 2 шарда и склеивается downloader.merge_safetensors —
    так же, как загрузчик собирает 4B/9B «без цензуры»;
  * describe.check_keys принимает склеенный файл; CLIPLoader (type stable_diffusion) узнаёт в нём Qwen3.5;
  * TextGenerateV2 получает картинку (images.image1) и системный промпт, генерирует текст;
  * PreviewAny кладёт текст в историю: describe.text_from_history достаёт его из outputs так же, как из /history.
Размеры тензоров уменьшены подменой таблиц QWEN35_MODELS / QWEN35_VISION_DEFAULTS (только в этом процессе) —
код загрузчика и узлов не трогается. Текст случайной модели — бессмыслица; проверяется путь, а не качество.
"""
import argparse
import asyncio
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ap = argparse.ArgumentParser()
ap.add_argument("--comfy", default="/home/claude/comfy")
args = ap.parse_args()
sys.path.insert(0, ROOT)
from genstudio import describe as D  # noqa: E402
from genstudio import workflows as wf  # noqa: E402
from genstudio.downloader import merge_safetensors  # noqa: E402

TMP = tempfile.mkdtemp(prefix="gs_describe_exec_")
MODELS, OUTPUT, INPUT = (os.path.join(TMP, d) for d in ("models", "output", "input"))
os.makedirs(os.path.join(MODELS, "text_encoders"))
os.makedirs(OUTPUT)
os.makedirs(INPUT)

sys.path.insert(0, args.comfy)
os.chdir(args.comfy)
sys.argv = [sys.argv[0], "--cpu", "--disable-all-custom-nodes"]
import comfy.options  # noqa: E402
comfy.options.enable_args_parsing()
import folder_paths  # noqa: E402
for k in list(folder_paths.folder_names_and_paths.keys()):
    pths, exts = folder_paths.folder_names_and_paths[k]
    folder_paths.folder_names_and_paths[k] = ([os.path.join(MODELS, os.path.basename(p)) for p in pths
                                               if p.startswith(folder_paths.models_dir)], exts)
folder_paths.set_output_directory(OUTPUT)
folder_paths.set_input_directory(INPUT)
import logging  # noqa: E402
logging.getLogger().setLevel(logging.ERROR)
import torch  # noqa: E402
import nodes  # noqa: E402
import execution  # noqa: E402
import comfy.ops  # noqa: E402
import comfy.utils  # noqa: E402
import comfy.text_encoders.qwen35 as q35  # noqa: E402
from PIL import Image  # noqa: E402
asyncio.run(nodes.init_extra_nodes(init_custom_nodes=False, init_api_nodes=False))

# --- крошечная Qwen3.5: hidden 64 (sd.py по ширине input_layernorm ≠ 1024/2560/4096/5120 считает её «2B»)
TINY = dict(hidden_size=64, intermediate_size=128, num_hidden_layers=4, num_attention_heads=2, num_key_value_heads=1,
            head_dim=32, linear_num_key_heads=2, linear_num_value_heads=2, linear_key_head_dim=16,
            linear_value_head_dim=16, mrope_section=[2, 1, 1])
q35.QWEN35_MODELS["qwen35_2b"] = dict(TINY)
q35.QWEN35_VISION_DEFAULTS.update(hidden_size=32, num_heads=2, intermediate_size=64, depth=1)

results = []
SEEN = []
_orig_pre = q35.Qwen35.preprocess_embed


def _count_pre(self, embed, device):
    SEEN.append((embed.get("type"), tuple(embed["data"].shape)))
    return _orig_pre(self, embed, device)


q35.Qwen35.preprocess_embed = _count_pre
torch.manual_seed(0)
cls = type("TinyQwen35", (q35.Qwen35,), {"model_type": "qwen35_2b"})
tiny = cls({}, torch.float32, "cpu", comfy.ops.disable_weight_init)
for name, p in tiny.named_parameters():
    if name.endswith("A_log"):
        torch.nn.init.uniform_(p, 0.0, 1.0)
    else:
        torch.nn.init.normal_(p, std=0.02)
sd = {}
for k, v in tiny.state_dict().items():
    nk = "model.language_model." + k[len("model."):] if k.startswith("model.") else "model." + k  # visual.* → model.visual.*
    sd[nk] = v.detach().to(torch.bfloat16).contiguous()
keys = sorted(sd)
half = len(keys) // 2
shards = []
for i, part in enumerate((keys[:half], keys[half:])):
    sp = os.path.join(TMP, f"model-0000{i + 1}-of-00002.safetensors")
    comfy.utils.save_torch_file({k: sd[k] for k in part}, sp, metadata={"format": "pt"})
    shards.append(sp)
from pathlib import Path  # noqa: E402
merged = Path(MODELS) / "text_encoders" / "tiny_qwen35_vl.safetensors"
merge_safetensors([Path(s) for s in shards], merged)
back = comfy.utils.load_torch_file(str(merged))
same = set(back) == set(sd) and all(torch.equal(back[k], sd[k]) for k in sd)
results.append((f"склейка 2 шардов → один файл: {len(back)} тензоров, байты совпадают", same, ""))
reason = D.check_keys(D.header_keys(merged))
results.append(("check_keys: Qwen3.5 + визуальная часть" + (f" — {reason}" if reason else ""), reason == "", ""))
no_vis = {k for k in back if not k.startswith("model.visual.")}
results.append(("check_keys отклоняет файл без визуальной части", D.check_keys(no_vis) != "", ""))

Image.new("RGB", (96, 64), (200, 120, 40)).save(os.path.join(INPUT, "ref.png"))
cat_file = wf.load_catalog()["models"]
installed = {"qwen35_2b_abliterated": merged.name}
keys_sel = ["lighting", "color_grading"]
prompt, out_node = wf.build_describe({"variant": "2b_free", "system_prompt": D.system_prompt(keys_sel, "brief"),
                                      "prompt": D.user_prompt("", "brief"), "max_length": 12, "seed": 3,
                                      "temperature": 0.6, "megapixels": 0.05},
                                     {"image": "ref.png"}, installed)
ok, *rest = asyncio.run(execution.validate_prompt("t", prompt, None))
results.append(("validate_prompt графа описания", ok, "" if ok else str(rest)[:800]))


class _S:
    client_id = None
    last_node_id = None

    def send_sync(self, *a, **k):
        pass


if ok:
    ex = execution.PromptExecutor(_S(), cache_type=False, cache_args={"lru": 0, "ram": 0, "ram_inactive": 0})
    ex.execute(prompt, "describe_1", {}, [out_node])
    results.append(("выполнение: CLIPLoader → TextGenerateV2 (картинка) → PreviewAny", ex.success,
                    "" if ex.success else str(ex.status_messages)[-1500:]))
    results.append((f"картинка прошла через визуальный энкодер: {SEEN[:1]}",
                    any(t == "image" for t, _s in SEEN), ""))
    hist = getattr(ex, "history_result", None) or {}
    outs = hist.get("outputs") or {}
    txt = D.text_from_history({"outputs": outs}, out_node)
    results.append((f"текст в истории: outputs[{out_node}] = {str(outs.get(out_node))[:80]!r}",
                    isinstance(txt, str), ""))
    obj, how = D.parse_json(txt or "")
    results.append((f"разбор ответа случайной модели: {how} (ожидаемо не JSON → повтор/показ как есть)",
                    obj is None or isinstance(obj, dict), ""))
    # модель действительно Qwen3.5 из склеенного файла (а не что-то другое)
    clip = nodes.CLIPLoader().load_clip(merged.name, "stable_diffusion")[0]
    tok_name = type(clip.tokenizer).__mro__[1].__name__
    results.append((f"CLIPLoader → токенизатор {tok_name}", "Qwen35" in tok_name, ""))

# «Правка словами»: тот же граф без картинки (text_only) — текст доходит до истории, визуальный энкодер не вызывается
if ok:
    SEEN.clear()
    cur = D.pretty({"subject": {"summary": "woman"}, "lighting": {"key": "softbox"}})
    p2, out2 = wf.build_describe({"variant": "2b_free", "text_only": True, "system_prompt": D.edit_system_prompt(
        ["subject", "lighting"]), "prompt": D.edit_user_prompt(cur, "свет — закат"), "max_length": 10, "seed": 4,
        "temperature": 0.3}, {}, installed)
    ok2, *rest2 = asyncio.run(execution.validate_prompt("t2", p2, None))
    ex2 = execution.PromptExecutor(_S(), cache_type=False, cache_args={"lru": 0, "ram": 0, "ram_inactive": 0})
    if ok2:
        ex2.execute(p2, "describe_edit_1", {}, [out2])
    txt2 = D.text_from_history({"outputs": (getattr(ex2, "history_result", None) or {}).get("outputs") or {}}, out2)
    results.append(("правка словами: TextGenerateV2 без картинки → PreviewAny → текст в истории",
                    ok2 and ex2.success and isinstance(txt2, str) and not SEEN,
                    "" if ok2 and ex2.success else str(rest2 or ex2.status_messages)[-1200:]))

# «Улучшить промпт»: системный промпт инженера (с примерами) → текст в истории; clean_prompt не падает на мусоре
if ok:
    from genstudio import enhance as EN
    _st = EN.style_for({"id": "z_image", "name": "Z-Image", "kind": "image", "prompt_style": {"family": "photo_nl",
                                                                                            "max_words": 200}},
                       {"inputs": ["prompt", "negative"]})
    p3, out3 = wf.build_describe({"variant": "2b_free", "text_only": True, "system_prompt": EN.write_system_prompt(_st),
                                  "prompt": EN.write_user_prompt("девушка на крыше"), "max_length": 10, "seed": 5,
                                  "temperature": 0.7}, {}, installed)
    ex3 = execution.PromptExecutor(_S(), cache_type=False, cache_args={"lru": 0, "ram": 0, "ram_inactive": 0})
    ex3.execute(p3, "enhance_1", {}, [out3])
    t3 = D.text_from_history({"outputs": (getattr(ex3, "history_result", None) or {}).get("outputs") or {}}, out3)
    chk = EN.parse_check(t3 or "", "draft")
    results.append(("улучшить промпт: WRITE → текст в истории, разбор проверки устойчив", ex3.success and
                    isinstance(t3, str) and chk["prompt"] == "draft", "" if ex3.success else str(ex3.status_messages)[-800:]))

nok = 0
for label, good, msg in results:
    print(("OK   " if good else "FAIL ") + label + ("" if good or not msg else "\n     " + msg))
    nok += not good
print(f"\n{len(results) - nok}/{len(results)} OK")
sys.exit(1 if nok else 0)
