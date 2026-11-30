"""Проверка всех графов workflows.py валидатором самого ComfyUI (CPU, фиктивные файлы моделей).

Запуск:  <venv с зависимостями ComfyUI>/bin/python tests/validate_comfy.py [--comfy /path/to/ComfyUI] [--execute-video]
Создаёт временную папку моделей с пустыми файлами нужных имён, папку input с картинкой/видео,
инициализирует узлы ComfyUI (nodes.init_extra_nodes) и вызывает execution.validate_prompt
для каждой модели × режима × варианта, плюс пути с пользовательскими LoRA и своим файлом модели.
"""
import argparse
import asyncio
import json
import shutil
import os
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

ap = argparse.ArgumentParser()
ap.add_argument("--comfy", default="/home/claude/comfy")
ap.add_argument("--execute-video", action="store_true", help="реально выполнить CreateVideo+SaveVideo на CPU")
args = ap.parse_args()
ARGS = args

sys.path.insert(0, ROOT)
from genstudio import workflows as wf  # noqa: E402

TMP = tempfile.mkdtemp(prefix="gs_validate_")
MODELS = os.path.join(TMP, "models")
INPUT = os.path.join(TMP, "input")
OUTPUT = os.path.join(TMP, "output")
os.makedirs(INPUT)
os.makedirs(OUTPUT)

cat = wf.load_catalog()
installed = {}
for fid, f in cat["files"].items():
    d = os.path.join(MODELS, f["dir"])
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, f["filename"]), "wb").close()
    installed[fid] = f["filename"]
# пользовательские файлы (LoRA, свой чекпойнт/диффузионная модель)
CUSTOM = {"loras": ["my_style_lora.safetensors", "my_detail_lora.safetensors"],
          "diffusion_models": ["my_finetune.safetensors", "my_finetune_low.safetensors"],
          "checkpoints": ["my_finetune_ckpt.safetensors"]}
for d, names in CUSTOM.items():
    os.makedirs(os.path.join(MODELS, d), exist_ok=True)
    for n in names:
        open(os.path.join(MODELS, d, n), "wb").close()

# входные файлы: настоящие PNG и MP4
from PIL import Image  # noqa: E402
Image.new("RGB", (64, 48), (120, 30, 200)).save(os.path.join(INPUT, "start.png"))
Image.new("RGB", (64, 48), (20, 130, 200)).save(os.path.join(INPUT, "end.png"))
Image.new("RGB", (64, 48), (128, 128, 128)).save(os.path.join(INPUT, "depth.png"))
import av  # noqa: E402
import numpy as np  # noqa: E402
with av.open(os.path.join(INPUT, "depth.mp4"), "w") as c:
    s = c.add_stream("libx264", rate=24)
    s.width, s.height, s.pix_fmt = 64, 48, "yuv420p"
    for i in range(10):
        fr = av.VideoFrame.from_ndarray(np.full((48, 64, 3), i * 20, np.uint8), format="rgb24")
        for p in s.encode(fr):
            c.mux(p)
    for p in s.encode():
        c.mux(p)

# ---- ComfyUI
sys.path.insert(0, args.comfy)
os.chdir(args.comfy)
sys.argv = [sys.argv[0], "--cpu", "--disable-all-custom-nodes"]
import comfy.options  # noqa: E402
comfy.options.enable_args_parsing()
import folder_paths  # noqa: E402
for k in list(folder_paths.folder_names_and_paths.keys()):
    paths, exts = folder_paths.folder_names_and_paths[k]
    folder_paths.folder_names_and_paths[k] = ([os.path.join(MODELS, os.path.basename(p)) for p in paths
                                               if p.startswith(folder_paths.models_dir)], exts)
folder_paths.set_input_directory(INPUT)
folder_paths.set_output_directory(OUTPUT)
import logging  # noqa: E402
logging.getLogger().setLevel(logging.ERROR)
import nodes  # noqa: E402
asyncio.run(nodes.init_extra_nodes(init_custom_nodes=False, init_api_nodes=False))
import execution  # noqa: E402

FILES = {"start_image": "start.png", "end_image": "end.png", "control_video": "depth.mp4",
         "ref_image": "start.png", "ref_image_1": "start.png", "control_image": "depth.png"}


def validate(prompt):
    r = asyncio.run(execution.validate_prompt("t", prompt, None))
    ok = r[0]
    return ok, (r[1], r[3]) if not ok else None


results = []


