"""Реальное выполнение графа «Вшить LoRA» в ComfyUI на CPU с крошечной моделью Wan 2.2 5B-архитектуры.

Запуск:  <venv ComfyUI>/bin/python tests/execute_bake.py [--comfy /path/to/ComfyUI]
Проверяет механику целиком: UNETLoader → LoraLoaderModelOnly → ModelSave пишет
<output>/GenStudio_bake/<prefix>_main_00001_.safetensors; файл снова читается UNETLoader-ом как та же
архитектура, и вес изменился ровно на strength · up @ down (FP16), а для FP8 — с точностью округления FP8.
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
from genstudio import workflows as wf  # noqa: E402

TMP = tempfile.mkdtemp(prefix="gs_bake_exec_")
MODELS, OUTPUT = os.path.join(TMP, "models"), os.path.join(TMP, "output")
for d in ("diffusion_models", "loras"):
    os.makedirs(os.path.join(MODELS, d))
os.makedirs(OUTPUT)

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
import logging  # noqa: E402
logging.getLogger().setLevel(logging.ERROR)
import torch  # noqa: E402
import nodes  # noqa: E402
import execution  # noqa: E402
import comfy.sd  # noqa: E402
import comfy.utils  # noqa: E402
from comfy.ldm.wan.model import WanModel  # noqa: E402
asyncio.run(nodes.init_extra_nodes(init_custom_nodes=False, init_api_nodes=False))

torch.manual_seed(0)
tiny = WanModel(model_type="t2v", in_dim=48, out_dim=48, dim=128, ffn_dim=256, num_heads=1, num_layers=1,
                text_dim=4096, freq_dim=256, operations=comfy.ops.disable_weight_init)
for p in tiny.parameters():
    torch.nn.init.normal_(p, std=0.02)
sd = {k: v.detach().contiguous() for k, v in tiny.state_dict().items()}
KEY = "blocks.0.self_attn.q.weight"
results = []


class _S:
    client_id = None
    last_node_id = None

    def send_sync(self, *a, **k):
        pass


def run_case(label, dtype, tol):
    fname = f"tiny_wan5b_{label}.safetensors"
    comfy.utils.save_torch_file({k: v.to(dtype) if v.dtype.is_floating_point else v for k, v in sd.items()},
                                os.path.join(MODELS, "diffusion_models", fname))
    down = torch.randn(4, 128) * 0.05
    up = torch.randn(128, 4) * 0.05
    comfy.utils.save_torch_file({"diffusion_model.blocks.0.self_attn.q.lora_down.weight": down.to(torch.float16),
                                 "diffusion_model.blocks.0.self_attn.q.lora_up.weight": up.to(torch.float16)},
                                os.path.join(MODELS, "loras", f"tiny_lora_{label}.safetensors"))
    installed = {"wan22_ti2v_5b_fp16": fname}
    prompt, saves = wf.build_bake("wan22_ti2v_5b", "fp16", "main",
                                  [{"file": f"tiny_lora_{label}.safetensors", "strength": 0.75}], installed,
                                  f"GenStudio_bake/job_{label}")
    ok, *_rest = asyncio.run(execution.validate_prompt("t", prompt, None))
    if not ok:
        results.append((f"{label}: validate", False, str(_rest)[:800]))
        return
    out_node = next(k for k, v in prompt.items() if v["class_type"] == "ModelSave")
    ex = execution.PromptExecutor(_S(), cache_type=False, cache_args={"lru": 0, "ram": 0, "ram_inactive": 0})
    ex.execute(prompt, "bake_" + label, {}, [out_node])
    want = os.path.join(OUTPUT, "GenStudio_bake", f"job_{label}_main_00001_.safetensors")
    results.append((f"{label}: ModelSave -> {os.path.relpath(want, OUTPUT)}", ex.success and os.path.exists(want),
                    "" if ex.success else str(ex.status_messages)[-800:]))
    if not os.path.exists(want):
        return
    from genstudio import bake
    base_file = os.path.join(MODELS, "diffusion_models", fname)
    raw_dtype = bake.st_header(want)[next(k for k in bake.st_header(want) if k.endswith(KEY))]["dtype"]
    fixes = bake.dtype_fixes(want, base_file)
    final = os.path.join(MODELS, "diffusion_models", "genstudio_merged", f"merged_{label}.safetensors")
    os.makedirs(os.path.dirname(final), exist_ok=True)
    bake.restore_dtypes(bake.Path(want), bake.Path(final), fixes)
    results.append((f"{label}: движок сохранил {raw_dtype}, приведено к исходному типу ({len(fixes)} тензоров), "
                    f"размер {os.path.getsize(final)} vs исходный {os.path.getsize(base_file)}",
                    abs(os.path.getsize(final) - os.path.getsize(base_file)) < 64 * 1024, ""))
    out = comfy.utils.load_torch_file(final)
    k_out = next(k for k in out if k.endswith(KEY))
    results.append((f"{label}: префикс ключей {k_out.split(KEY)[0]!r}, dtype {out[k_out].dtype}",
                    out[k_out].dtype == dtype and all(v.dtype == sd[bake._norm_key(k)].to(dtype).dtype
                                                      for k, v in out.items() if bake._norm_key(k) in sd
                                                      and sd[bake._norm_key(k)].dtype.is_floating_point), ""))
    expect = (sd[KEY].to(dtype).float() + 0.75 * (up.half().float() @ down.half().float())).to(dtype).float()
    err = (out[k_out].float() - expect).abs().max().item()
    delta = (out[k_out].float() - sd[KEY].to(dtype).float()).abs().max().item()
    results.append((f"{label}: вес изменён на strength·up@down (макс. ошибка {err:.2e}, изменение {delta:.2e})",
                    err < tol and delta > 1e-4, ""))
    other = next(k for k in out if k.endswith("blocks.0.ffn.0.weight"))
    same = torch.equal(out[other].float(), sd["blocks.0.ffn.0.weight"].to(dtype).float())
    results.append((f"{label}: остальные веса не тронуты", same, ""))
    # готовый файл снова загружается как модель той же архитектуры (как «свои веса» в генерации)
    m = comfy.sd.load_diffusion_model(final)
    results.append((f"{label}: UNETLoader читает результат ({type(m.model).__name__})",
                    type(m.model).__name__ == "WAN22", ""))


run_case("fp16", torch.float16, 1e-3)
run_case("bf16", torch.bfloat16, 1e-2)
run_case("fp8", torch.float8_e4m3fn, 0.02)

nok = 0
for label, ok, msg in results:
    print(("OK   " if ok else "FAIL ") + label + ("" if ok or not msg else "\n     " + msg))
    nok += not ok
print(f"\n{len(results) - nok}/{len(results)} OK")
sys.exit(1 if nok else 0)
