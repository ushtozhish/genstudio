"""Заглушка контракта workflows.py (агент WF) — только для тестов APP."""
import json
import math
from pathlib import Path

_CAT = Path(__file__).with_name("stub_catalog.json")
FPS = {"wan22_ti2v_5b": 24, "wan22_14b": 16}


def load_catalog():
    return json.loads(_CAT.read_text("utf-8"))


def list_modes(model_id):
    if model_id == "wan22_ti2v_5b":
        d = {"width": 1280, "height": 704, "steps": 20, "cfg": 5.0, "fps": 24}
        return [
            {"id": "t2v", "title": "Текст → видео", "inputs": ["prompt", "negative"], "is_video": True, "defaults": d},
            {"id": "t2i", "title": "Текст → фото", "inputs": ["prompt", "negative"], "is_video": False, "defaults": d},
            {"id": "i2v", "title": "Кадр → видео", "inputs": ["prompt", "negative", "start_image"], "is_video": True, "defaults": d},
            {"id": "depth", "title": "Глубина/контур", "inputs": ["prompt", "negative", "control_video", "ref_image"], "is_video": True,
             "defaults": d, "requires_files": ["fun_control_5b"]},
            {"id": "flf", "title": "Первый + последний кадр", "inputs": ["prompt", "start_image", "end_image"], "is_video": True, "defaults": d},
        ]
    if model_id == "wan22_14b":
        return [{"id": "t2v", "title": "Текст → видео", "inputs": ["prompt", "negative"], "is_video": True,
                 "defaults": {"width": 832, "height": 480, "steps": 20, "cfg": 3.5, "fps": 16}}]
    if model_id == "flux_krea":
        return [{"id": "t2i", "title": "Текст → фото", "inputs": ["prompt"], "is_video": False,
                 "defaults": {"width": 1024, "height": 1024, "steps": 28, "cfg": 1.0}}]
    raise KeyError(model_id)


def frames_for(model_id, seconds):
    fps = FPS.get(model_id, 16)
    n = max(1, int(round(float(seconds) * fps)))
    return 4 * math.ceil((n - 1) / 4) + 1


def build_prompt(model_id, mode_id, params, files, installed_files):
    if "wan22_5b_fp16" not in installed_files and model_id == "wan22_ti2v_5b":
        raise KeyError("model not installed")
    p = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": params.get("model_file") or installed_files.get("wan22_5b_fp16", "x"), "weight_dtype": "default"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": params.get("prompt", ""), "clip": ["1", 0]}},
        "3": {"class_type": "KSampler", "inputs": {"steps": params.get("steps"), "seed": params.get("seed"),
                                                   "frames": params.get("frames"), "w": params.get("width"), "h": params.get("height")}},
        "9": {"class_type": "SaveVideo" if params.get("frames", 1) > 1 else "SaveImage",
              "inputs": {"filename_prefix": "GenStudio/" + model_id, "images": ["3", 0]}},
    }
    for k, v in files.items():
        p["f_" + k] = {"class_type": "LoadImage", "inputs": {"image": v}}
    for i, l in enumerate(params.get("loras") or []):
        p[f"l{i}"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": l["file"], "strength_model": l["strength"]}}
    return p