def run(label, model_id, mode_id, params, files=FILES, inst=installed):
    try:
        p = wf.build_prompt(model_id, mode_id, dict(params), dict(files), inst)
    except Exception as e:  # noqa: BLE001
        results.append((label, False, "build: " + repr(e)))
        return None
    try:
        ok, err = validate(p)
    except Exception:  # noqa: BLE001
        results.append((label, False, "validate crash: " + traceback.format_exc()[-800:]))
        return None
    results.append((label, ok, "" if ok else json.dumps(err, ensure_ascii=False, default=str)[:1500]))
    return p


for m in cat["models"]:
    mid = m["id"]
    modes = wf.list_modes(mid)
    if not m.get("supported", True):
        results.append((f"{mid}: unsupported (ожидаемо)", not modes, ""))
        continue
    for md in modes:
        base = {"prompt": "a red fox running through snow, cinematic", "seed": 123}
        if md["is_video"]:
            base["seconds"] = 2
        for v in m["variants"]:
            run(f"{mid}/{md['id']}/{v['id']}", mid, md["id"], dict(base, variant=v["id"]))
        # опции-ускорители выкл/вкл
        for opt in md.get("options", []):
            if opt.get("type") == "bool":
                run(f"{mid}/{md['id']}/{opt['id']}=off", mid, md["id"], dict(base, **{opt["id"]: False}))
                run(f"{mid}/{md['id']}/{opt['id']}=on", mid, md["id"], dict(base, **{opt["id"]: True}))
        # LoRA + свой файл модели
        mf = "my_finetune_ckpt.safetensors" if mid in ("sdxl", "ltx23") else "my_finetune.safetensors"
        extra = {"loras": [{"file": "my_style_lora.safetensors", "strength": 0.8},
                           {"file": "my_detail_lora.safetensors", "strength": 0.5, "target": "low"}],
                 "model_file": mf}
        if mid == "wan22_14b":
            extra["model_file_low"] = "my_finetune_low.safetensors"
        run(f"{mid}/{md['id']}/loras+model_file", mid, md["id"], dict(base, **extra))
        run(f"{mid}/{md['id']}/720p", mid, md["id"], dict(base, width=md["presets"]["720p"][0],
                                                         height=md["presets"]["720p"][1]))

# результат из «Задач», перетащенный в зону файла: LoadImage/LoadVideo читают «<путь в output> [output]» без загрузки
os.makedirs(os.path.join(OUTPUT, "GenStudio"), exist_ok=True)
shutil.copy(os.path.join(INPUT, "start.png"), os.path.join(OUTPUT, "GenStudio", "prev_00001_.png"))
shutil.copy(os.path.join(INPUT, "depth.mp4"), os.path.join(OUTPUT, "GenStudio", "prev_00002_.mp4"))
run("dnd: wan22_ti2v_5b/i2v start_image из output", "wan22_ti2v_5b", "i2v", {"prompt": "x", "seconds": 1},
    {"start_image": "GenStudio/prev_00001_.png [output]"})
run("dnd: wan22_ti2v_5b/depth control_video из output", "wan22_ti2v_5b", "depth", {"prompt": "x", "seconds": 1},
    {"control_video": "GenStudio/prev_00002_.mp4 [output]"})
run("dnd: flux2_klein_4b/ref пример из output", "flux2_klein_4b", "ref", {"prompt": "x"},
    {"ref_image_1": "GenStudio/prev_00001_.png [output]", "ref_image_2": "start.png"})
# Wan 5B depth: картинка вместо видео, canny, ref_image отсутствует
run("wan22_ti2v_5b/depth/control_image", "wan22_ti2v_5b", "depth", {"prompt": "x", "seconds": 1},
    {"control_image": "depth.png"})
run("wan22_ti2v_5b/depth/canny+ref", "wan22_ti2v_5b", "depth",
    {"prompt": "x", "seconds": 1, "control_preprocess": "canny"}, {"control_video": "depth.mp4", "ref_image": "start.png"})
# Референсы / пример: все режимы управления × обработка примера × (видео | фото) + ref-режимы с 1..N примерами
for m in cat["models"]:
    for md in wf.list_modes(m["id"]):
        ref = md.get("reference")
        if not ref:
            continue
        mid, mode = m["id"], md["id"]
        base = {"prompt": "the same pose, a knight in armor", "seed": 7}
        if md["is_video"]:
            base["seconds"] = 1
        if ref["kind"] == "control":
            pre = next(o for o in md["options"] if o["id"] == "control_preprocess")
            for choice, _t in pre["choices"]:
                for src in ref["roles"]:
                    fl = {src: "depth.mp4" if src == "control_video" else "depth.png"}
                    run(f"{mid}/{mode}/{choice}/{src}", mid, mode, dict(base, control_preprocess=choice), fl)
                    if src == "control_video" and "start_image?" in md["inputs"]:
                        run(f"{mid}/{mode}/{choice}/{src}+start", mid, mode, dict(base, control_preprocess=choice),
                            dict(fl, start_image="start.png"))
            for o in md["options"]:
                if o["id"] == "ref_size":
                    run(f"{mid}/{mode}/ref_size=custom/pose", mid, mode,
                        dict(base, control_preprocess="pose", ref_size="custom", width=832, height=480),
                        {"control_image": "start.png"})
            for v in m["variants"]:
                run(f"{mid}/{mode}/depth/{v['id']}", mid, mode, dict(base, control_preprocess="depth", variant=v["id"]),
                    {ref["roles"][0]: "depth.mp4" if ref["roles"][0] == "control_video" else "depth.png"})
        else:
            many = {f"ref_image_{i}": ("start.png" if i % 2 else "end.png") for i in range(1, ref["max"] + 1)}
            run(f"{mid}/{mode}/refs={ref['max']}", mid, mode, dict(base), many)
            run(f"{mid}/{mode}/refs=1+gap", mid, mode, dict(base), {"ref_image_2": "end.png"})
            if any(o["id"] == "ref_size" for o in md["options"]):
                run(f"{mid}/{mode}/ref_size=custom", mid, mode, dict(base, ref_size="custom", width=768, height=1024),
                    {"ref_image_1": "start.png", "ref_image_2": "end.png"})
            if any(o["id"] == "ref_strength" for o in md["options"]):
                run(f"{mid}/{mode}/strength=0.6", mid, mode, dict(base, ref_strength=0.6), {"ref_image_1": "start.png"})

# Предпросмотр карты (только обработка примера)
for kind in ("pose", "depth", "canny"):
    for src, fn in (("control_video", "depth.mp4"), ("control_image", "start.png")):
        label = f"preview/{kind}/{src}"
        try:
            p = wf.build_preprocess(kind, {src: fn}, {"frames": 9}, installed)
            ok, err = validate(p)
            results.append((label, ok, "" if ok else json.dumps(err, ensure_ascii=False, default=str)[:1500]))
        except Exception as e:  # noqa: BLE001
            results.append((label, False, repr(e)))

run("wan22_ti2v_5b/t2v/weight_dtype_fp8", "wan22_ti2v_5b", "t2v", {"prompt": "x", "seconds": 1, "weight_dtype": "fp8_e4m3fn"})
run("ideogram4/t2i/quality", "ideogram4", "t2i", {"prompt": "poster", "quality": "quality"})

# «Вшить LoRA в модель»: граф загрузчик → LoRA → ModelSave/CheckpointSave для каждой модели × варианта × части
BAKE_LORAS = [{"file": "my_style_lora.safetensors", "strength": 0.8},
              {"file": "my_detail_lora.safetensors", "strength": 0.5, "target": "low"}]
for m in cat["models"]:
    mid = m["id"]
    for v in m.get("variants") or [{"id": None}]:
        info = wf.bake_info(mid, v["id"])
        if not info["supported"]:
            results.append((f"bake {mid}/{v['id']}: недоступно (ожидаемо) — {info['reason'][:50]}",
                            mid in wf.BAKE_BLOCKED or not m.get("supported", True) or not m.get("variants")
                            or m.get("kind") == "describe", ""))
            continue
        for part in info["parts"]:
            try:
                p, saves = wf.build_bake(mid, v["id"], part["id"], BAKE_LORAS, installed, f"GenStudio_bake/t_{mid}")
            except Exception as e:  # noqa: BLE001
                results.append((f"bake {mid}/{v['id']}/{part['id']}", False, "build: " + repr(e)))
                continue
            kinds = {n["class_type"] for n in p.values()}
            want = "CheckpointSave" if part["loader"] != "unet" else "ModelSave"
            okk, err = validate(p)
            exp_slots = {"high", "low"} if "high" in part["files"] else {"main"}
            good = okk and want in kinds and set(saves) == exp_slots and all(
                n["inputs"].get("weight_dtype", "default") == "default" for n in p.values()
                if n["class_type"] == "UNETLoader")
            results.append((f"bake {mid}/{v['id']}/{part['id']} -> {want} {sorted(saves)}", good,
                            "" if okk else json.dumps(err, ensure_ascii=False, default=str)[:1500]))
            if "high" in part["files"]:
                for slot in ("high", "low"):
                    p1, s1 = wf.build_bake(mid, v["id"], part["id"], BAKE_LORAS, installed, "GenStudio_bake/t1",
                                           only_slots=[slot])
                    ok1, err1 = validate(p1)
                    results.append((f"bake {mid}/{v['id']}/{part['id']}/only {slot}",
                                    ok1 and list(s1) == [slot] and
                                    sum(n["class_type"] == "UNETLoader" for n in p1.values()) == 1, str(err1)[:800]))
                p2, s2 = wf.build_bake(mid, v["id"], part["id"], [{"file": "my_style_lora.safetensors",
                                                                   "target": "high"}], installed, "GenStudio_bake/t2")
                ok2, err2 = validate(p2)
                results.append((f"bake {mid}/{v['id']}/{part['id']}/only-high-lora", ok2 and list(s2) == ["high"],
                                str(err2)[:800]))
# вшивание в свои веса (base_override) и SDXL: LoRA и в энкодер
p, _s = wf.build_bake("wan22_ti2v_5b", "fp16", "main", BAKE_LORAS[:1], installed, "GenStudio_bake/ov",
                      base_override={"main": "my_finetune.safetensors"})
okk, err = validate(p)
results.append(("bake wan5b base_override", okk, str(err)[:800]))
p, _s = wf.build_bake("sdxl", "fp16", "main", BAKE_LORAS, installed, "GenStudio_bake/sdxl")
results.append(("bake sdxl uses LoraLoader (model+clip)", any(n["class_type"] == "LoraLoader" for n in p.values()), ""))
for label, args_ in [("expect-error: bake LTX-2.3", ("ltx23", "dev_fp8", "main", BAKE_LORAS)),
                     ("expect-error: bake без LoRA", ("wan22_ti2v_5b", "fp16", "main", [])),
                     ("expect-error: bake 14B, LoRA не в ту часть", ("wan22_14b", "fp8", "t2v",
                                                                     [{"file": "my_style_lora.safetensors", "target": "x"}])),
                     ("expect-error: bake без файла модели", ("qwen_image", "bf16", "main", BAKE_LORAS))]:
    try:
        wf.build_bake(*args_, installed if "без файла" not in label else {}, "GenStudio_bake/e")
        results.append((label, False, "ошибки не было"))
    except wf.WorkflowError as e:
        results.append((label, True, str(e)[:80]))

# Ожидаемые отказы (понятные ошибки)
for label, mid, mode, params, files, inst in [
    ("expect-error: i2v без картинки", "wan22_ti2v_5b", "i2v", {"prompt": "x"}, {}, installed),
    ("expect-error: depth без файлов", "wan22_ti2v_5b", "depth", {"prompt": "x"}, {}, installed),
    ("expect-error: нет файлов модели", "wan22_ti2v_5b", "t2v", {"prompt": "x"}, {}, {}),
    ("expect-error: пустой промпт", "sdxl", "t2i", {"prompt": ""}, {}, installed),
    ("expect-error: HunyuanImage 3", "hunyuan_image3", "t2i", {"prompt": "x"}, {}, installed),
    ("expect-error: ref без примеров", "flux2_klein_4b", "ref", {"prompt": "x"}, {}, installed),
    ("expect-error: control без примера", "qwen_image", "control", {"prompt": "x"}, {}, installed),
    ("expect-error: pose без SDPose", "qwen_image", "control", {"prompt": "x", "control_preprocess": "pose"},
     {"control_image": "start.png"}, {k: v for k, v in installed.items() if k != "sdpose_wholebody_fp16"}),
    ("expect-error: неизвестная обработка", "wan22_ti2v_5b", "depth", {"prompt": "x", "control_preprocess": "blur"},
     {"control_image": "start.png"}, installed),
]:
    try:
        wf.build_prompt(mid, mode, params, files, inst)
        results.append((label, False, "ошибки не было"))
    except wf.WorkflowError as e:
        results.append((label, True, str(e)))

# Санити-проверка валидатора: несуществующая LoRA и неверный режим SaveVideo должны отклоняться
for label, mutate in [("validator rejects missing lora", lambda p: p),
                      ("validator rejects bad sampler", None)]:
    if mutate:
        p = wf.build_prompt("sdxl", "t2i", {"prompt": "x", "loras": [{"file": "nope.safetensors"}]}, {}, installed)
    else:
        p = wf.build_prompt("wan22_ti2v_5b", "t2v", {"prompt": "x"}, {}, installed)
        for n in p.values():
            if n["class_type"] == "KSampler":
                n["inputs"]["sampler_name"] = "no_such_sampler"
    ok, err = validate(p)
    results.append((label, not ok, ""))

# required_files
rf = wf.required_files("wan22_ti2v_5b", "depth")
results.append(("required_files wan5b/depth = " + ",".join(rf),
                set(rf) == {"wan22_fun_control_5b_bf16", "umt5_xxl_fp8", "wan22_vae"}, ""))
rf = wf.required_files("wan22_14b", "i2v", {"lightx2v": True})
results.append(("required_files wan14b/i2v+lightx2v = " + ",".join(rf), len(rf) == 6, ""))
rf = wf.required_files("qwen_image", "control", {"control_preprocess": "depth"})
results.append(("required_files qwen/control/depth = " + ",".join(rf),
                {"qwen_image_union_lora", "da3_mono_large"} <= set(rf) and "sdpose_wholebody_fp16" not in rf, ""))
rf = wf.required_files("ltx23", "control", {"control_preprocess": "canny"})
results.append(("required_files ltx23/control/canny = " + ",".join(rf),
                "ltx23_ic_union_lora" in rf and not set(rf) & {"da3_mono_large", "sdpose_wholebody_fp16"}, ""))

# «Промпт с референса (JSON)»: Qwen3.5 VL — LoadImage → ImageScaleToTotalPixels → CLIPLoader → TextGenerateV2 → PreviewAny
from genstudio import describe as D  # noqa: E402
_dm = next(m for m in cat["models"] if m["id"] == wf.DESCRIBE_MODEL)
for v in _dm["variants"]:
    for detail, keys in (("detailed", D.default_sections()), ("brief", ["lighting", "color_grading"])):
        label = f"describe/{v['id']}/{detail}/{len(D.normalize_sections(keys))} разделов"
        try:
            p, out_node = wf.build_describe({"variant": v["id"], "system_prompt": D.system_prompt(keys, detail),
                                             "prompt": D.user_prompt("тёплый свет", detail),
                                             "max_length": D.max_tokens(keys, detail), "seed": 5, "temperature": 0.6},
                                            {"image": "start.png"}, installed)
            ok, err = validate(p)
            kinds = [n["class_type"] for n in p.values()]
            good = ok and p[out_node]["class_type"] == "PreviewAny" and "TextGenerateV2" in kinds
            results.append((label + " -> " + ",".join(kinds), good,
                            "" if ok else json.dumps(err, ensure_ascii=False, default=str)[:1500]))
        except Exception as e:  # noqa: BLE001
            results.append((label, False, repr(e)))
for v in _dm["variants"]:   # «Правка словами»: только текст, без картинки
    p, out_node = wf.build_describe({"variant": v["id"], "text_only": True, "system_prompt": D.edit_system_prompt(["subject"]),
                                     "prompt": D.edit_user_prompt('{"subject": {"summary": "a"}}', "сделай закат"),
                                     "max_length": 600, "seed": 1, "temperature": 0.3}, {}, installed)
    ok, err = validate(p)
    kinds = [n["class_type"] for n in p.values()]
    results.append((f"describe_edit/{v['id']} -> " + ",".join(kinds),
                    ok and "LoadImage" not in kinds and p[out_node]["class_type"] == "PreviewAny", str(err)[:800]))
# «Улучшить промпт»: WRITE (текст / с картинкой) и CHECK для каждого семейства стиля
from genstudio import enhance as EN  # noqa: E402
for _mid in ("z_image_turbo", "anima", "sdxl", "wan22_ti2v_5b", "ideogram4"):
    _m = next(m for m in cat["models"] if m["id"] == _mid)
    _st = EN.style_for(_m, wf.list_modes(_mid)[0])
    for _img in (False, True):
        p, out_node = wf.build_describe({"variant": "4b_free", "text_only": not _img,
                                         "system_prompt": EN.write_system_prompt(_st),
                                         "prompt": EN.write_user_prompt("девушка на крыше", with_image=_img),
                                         "max_length": 500, "seed": 2, "temperature": 0.7},
                                        {"image": "start.png"} if _img else {}, installed)
        ok, err = validate(p)
        results.append((f"enhance/write/{_st['family']}/{'image' if _img else 'text'}", ok, str(err)[:800]))
    p, out_node = wf.build_describe({"variant": "4b_free", "text_only": True, "system_prompt": EN.check_system_prompt(_st),
                                     "prompt": EN.check_user_prompt("x", "y"), "max_length": 600, "seed": 3,
                                     "temperature": 0.2}, {}, installed)
    ok, err = validate(p)
    results.append((f"enhance/check/{_st['family']}", ok, str(err)[:800]))
p, _o = wf.build_describe({"variant": "2b", "temperature": 0, "te_device": "cpu"}, {"image": "start.png"}, installed)
ok, err = validate(p)
results.append(("describe greedy (sampling off) + te cpu", ok, str(err)[:800]))
try:
    wf.build_describe({"variant": "4b_free"}, {"image": "start.png"}, {})
    results.append(("expect-error: describe без файла модели", False, "ошибки не было"))
except wf.MissingFilesError as e:
    results.append(("expect-error: describe без файла модели -> " + ",".join(e.file_ids), True, ""))

if args.execute_video:
    # реальное выполнение CreateVideo + SaveVideo (как в наших графах) на CPU
    g = {"1": {"class_type": "LoadVideo", "inputs": {"file": "depth.mp4"}},
         "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
         "3": {"class_type": "CreateVideo", "inputs": {"images": ["2", 0], "fps": 24.0}},
         "4": {"class_type": "SaveVideo", "inputs": {"video": ["3", 0], "filename_prefix": "GenStudio/test",
                                                     "format": "mp4", "format.codec": "h264"}}}
    class _S:
        client_id = None
        last_node_id = None
        def send_sync(self, *a, **k):
            pass
    ok, err = validate(g)
    if ok:
        ex = execution.PromptExecutor(_S(), cache_type=False, cache_args={"lru": 0, "ram": 0, "ram_inactive": 0})
        ex.execute(g, "exec1", {}, ["4"])
        outs = []
        for r_, _d, fs in os.walk(OUTPUT):
            outs += [os.path.join(r_, f) for f in fs]
        results.append(("execute CreateVideo+SaveVideo mp4/h264 -> " + ",".join(os.path.relpath(o, OUTPUT) for o in outs),
                        any(o.endswith(".mp4") for o in outs), "" if ex.success else str(ex.status_messages)[-800:]))
    else:
        results.append(("execute video graph validate", False, str(err)))
    # реальное выполнение «Показать карту» для контуров (без моделей): видео → mp4, фото → png
    for src, fn in (("control_video", "depth.mp4"), ("control_image", "start.png")):
        g = wf.build_preprocess("canny", {src: fn}, {"frames": 9, "nonce": src}, installed)
        out_node = next(k for k, v in g.items() if v["class_type"] in ("SaveVideo", "SaveImage"))
        before = {os.path.join(r_, f) for r_, _d, fs in os.walk(OUTPUT) for f in fs}
        ex = execution.PromptExecutor(_S(), cache_type=False, cache_args={"lru": 0, "ram": 0, "ram_inactive": 0})
        ex.execute(g, "exec_" + src, {}, [out_node])
        new = {os.path.join(r_, f) for r_, _d, fs in os.walk(OUTPUT) for f in fs} - before
        want = ".mp4" if src == "control_video" else ".png"
        results.append((f"execute preview canny {src} -> " + ",".join(os.path.relpath(o, OUTPUT) for o in new),
                        ex.success and any(o.endswith(want) for o in new), "" if ex.success else str(ex.status_messages)[-800:]))

# текстовый энкодер на процессоре — для каждой модели в режиме по умолчанию
for _m in cat["models"]:
    _modes = wf.list_modes(_m["id"])
    if _modes:
        run(f"{_m['id']}:{_modes[0]['id']}:te_cpu", _m["id"], _modes[0]["id"], {"prompt": "a cat", "te_device": "cpu", "seconds": 1})

nok = 0
for label, ok, msg in results:
    print(("OK   " if ok else "FAIL ") + label + ("" if ok or not msg else "\n     " + msg))
    nok += (not ok)

print(f"\n{len(results) - nok}/{len(results)} OK")
sys.exit(1 if nok else 0)
