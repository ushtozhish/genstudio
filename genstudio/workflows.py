"""Сборка API-промптов ComfyUI для моделей каталога GenStudio.

Контракт (см. SPEC.md):
    load_catalog() -> dict
    list_modes(model_id) -> list[dict]
    build_prompt(model_id, mode_id, params, files, installed_files) -> dict   # для POST /prompt
    frames_for(model_id, seconds) -> int
Дополнительно:
    snap_resolution(model_id, w, h) -> (w, h)
    required_files(model_id, mode_id, params=None, installed_files=None) -> list[file_id]
    pick_variant(model, hw) -> (variant_id, reason)      # из estimator, реэкспорт

Графы повторяют официальные шаблоны ComfyUI (comfyui_workflow_templates 0.11.x, ноябрь 2026):
узлы, сэмплеры, планировщики, шаги, CFG, shift — как в шаблонах; лишние вспомогательные узлы
(Primitive*/Switch/MathExpression/prompt-enhance) заменены вычисленными в Python значениями.

params (все необязательны, кроме prompt):
    prompt, negative, width, height, seconds | frames, steps, cfg, seed, fps,
    variant          — id варианта каталога (иначе берётся первый установленный),
    model_file       — свой файл диффузионной модели/чекпойнта той же архитектуры (имя как видит ComfyUI),
    model_file_low   — для Wan 14B: свой low-noise файл (model_file = high-noise),
    weight_dtype     — "default" | "fp8_e4m3fn" | "fp8_e4m3fn_fast" | "fp8_e5m2" (для UNETLoader),
    loras            — [{"file": "<имя lora>", "strength": 1.0, "target": "both|high|low"}],
    lightx2v / turbo / lightning — ускоряющие LoRA из каталога (если установлены),
    control_preprocess — "none" | "canny" (режим depth: контур из обычного видео/картинки),
    control_strength — не используется Wan Fun (зарезервировано),
    quality          — для Ideogram: "default" | "quality".
files: {"start_image", "end_image", "control_video", "control_image", "ref_image"} — имена в ComfyUI/input.
"""
from __future__ import annotations

import json
import math
import os
import random
from typing import Any

_CATALOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog.json")
_catalog_cache: dict | None = None

WAN_NEG = ("色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，"
           "丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，"
           "静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走")
LTX_NEG = "pc game, console game, video game, cartoon, childish, ugly"
SDXL_NEG = "lowres, blurry, out of focus, deformed, bad anatomy, extra limbs, mutated, watermark, text, logo, signature"

LTX_SIGMAS_1 = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
LTX_SIGMAS_2 = "0.85, 0.7250, 0.4219, 0.0"


class WorkflowError(Exception):
    """Понятная пользователю ошибка (текст на русском)."""


class MissingFilesError(WorkflowError):
    def __init__(self, file_ids: list[str]):
        self.file_ids = list(file_ids)
        super().__init__("Не установлены файлы модели: " + ", ".join(self.file_ids))


# ------------------------------------------------------------------ каталог
def load_catalog(path: str | None = None, reload: bool = False) -> dict:
    global _catalog_cache
    if path:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    if _catalog_cache is None or reload:
        with open(_CATALOG_PATH, encoding="utf-8") as f:
            _catalog_cache = json.load(f)
    return _catalog_cache


def _model(model_id: str) -> dict:
    for m in load_catalog().get("models", []):
        if m.get("id") == model_id:
            return m
    raise WorkflowError(f"Неизвестная модель: {model_id}")


# ------------------------------------------------------------------ правила моделей
# res_mult — кратность ширины/высоты; len_mult/len_base — длина = base + mult*k; fps — частота модели.
SPECS: dict[str, dict[str, Any]] = {
    "wan22_ti2v_5b": {"fps": 24, "len_mult": 4, "len_base": 1, "res_mult": 32, "max_frames": 241,
                      "presets": {"480p": (832, 480), "720p": (1280, 704)}},
    "wan22_14b": {"fps": 16, "len_mult": 4, "len_base": 1, "res_mult": 16, "max_frames": 161,
                  "presets": {"480p": (832, 480), "720p": (1280, 720)}},
    "ltx23": {"fps": 25, "len_mult": 8, "len_base": 1, "res_mult": 64, "max_frames": 481,
              "presets": {"480p": (896, 512), "720p": (1280, 704)}},
    "ltx25": {"fps": 24, "len_mult": 8, "len_base": 1, "res_mult": 64, "max_frames": 481,
              "presets": {"480p": (896, 512), "720p": (1280, 704)}},
    "hunyuan15": {"fps": 24, "len_mult": 4, "len_base": 1, "res_mult": 16, "max_frames": 241,
                  "presets": {"480p": (848, 480), "720p": (1280, 720)}},
    "minimax_h3": {"fps": 24, "len_mult": 17, "len_base": 5, "res_mult": 32, "max_frames": 362,
                   "presets": {"480p": (832, 480), "720p": (1344, 768)}},
    "krea2_turbo": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
    "flux2_dev": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
    "flux2_klein_4b": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
    "flux2_klein_9b": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
    "flux1_dev": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
    "qwen_image": {"res_mult": 16, "presets": {"1328": (1328, 1328), "1024": (1024, 1024), "480p": (832, 480),
                                               "720p": (1280, 720)}},
    "ideogram4": {"res_mult": 16, "min_res": 256, "presets": {"1024": (1024, 1024), "480p": (848, 480),
                                                              "720p": (1280, 720)}},
    "sdxl": {"res_mult": 8, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
}


def _spec(model_id: str) -> dict:
    if model_id not in SPECS:
        raise WorkflowError(f"Модель {model_id} не поддерживается для генерации")
    return SPECS[model_id]


def frames_for(model_id: str, seconds: float) -> int:
    """Число кадров для длительности seconds с учётом fps модели и шага длины.
    seconds <= 0 → 1 кадр (фото). Для MiniMax H3 минимум 5 кадров (5 + 17k)."""
    sp = _spec(model_id)
    if "fps" not in sp:
        return 1
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        seconds = 0.0
    if seconds <= 0:
        return 1
    base, mult = sp["len_base"], sp["len_mult"]
    raw = seconds * sp["fps"]
    k = max(1, int(round((raw - base) / mult))) if raw > base else 1
    n = base + mult * k
    mx = sp.get("max_frames")
    if mx and n > mx:
        n = base + mult * ((mx - base) // mult)
    return n


def snap_frames(model_id: str, frames: int) -> int:
    sp = _spec(model_id)
    if "fps" not in sp or frames <= 1:
        return 1
    base, mult = sp["len_base"], sp["len_mult"]
    k = max(0, int(round((frames - base) / mult)))
    if base == 1 and k == 0:
        k = 1
    n = base + mult * k
    mx = sp.get("max_frames")
    if mx and n > mx:
        n = base + mult * ((mx - base) // mult)
    return n


def snap_resolution(model_id: str, width: int, height: int) -> tuple[int, int]:
    sp = _spec(model_id)
    m = sp["res_mult"]
    lo = max(sp.get("min_res", m * 2), m)

    def s(v):
        v = int(round(float(v) / m)) * m
        return max(lo, min(v, 4096))
    return s(width), s(height)


# ------------------------------------------------------------------ режимы
_MODE_TITLES = {
    "t2v": "Текст → видео", "t2i": "Текст → фото", "i2v": "Кадр → видео",
    "depth": "Управление глубиной / контуром / позой", "flf": "Первый + последний кадр",
}


def _mode(mid, title_id, inputs, is_video, defaults, options=None, notes=None, needs_extra=None):
    d = {"id": title_id, "title": _MODE_TITLES[title_id], "inputs": inputs, "is_video": is_video,
         "defaults": defaults, "options": options or []}
    if notes:
        d["notes"] = notes
    if needs_extra:
        d["needs_extra"] = needs_extra
    sp = SPECS[mid]
    d["presets"] = {k: list(v) for k, v in sp["presets"].items()}
    d["res_multiple"] = sp["res_mult"]
    if is_video:
        d["fps"] = sp["fps"]
        d["length_rule"] = f"{sp['len_base']} + {sp['len_mult']}·k"
    return d


_OPT_LIGHTX2V = {"id": "lightx2v", "title": "Ускорение LightX2V (4 шага)", "type": "bool", "default": True,
                 "needs_extra": "lightx2v"}
_OPT_TURBO_MM = {"id": "turbo", "title": "Turbo LoRA (8 шагов)", "type": "bool", "default": True, "needs_extra": "turbo"}
_OPT_TURBO_F2 = {"id": "turbo", "title": "Turbo LoRA (8 шагов)", "type": "bool", "default": False, "needs_extra": "turbo"}
_OPT_LIGHTNING = {"id": "lightning", "title": "Lightning LoRA (8 шагов)", "type": "bool", "default": False,
                  "needs_extra": "lightning"}
_OPT_PREPROC = {"id": "control_preprocess", "title": "Подготовка управляющего видео", "type": "choice",
                "default": "none", "choices": [["none", "Уже карта глубины/контура/позы"],
                                               ["canny", "Сделать контур (Canny) из обычного видео"]]}
_OPT_IDEO_Q = {"id": "quality", "title": "Качество", "type": "choice", "default": "default",
               "choices": [["default", "Обычное (20 шагов)"], ["quality", "Высокое (48 шагов)"]]}


def list_modes(model_id: str) -> list[dict]:
    m = model_id
    W5 = {"width": 832, "height": 480, "steps": 20, "cfg": 5.0, "fps": 24, "seconds": 3, "negative": WAN_NEG}
    if m == "wan22_ti2v_5b":
        return [
            _mode(m, "t2v", ["prompt", "negative"], True, dict(W5)),
            _mode(m, "t2i", ["prompt", "negative"], False, dict(W5, width=1280, height=704, seconds=0)),
            _mode(m, "i2v", ["prompt", "negative", "start_image"], True, dict(W5)),
            _mode(m, "depth", ["prompt", "negative", "control_video|control_image", "ref_image?"], True, dict(W5),
                  options=[_OPT_PREPROC], needs_extra="fun_control",
                  notes="control_video — видео карты глубины/контура/позы; либо одна картинка control_image "
                        "(растягивается на всю длину). ref_image — необязательный референсный кадр."),
            _mode(m, "flf", ["prompt", "negative", "start_image", "end_image"], True, dict(W5, cfg=6.0),
                  needs_extra="fun_inpaint"),
        ]
    if m == "wan22_14b":
        D = {"width": 832, "height": 480, "steps": 4, "cfg": 1.0, "fps": 16, "seconds": 3, "negative": WAN_NEG,
             "steps_no_accel": 20, "cfg_no_accel": 3.5}
        return [
            _mode(m, "t2v", ["prompt", "negative"], True, dict(D), options=[_OPT_LIGHTX2V]),
            _mode(m, "t2i", ["prompt", "negative"], False, dict(D, width=1280, height=720, seconds=0),
                  options=[_OPT_LIGHTX2V]),
            _mode(m, "i2v", ["prompt", "negative", "start_image"], True, dict(D), options=[_OPT_LIGHTX2V]),
            _mode(m, "flf", ["prompt", "negative", "start_image", "end_image"], True, dict(D, cfg_no_accel=4.0),
                  options=[_OPT_LIGHTX2V]),
        ]
    if m in ("ltx23", "ltx25"):
        D = {"width": 896, "height": 512, "steps": 11, "cfg": 1.0, "fps": SPECS[m]["fps"], "seconds": 3,
             "negative": LTX_NEG, "fixed_steps": True}
        n = "Два прохода (8 шагов в половинном разрешении + 3 шага после апскейла латента); видео со звуком."
        return [_mode(m, "t2v", ["prompt", "negative"], True, dict(D), notes=n),
                _mode(m, "i2v", ["prompt", "negative", "start_image"], True, dict(D), notes=n)]
    if m == "hunyuan15":
        D = {"width": 848, "height": 480, "steps": 20, "cfg": 6.0, "fps": 24, "seconds": 3, "negative": ""}
        return [_mode(m, "t2v", ["prompt", "negative"], True, dict(D)),
                _mode(m, "i2v", ["prompt", "negative", "start_image"], True, dict(D))]
    if m == "minimax_h3":
        D = {"width": 832, "height": 480, "steps": 8, "cfg": 1.0, "fps": 24, "seconds": 3, "steps_no_accel": 20,
             "no_cfg": True}
        return [_mode(m, "t2v", ["prompt"], True, dict(D), options=[_OPT_TURBO_MM]),
                _mode(m, "i2v", ["prompt", "start_image"], True, dict(D), options=[_OPT_TURBO_MM])]
    if m == "krea2_turbo":
        return [_mode(m, "t2i", ["prompt"], False, {"width": 1024, "height": 1024, "steps": 8, "cfg": 1.0,
                                                    "no_cfg": True})]
    if m == "flux2_dev":
        return [_mode(m, "t2i", ["prompt"], False, {"width": 1024, "height": 1024, "steps": 20, "cfg": 4.0,
                                                    "cfg_is_guidance": True, "steps_turbo": 8},
                      options=[_OPT_TURBO_F2])]
    if m in ("flux2_klein_4b", "flux2_klein_9b"):
        return [_mode(m, "t2i", ["prompt"], False, {"width": 1024, "height": 1024, "steps": 4, "cfg": 1.0})]
    if m == "flux1_dev":
        return [_mode(m, "t2i", ["prompt"], False, {"width": 1024, "height": 1024, "steps": 20, "cfg": 3.5,
                                                    "cfg_is_guidance": True})]
    if m == "qwen_image":
        return [_mode(m, "t2i", ["prompt", "negative"], False, {"width": 1328, "height": 1328, "steps": 20, "cfg": 4.0,
                                                                "negative": "", "steps_turbo": 8},
                      options=[_OPT_LIGHTNING])]
    if m == "ideogram4":
        return [_mode(m, "t2i", ["prompt"], False, {"width": 1024, "height": 1024, "steps": 20, "cfg": 7.0},
                      options=[_OPT_IDEO_Q],
                      notes="Понимает обычный текст и структурированные JSON-промпты Ideogram.")]
    if m == "sdxl":
        return [_mode(m, "t2i", ["prompt", "negative"], False, {"width": 1024, "height": 1024, "steps": 25,
                                                                "cfg": 7.0, "negative": SDXL_NEG})]
    try:
        mm = _model(model_id)
        if not mm.get("supported", True):
            return []
    except WorkflowError:
        pass
    return []


def _mode_def(model_id: str, mode_id: str) -> dict:
    for md in list_modes(model_id):
        if md["id"] == mode_id:
            return md
    raise WorkflowError(f"Режим «{mode_id}» недоступен для модели {model_id}")


# ------------------------------------------------------------------ построитель графа
class _G:
    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self._n = 0

    def add(self, class_type: str, **inputs) -> str:
        self._n += 1
        nid = str(self._n)
        self.nodes[nid] = {"class_type": class_type, "inputs": inputs}
        return nid


def _o(nid: str, slot: int = 0) -> list:
    return [nid, slot]


class _Ctx:
    """Разрешение файлов каталога в имена ComfyUI с учётом варианта/переопределений."""

    def __init__(self, model_id: str, params: dict, installed: dict):
        self.model = _model(model_id)
        self.params = params
        self.installed = installed or {}
        self.variant = self._pick_variant()
        self.extras = {e["id"]: e for e in self.model.get("extras", [])}

    def _pick_variant(self) -> dict | None:
        vs = self.model.get("variants") or []
        want = self.params.get("variant")
        if want:
            for v in vs:
                if v["id"] == want:
                    return v
            raise WorkflowError(f"Неизвестный вариант «{want}» для {self.model['name']}")
        for v in vs:  # первый вариант, у которого установлены все «главные» файлы
            mains = v.get("main_files") or v.get("files", [])[:1]
            if all(f in self.installed for f in mains):
                return v
        return vs[0] if vs else None

    def has(self, fid: str) -> bool:
        return fid in self.installed

    def name(self, fid: str) -> str:
        if fid not in self.installed:
            raise MissingFilesError([fid])
        return self.installed[fid]

    def need(self, *fids: str) -> list[str]:
        miss = [f for f in fids if f not in self.installed]
        if miss:
            raise MissingFilesError(miss)
        return [self.installed[f] for f in fids]

    def first(self, *fids: str) -> str:
        """Первый установленный из кандидатов (иначе первый — для сообщения о недостающем файле)."""
        for f in fids:
            if f in self.installed:
                return f
        return fids[0]

    def vfile(self, *candidates: str) -> str:
        """Первый из кандидатов, входящих в файлы выбранного варианта."""
        vf = set((self.variant or {}).get("files", []))
        for c in candidates:
            if c in vf:
                return c
        return candidates[0]

    def weight_dtype(self) -> str:
        wd = self.params.get("weight_dtype") or (self.variant or {}).get("weight_dtype") or "default"
        if wd not in ("default", "fp8_e4m3fn", "fp8_e4m3fn_fast", "fp8_e5m2"):
            raise WorkflowError(f"Недопустимый weight_dtype: {wd}")
        return wd

    def extra_on(self, opt: str, default: bool) -> bool:
        """Опция ускоряющей LoRA включена и её файлы установлены."""
        v = self.params.get(opt)
        on = default if v is None else bool(v)
        if not on:
            return False
        ex = self.extras.get(opt)
        if ex is None:
            return False
        if v is None:  # по умолчанию включаем только если файлы есть
            return all(self.has(f) for f in ex["files"])
        return True


def _num(params: dict, key: str, default, cast=float):
    v = params.get(key)
    if v in (None, ""):
        return default
    try:
        return cast(v)
    except (TypeError, ValueError):
        raise WorkflowError(f"Неверное значение параметра {key}: {v!r}")


def _seed(params: dict) -> int:
    s = params.get("seed")
    if s in (None, "", -1, "-1", "random"):
        return random.randrange(0, 2 ** 50)
    try:
        return int(s) % (2 ** 64)
    except (TypeError, ValueError):
        raise WorkflowError(f"Неверный seed: {s!r}")


def _apply_loras(g: _G, model_ref: list, loras, target: str = "both", clip_ref: list | None = None):
    """Цепочка пользовательских LoRA. target фильтрует по полю lora["target"] (для Wan 14B high/low).
    clip_ref: если задан — используется LoraLoader (модель + текстовый энкодер, для SDXL)."""
    for lo in loras or []:
        if isinstance(lo, str):
            lo = {"file": lo}
        f = lo.get("file") or lo.get("name")
        if not f:
            continue
        t = lo.get("target", "both")
        if target != "both" and t not in ("both", target):
            continue
        st = float(lo.get("strength", 1.0))
        if clip_ref is not None:
            n = g.add("LoraLoader", model=model_ref, clip=clip_ref, lora_name=f, strength_model=st,
                      strength_clip=float(lo.get("strength_clip", st)))
            model_ref, clip_ref = _o(n, 0), _o(n, 1)
        else:
            n = g.add("LoraLoaderModelOnly", model=model_ref, lora_name=f, strength_model=st)
            model_ref = _o(n)
    if clip_ref is not None:
        return model_ref, clip_ref
    return model_ref


def _prefix(model_id: str, mode_id: str) -> str:
    return f"GenStudio/{model_id}_{mode_id}"


def _save_video(g: _G, images: list, fps: float, prefix: str, audio: list | None = None):
    cv = dict(images=images, fps=float(fps))
    if audio is not None:
        cv["audio"] = audio
    v = g.add("CreateVideo", **cv)
    g.add("SaveVideo", video=_o(v), filename_prefix=prefix, format="mp4", **{"format.codec": "h264"})


def _save_image(g: _G, images: list, prefix: str):
    g.add("SaveImage", images=images, filename_prefix=prefix)


def _img(g: _G, files: dict, key: str, required=True) -> list | None:
    name = (files or {}).get(key)
    if not name:
        if required:
            raise WorkflowError({"start_image": "Нужен стартовый кадр", "end_image": "Нужен последний кадр",
                                 "ref_image": "Нужен референсный кадр"}.get(key, f"Нужен файл {key}"))
        return None
    return _o(g.add("LoadImage", image=name))


# ------------------------------------------------------------------ общие параметры
def _common(model_id: str, mode_id: str, params: dict):
    md = _mode_def(model_id, mode_id)
    d = md["defaults"]
    w, h = snap_resolution(model_id, _num(params, "width", d["width"], int), _num(params, "height", d["height"], int))
    if md["is_video"]:
        if params.get("frames") not in (None, "", 0):
            frames = snap_frames(model_id, int(params["frames"]))
        else:
            frames = frames_for(model_id, _num(params, "seconds", d.get("seconds", 3), float))
        frames = max(frames, SPECS[model_id]["len_base"] + (SPECS[model_id]["len_mult"]
                                                            if SPECS[model_id]["len_base"] == 1 else 0))
    else:
        frames = 1
    prompt = str(params.get("prompt") or "").strip()
    if not prompt:
        raise WorkflowError("Введите промпт")
    neg = params.get("negative")
    if neg is None:
        neg = d.get("negative", "")
    return md, w, h, frames, prompt, str(neg), _seed(params)


# ------------------------------------------------------------------ Wan 2.2 5B
def _wan5b(mode_id, params, files, ctx: _Ctx):
    mid = "wan22_ti2v_5b"
    md, w, h, frames, prompt, neg, seed = _common(mid, mode_id, params)
    if mode_id == "t2i":
        frames = 1
    d = md["defaults"]
    steps = _num(params, "steps", d["steps"], int)
    cfg = _num(params, "cfg", d["cfg"])
    fps = _num(params, "fps", d["fps"])
    g = _G()
    if mode_id == "depth":
        unet_fid = "wan22_fun_control_5b_bf16"
    elif mode_id == "flf":
        unet_fid = "wan22_fun_inpaint_5b_bf16"
    else:
        unet_fid = "wan22_ti2v_5b_fp16"
    unet_name = params.get("model_file") or ctx.name(unet_fid)
    te, vae_n = ctx.need(ctx.first("umt5_xxl_fp8", "umt5_xxl_fp16"), "wan22_vae")
    unet = g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype())
    model = _apply_loras(g, _o(unet), params.get("loras"))
    ms = g.add("ModelSamplingSD3", model=model, shift=8.0)
    clip = g.add("CLIPLoader", clip_name=te, type="wan", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    negn = g.add("CLIPTextEncode", clip=_o(clip), text=neg)
    if mode_id in ("t2v", "t2i", "i2v"):
        li = dict(vae=_o(vae), width=w, height=h, length=frames, batch_size=1)
        if mode_id == "i2v":
            li["start_image"] = _img(g, files, "start_image")
        lat = g.add("Wan22ImageToVideoLatent", **li)
        p_ref, n_ref, l_ref = _o(pos), _o(negn), _o(lat)
    elif mode_id == "depth":
        ctrl = _control_frames(g, files, params, frames)
        fc = dict(positive=_o(pos), negative=_o(negn), vae=_o(vae), width=w, height=h, length=frames, batch_size=1,
                  control_video=ctrl)
        ref = _img(g, files, "ref_image", required=False)
        if ref is not None:
            fc["ref_image"] = ref
        c = g.add("Wan22FunControlToVideo", **fc)
        p_ref, n_ref, l_ref = _o(c, 0), _o(c, 1), _o(c, 2)
    elif mode_id == "flf":
        c = g.add("WanFunInpaintToVideo", positive=_o(pos), negative=_o(negn), vae=_o(vae), width=w, height=h,
                  length=frames, batch_size=1, start_image=_img(g, files, "start_image"),
                  end_image=_img(g, files, "end_image"))
        p_ref, n_ref, l_ref = _o(c, 0), _o(c, 1), _o(c, 2)
    else:
        raise WorkflowError(f"Режим {mode_id} не поддерживается")
    ks = g.add("KSampler", model=_o(ms), positive=p_ref, negative=n_ref, latent_image=l_ref, seed=seed, steps=steps,
               cfg=cfg, sampler_name="uni_pc", scheduler="simple", denoise=1.0)
    dec = g.add("VAEDecode", samples=_o(ks), vae=_o(vae))
    if mode_id == "t2i":
        _save_image(g, _o(dec), _prefix(mid, mode_id))
    else:
        _save_video(g, _o(dec), fps, _prefix(mid, mode_id))
    return g.nodes


def _control_frames(g: _G, files: dict, params: dict, frames: int) -> list:
    """Управляющие кадры: видео (LoadVideo → GetVideoComponents) или одна картинка, повторённая frames раз."""
    files = files or {}
    if files.get("control_video"):
        lv = g.add("LoadVideo", file=files["control_video"])
        ref = _o(g.add("GetVideoComponents", video=_o(lv)), 0)
    elif files.get("control_image"):
        li = g.add("LoadImage", image=files["control_image"])
        ref = _o(g.add("RepeatImageBatch", image=_o(li), amount=int(frames)))
    else:
        raise WorkflowError("Загрузите управляющее видео (карту глубины/контура/позы) или картинку")
    if (params.get("control_preprocess") or "none") == "canny":
        ref = _o(g.add("Canny", image=ref, low_threshold=float(params.get("canny_low", 0.1)),
                       high_threshold=float(params.get("canny_high", 0.6))))
    return ref


# ------------------------------------------------------------------ Wan 2.2 14B
def _wan14b(mode_id, params, files, ctx: _Ctx):
    mid = "wan22_14b"
    md, w, h, frames, prompt, neg, seed = _common(mid, mode_id, params)
    if mode_id == "t2i":
        frames = 1
    d = md["defaults"]
    accel = ctx.extra_on("lightx2v", True)
    steps = _num(params, "steps", d["steps"] if accel else d["steps_no_accel"], int)
    cfg = _num(params, "cfg", d["cfg"] if accel else d["cfg_no_accel"])
    fps = _num(params, "fps", d["fps"])
    split = max(1, steps // 2)
    kind = "t2v" if mode_id in ("t2v", "t2i") else "i2v"
    prec = "fp16" if (ctx.variant or {}).get("id") == "fp16" else "fp8"
    hi_fid, lo_fid = f"wan22_{kind}_high_14b_{prec}", f"wan22_{kind}_low_14b_{prec}"
    hi_name = params.get("model_file") or ctx.name(hi_fid)
    lo_name = params.get("model_file_low") or ctx.name(lo_fid)
    te_fid = ctx.first("umt5_xxl_fp16", "umt5_xxl_fp8") if prec == "fp16" else ctx.first("umt5_xxl_fp8", "umt5_xxl_fp16")
    te, vae_n = ctx.need(te_fid, "wan21_vae")
    g = _G()
    wd = ctx.weight_dtype()
    hi = _o(g.add("UNETLoader", unet_name=hi_name, weight_dtype=wd))
    lo = _o(g.add("UNETLoader", unet_name=lo_name, weight_dtype=wd))
    if accel:
        lh, ll = ctx.need(f"wan22_{kind}_lightx2v_high", f"wan22_{kind}_lightx2v_low")
        hi = _o(g.add("LoraLoaderModelOnly", model=hi, lora_name=lh, strength_model=1.0))
        lo = _o(g.add("LoraLoaderModelOnly", model=lo, lora_name=ll, strength_model=1.0))
    hi = _apply_loras(g, hi, params.get("loras"), "high")
    lo = _apply_loras(g, lo, params.get("loras"), "low")
    shift = 8.0 if mode_id == "flf" else 5.0
    hi = _o(g.add("ModelSamplingSD3", model=hi, shift=shift))
    lo = _o(g.add("ModelSamplingSD3", model=lo, shift=shift))
    clip = g.add("CLIPLoader", clip_name=te, type="wan", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    negn = g.add("CLIPTextEncode", clip=_o(clip), text=neg)
    if kind == "t2v":
        lat = g.add("EmptyHunyuanLatentVideo", width=w, height=h, length=frames, batch_size=1)
        p_ref, n_ref, l_ref = _o(pos), _o(negn), _o(lat)
    elif mode_id == "i2v":
        c = g.add("WanImageToVideo", positive=_o(pos), negative=_o(negn), vae=_o(vae), width=w, height=h,
                  length=frames, batch_size=1, start_image=_img(g, files, "start_image"))
        p_ref, n_ref, l_ref = _o(c, 0), _o(c, 1), _o(c, 2)
    else:  # flf
        c = g.add("WanFirstLastFrameToVideo", positive=_o(pos), negative=_o(negn), vae=_o(vae), width=w, height=h,
                  length=frames, batch_size=1, start_image=_img(g, files, "start_image"),
                  end_image=_img(g, files, "end_image"))
        p_ref, n_ref, l_ref = _o(c, 0), _o(c, 1), _o(c, 2)
    k1 = g.add("KSamplerAdvanced", model=hi, positive=p_ref, negative=n_ref, latent_image=l_ref, add_noise="enable",
               noise_seed=seed, steps=steps, cfg=cfg, sampler_name="euler", scheduler="simple", start_at_step=0,
               end_at_step=split, return_with_leftover_noise="enable")
    k2 = g.add("KSamplerAdvanced", model=lo, positive=p_ref, negative=n_ref, latent_image=_o(k1), add_noise="disable",
               noise_seed=0, steps=steps, cfg=cfg, sampler_name="euler", scheduler="simple", start_at_step=split,
               end_at_step=10000, return_with_leftover_noise="disable")
    dec = g.add("VAEDecode", samples=_o(k2), vae=_o(vae))
    if mode_id == "t2i":
        _save_image(g, _o(dec), _prefix(mid, mode_id))
    else:
        _save_video(g, _o(dec), fps, _prefix(mid, mode_id))
    return g.nodes


# ------------------------------------------------------------------ LTX-2.3 / LTX-2.5
def _ltx(model_id, mode_id, params, files, ctx: _Ctx):
    md, w, h, frames, prompt, neg, seed = _common(model_id, mode_id, params)
    fps = int(round(_num(params, "fps", md["defaults"]["fps"])))
    g = _G()
    v25 = model_id == "ltx25"
    if v25:
        unet_fid = ctx.vfile("ltx25_int8", "ltx25_fp8_unsloth")
        unet_name = params.get("model_file") or ctx.name(unet_fid)
        vv, av, te, up = ctx.need("ltx25_video_vae", "ltx25_audio_vae", "ltx25_te_int8", "ltx25_upscaler")
        model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
        vae = _o(g.add("VAELoader", vae_name=vv))
        audio_vae = _o(g.add("VAELoader", vae_name=av))
        clip = _o(g.add("CLIPLoader", clip_name=te, type="ltxv", device="default"))
    else:
        ck_fid = ctx.vfile("ltx23_dev_fp8", "ltx23_distilled_fp8", "ltx23_uncensored_fp8")
        ck_name = params.get("model_file") or ctx.name(ck_fid)
        te, up = ctx.need("gemma3_12b_fp4", "ltx23_upscaler")
        ck = g.add("CheckpointLoaderSimple", ckpt_name=ck_name)
        model, vae = _o(ck, 0), _o(ck, 2)
        audio_vae = _o(g.add("LTXVAudioVAELoader", ckpt_name=ck_name))
        clip = _o(g.add("LTXAVTextEncoderLoader", text_encoder=te, ckpt_name=ck_name, device="default"))
        is_dev = ck_fid == "ltx23_dev_fp8" and not params.get("model_file")
        if params.get("distilled_lora") is not None:
            is_dev = bool(params["distilled_lora"])
        if is_dev:
            model = _o(g.add("LoraLoaderModelOnly", model=model, lora_name=ctx.name("ltx23_distilled_lora"),
                             strength_model=0.5))
    model = _apply_loras(g, model, params.get("loras"))
    upm = _o(g.add("LatentUpscaleModelLoader", model_name=up))
    pos = g.add("CLIPTextEncode", clip=clip, text=prompt)
    negn = g.add("CLIPTextEncode", clip=clip, text=neg)
    cond = g.add("LTXVConditioning", positive=_o(pos), negative=_o(negn), frame_rate=float(fps))
    p_ref, n_ref = _o(cond, 0), _o(cond, 1)
    img = None
    if mode_id == "i2v":
        src = _img(g, files, "start_image")
        if not v25:
            src = _o(g.add("ResizeImageMaskNode", input=src, resize_type="scale dimensions",
                           **{"resize_type.width": w, "resize_type.height": h, "resize_type.crop": "center"},
                           scale_method="lanczos"))
        src = _o(g.add("ResizeImageMaskNode", input=src, resize_type="scale longer dimension",
                       **{"resize_type.longer_size": 1536}, scale_method="lanczos" if v25 else "area"))
        img = _o(g.add("LTXVPreprocess", image=src, img_compression=18))
    vlat = _o(g.add("EmptyLTXVLatentVideo", width=w // 2, height=h // 2, length=frames, batch_size=1))
    if img is not None:
        vlat = _o(g.add("LTXVImgToVideoInplace", vae=vae, image=img, latent=vlat, strength=0.7, bypass=False))
    alat = g.add("LTXVEmptyLatentAudio", frames_number=frames, frame_rate=fps, batch_size=1, audio_vae=audio_vae)
    av1 = g.add("LTXVConcatAVLatent", video_latent=vlat, audio_latent=_o(alat))
    if v25:
        guider1 = g.add("LTXVDualCFGGuider", model=model, positive=p_ref, negative=n_ref, video_cfg=1.0, audio_cfg=1.0)
        sampler_name = "euler_ancestral"
    else:
        guider1 = g.add("CFGGuider", model=model, positive=p_ref, negative=n_ref, cfg=1.0)
        sampler_name = "euler"
    s1 = g.add("SamplerCustomAdvanced", noise=_o(g.add("RandomNoise", noise_seed=seed)), guider=_o(guider1),
               sampler=_o(g.add("KSamplerSelect", sampler_name=sampler_name)),
               sigmas=_o(g.add("ManualSigmas", sigmas=LTX_SIGMAS_1)), latent_image=_o(av1))
    sep1 = g.add("LTXVSeparateAVLatent", av_latent=_o(s1))
    upl = _o(g.add("LTXVLatentUpsampler", samples=_o(sep1, 0), upscale_model=upm, vae=vae))
    if img is not None:
        upl = _o(g.add("LTXVImgToVideoInplace", vae=vae, image=img, latent=upl, strength=1.0, bypass=False))
    av2 = g.add("LTXVConcatAVLatent", video_latent=upl, audio_latent=_o(sep1, 1))
    if v25:
        guider2 = g.add("LTXVDualCFGGuider", model=model, positive=p_ref, negative=n_ref, video_cfg=1.0, audio_cfg=1.0)
    else:
        crop = g.add("LTXVCropGuides", positive=p_ref, negative=n_ref, latent=_o(sep1, 0))
        guider2 = g.add("CFGGuider", model=model, positive=_o(crop, 0), negative=_o(crop, 1), cfg=1.0)
    s2 = g.add("SamplerCustomAdvanced", noise=_o(g.add("RandomNoise", noise_seed=42)), guider=_o(guider2),
               sampler=_o(g.add("KSamplerSelect", sampler_name=sampler_name)),
               sigmas=_o(g.add("ManualSigmas", sigmas=LTX_SIGMAS_2)), latent_image=_o(av2))
    sep2 = g.add("LTXVSeparateAVLatent", av_latent=_o(s2))
    if v25:
        dec = g.add("VAEDecodeTiled", samples=_o(sep2, 0), vae=vae, tile_size=512, overlap=64, temporal_size=64,
                    temporal_overlap=16)
    else:
        dec = g.add("VAEDecodeTiled", samples=_o(sep2, 0), vae=vae, tile_size=768, overlap=64, temporal_size=4096,
                    temporal_overlap=4)
    aud = g.add("LTXVAudioVAEDecode", samples=_o(sep2, 1), audio_vae=audio_vae)
    _save_video(g, _o(dec), fps, _prefix(model_id, mode_id), audio=_o(aud))
    return g.nodes


# ------------------------------------------------------------------ HunyuanVideo 1.5
def _hunyuan15(mode_id, params, files, ctx: _Ctx):
    mid = "hunyuan15"
    md, w, h, frames, prompt, neg, seed = _common(mid, mode_id, params)
    d = md["defaults"]
    steps, cfg, fps = _num(params, "steps", d["steps"], int), _num(params, "cfg", d["cfg"]), _num(params, "fps", d["fps"])
    g = _G()
    unet_fid = "hy15_720p_i2v_fp16" if mode_id == "i2v" else "hy15_720p_t2v_fp16"
    unet_name = params.get("model_file") or ctx.name(unet_fid)
    vae_n, te1, te2 = ctx.need("hy15_vae", "qwen25vl_7b_fp8", "byt5_glyph")
    model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
    model = _apply_loras(g, model, params.get("loras"))
    model = _o(g.add("ModelSamplingSD3", model=model, shift=7.0))
    clip = g.add("DualCLIPLoader", clip_name1=te1, clip_name2=te2, type="hunyuan_video_15", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    negn = g.add("CLIPTextEncode", clip=_o(clip), text=neg)
    if mode_id == "i2v":
        img = _img(g, files, "start_image")
        cvl = g.add("CLIPVisionLoader", clip_name=ctx.name("sigclip_384"))
        cve = g.add("CLIPVisionEncode", clip_vision=_o(cvl), image=img, crop="center")
        c = g.add("HunyuanVideo15ImageToVideo", positive=_o(pos), negative=_o(negn), vae=_o(vae), width=w, height=h,
                  length=frames, batch_size=1, start_image=img, clip_vision_output=_o(cve))
        p_ref, n_ref, l_ref = _o(c, 0), _o(c, 1), _o(c, 2)
    else:
        lat = g.add("EmptyHunyuanVideo15Latent", width=w, height=h, length=frames, batch_size=1)
        p_ref, n_ref, l_ref = _o(pos), _o(negn), _o(lat)
    guider = g.add("CFGGuider", model=model, positive=p_ref, negative=n_ref, cfg=cfg)
    s = g.add("SamplerCustomAdvanced", noise=_o(g.add("RandomNoise", noise_seed=seed)), guider=_o(guider),
              sampler=_o(g.add("KSamplerSelect", sampler_name="euler")),
              sigmas=_o(g.add("BasicScheduler", model=model, scheduler="simple", steps=steps, denoise=1.0)),
              latent_image=l_ref)
    dec = g.add("VAEDecode", samples=_o(s), vae=_o(vae))
    _save_video(g, _o(dec), fps, _prefix(mid, mode_id))
    return g.nodes


# ------------------------------------------------------------------ MiniMax H3
def _minimax(mode_id, params, files, ctx: _Ctx):
    mid = "minimax_h3"
    md, w, h, frames, prompt, _neg, seed = _common(mid, mode_id, params)
    d = md["defaults"]
    turbo = ctx.extra_on("turbo", True)
    steps = _num(params, "steps", d["steps"] if turbo else d["steps_no_accel"], int)
    fps = 24.0
    g = _G()
    unet_name = params.get("model_file") or ctx.name("mmh3_int8")
    te_fid = ctx.vfile("mmh3_te_nvfp4", "mmh3_te_int8")
    if not ctx.has(te_fid):
        te_fid = ctx.first("mmh3_te_int8", "mmh3_te_nvfp4")
    vv, av, te = ctx.need("mmh3_video_vae_int8", "mmh3_audio_vae", te_fid)
    model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
    if turbo:
        model = _o(g.add("LoraLoaderModelOnly", model=model, lora_name=ctx.name("mmh3_turbo_lora"), strength_model=1.0))
    model = _apply_loras(g, model, params.get("loras"))
    clip = g.add("CLIPLoader", clip_name=te, type="minimax", device="default")
    vae = g.add("VAELoader", vae_name=vv)
    avae = g.add("VAELoader", vae_name=av)
    i2v = dict(clip=_o(clip), vae=_o(vae), prompt=prompt, width=w, height=h, length=frames)
    if mode_id == "i2v":
        i2v["first_frame"] = _img(g, files, "start_image")
    c = g.add("MiniMaxH3ImageToVideo", **i2v)
    guider = g.add("BasicGuider", model=model, conditioning=_o(c, 0))
    s = g.add("SamplerCustomAdvanced", noise=_o(g.add("RandomNoise", noise_seed=seed)), guider=_o(guider),
              sampler=_o(g.add("KSamplerSelect", sampler_name="res_multistep")),
              sigmas=_o(g.add("BasicScheduler", model=model, scheduler="simple", steps=steps, denoise=1.0)),
              latent_image=_o(c, 1))
    dec = g.add("VAEDecode", samples=_o(s), vae=_o(vae))
    aud = g.add("VAEDecodeAudio", samples=_o(s), vae=_o(avae))
    _save_video(g, _o(dec), fps, _prefix(mid, mode_id), audio=_o(aud))
    return g.nodes


# ------------------------------------------------------------------ фото-модели
def _krea2(mode_id, params, files, ctx: _Ctx):
    mid = "krea2_turbo"
    md, w, h, _f, prompt, _n, seed = _common(mid, mode_id, params)
    d = md["defaults"]
    g = _G()
    unet_name = params.get("model_file") or ctx.name(ctx.vfile("krea2_turbo_fp8", "krea2_turbo_int8"))
    te, vae_n = ctx.need("qwen3vl_4b_fp8", "qwen_image_vae")
    model = _apply_loras(g, _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype())),
                         params.get("loras"))
    clip = g.add("CLIPLoader", clip_name=te, type="krea2", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    negz = g.add("ConditioningZeroOut", conditioning=_o(pos))
    lat = g.add("EmptyLatentImage", width=w, height=h, batch_size=1)
    ks = g.add("KSampler", model=model, positive=_o(pos), negative=_o(negz), latent_image=_o(lat), seed=seed,
               steps=_num(params, "steps", d["steps"], int), cfg=_num(params, "cfg", d["cfg"]),
               sampler_name="euler", scheduler="simple", denoise=1.0)
    _save_image(g, _o(g.add("VAEDecode", samples=_o(ks), vae=_o(vae))), _prefix(mid, mode_id))
    return g.nodes


def _flux2(model_id, mode_id, params, files, ctx: _Ctx):
    md, w, h, _f, prompt, _n, seed = _common(model_id, mode_id, params)
    d = md["defaults"]
    g = _G()
    if model_id == "flux2_dev":
        unet_fid, te_fid, vae_fid = "flux2_dev_fp8mixed", ctx.vfile("mistral3_flux2_fp8", "mistral3_flux2_bf16"), "flux2_vae"
    elif model_id == "flux2_klein_4b":
        unet_fid = ctx.vfile("klein4b_bf16", "klein4b_fp8")
        te_fid = (ctx.first("qwen3_4b_fp8", "qwen3_4b") if unet_fid == "klein4b_fp8"
                  else ctx.first("qwen3_4b", "qwen3_4b_fp8"))
        vae_fid = "flux2_vae"
    else:
        unet_fid, te_fid, vae_fid = "klein9b_fp8", "qwen3_8b_fp8", "flux2_small_decoder"
        if not ctx.has(vae_fid) and ctx.has("flux2_vae"):
            vae_fid = "flux2_vae"
    unet_name = params.get("model_file") or ctx.name(unet_fid)
    te, vae_n = ctx.need(te_fid, vae_fid)
    model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
    steps = _num(params, "steps", d["steps"], int)
    if model_id == "flux2_dev" and ctx.extra_on("turbo", False):
        model = _o(g.add("LoraLoaderModelOnly", model=model, lora_name=ctx.name("flux2_turbo_lora"), strength_model=1.0))
        if params.get("steps") in (None, ""):
            steps = d["steps_turbo"]
    model = _apply_loras(g, model, params.get("loras"))
    clip = g.add("CLIPLoader", clip_name=te, type="flux2", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    if model_id == "flux2_dev":
        fg = g.add("FluxGuidance", conditioning=_o(pos), guidance=_num(params, "cfg", d["cfg"]))
        guider = g.add("BasicGuider", model=model, conditioning=_o(fg))
    else:
        negn = g.add("CLIPTextEncode", clip=_o(clip), text="")
        guider = g.add("CFGGuider", model=model, positive=_o(pos), negative=_o(negn), cfg=_num(params, "cfg", d["cfg"]))
    lat = g.add("EmptyFlux2LatentImage", width=w, height=h, batch_size=1)
    s = g.add("SamplerCustomAdvanced", noise=_o(g.add("RandomNoise", noise_seed=seed)), guider=_o(guider),
              sampler=_o(g.add("KSamplerSelect", sampler_name="euler")),
              sigmas=_o(g.add("Flux2Scheduler", steps=steps, width=w, height=h)), latent_image=_o(lat))
    _save_image(g, _o(g.add("VAEDecode", samples=_o(s), vae=_o(vae))), _prefix(model_id, mode_id))
    return g.nodes


def _flux1(mode_id, params, files, ctx: _Ctx):
    mid = "flux1_dev"
    md, w, h, _f, prompt, _n, seed = _common(mid, mode_id, params)
    d = md["defaults"]
    g = _G()
    vid = (ctx.variant or {}).get("id")
    if vid == "dev_fp8_ckpt" and not params.get("model_file_type") == "diffusion":
        ck = g.add("CheckpointLoaderSimple", ckpt_name=params.get("model_file") or ctx.name("flux1_dev_fp8_ckpt"))
        model, clip, vae = _o(ck, 0), _o(ck, 1), _o(ck, 2)
    else:
        unet_fid = ctx.vfile("flux1_krea_dev_fp8", "flux1_dev_fp16")
        unet_name = params.get("model_file") or ctx.name(unet_fid)
        t5_fid = (ctx.first("t5xxl_fp16", "t5xxl_fp8") if unet_fid == "flux1_dev_fp16"
                  else ctx.first("t5xxl_fp8", "t5xxl_fp16"))
        cl, t5, ae = ctx.need("clip_l", t5_fid, "flux_ae")
        model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
        clip = _o(g.add("DualCLIPLoader", clip_name1=cl, clip_name2=t5, type="flux", device="default"))
        vae = _o(g.add("VAELoader", vae_name=ae))
    model = _apply_loras(g, model, params.get("loras"))
    pos = g.add("CLIPTextEncode", clip=clip, text=prompt)
    fg = g.add("FluxGuidance", conditioning=_o(pos), guidance=_num(params, "cfg", d["cfg"]))
    negz = g.add("ConditioningZeroOut", conditioning=_o(pos))
    lat = g.add("EmptySD3LatentImage", width=w, height=h, batch_size=1)
    ks = g.add("KSampler", model=model, positive=_o(fg), negative=_o(negz), latent_image=_o(lat), seed=seed,
               steps=_num(params, "steps", d["steps"], int), cfg=1.0, sampler_name="euler", scheduler="simple",
               denoise=1.0)
    _save_image(g, _o(g.add("VAEDecode", samples=_o(ks), vae=vae)), _prefix(mid, mode_id))
    return g.nodes


def _qwen_image(mode_id, params, files, ctx: _Ctx):
    mid = "qwen_image"
    md, w, h, _f, prompt, neg, seed = _common(mid, mode_id, params)
    d = md["defaults"]
    g = _G()
    unet_name = params.get("model_file") or ctx.name(ctx.vfile("qwen_image_fp8", "qwen_image_bf16"))
    te, vae_n = ctx.need("qwen25vl_7b_fp8", "qwen_image_vae")
    model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
    steps, cfg = _num(params, "steps", d["steps"], int), _num(params, "cfg", d["cfg"])
    if ctx.extra_on("lightning", False):
        model = _o(g.add("LoraLoaderModelOnly", model=model, lora_name=ctx.name("qwen_image_lightning8"),
                         strength_model=1.0))
        if params.get("steps") in (None, ""):
            steps = d["steps_turbo"]
        if params.get("cfg") in (None, ""):
            cfg = 1.0
    model = _apply_loras(g, model, params.get("loras"))
    model = _o(g.add("ModelSamplingAuraFlow", model=model, shift=3.1))
    clip = g.add("CLIPLoader", clip_name=te, type="qwen_image", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    negn = g.add("CLIPTextEncode", clip=_o(clip), text=neg)
    lat = g.add("EmptySD3LatentImage", width=w, height=h, batch_size=1)
    ks = g.add("KSampler", model=model, positive=_o(pos), negative=_o(negn), latent_image=_o(lat), seed=seed,
               steps=steps, cfg=cfg, sampler_name="euler", scheduler="simple", denoise=1.0)
    _save_image(g, _o(g.add("VAEDecode", samples=_o(ks), vae=_o(vae))), _prefix(mid, mode_id))
    return g.nodes


def _ideogram4(mode_id, params, files, ctx: _Ctx):
    mid = "ideogram4"
    md, w, h, _f, prompt, _n, seed = _common(mid, mode_id, params)
    d = md["defaults"]
    q = (params.get("quality") or "default") == "quality"
    steps = _num(params, "steps", 48 if q else d["steps"], int)
    std = 1.5 if q else 1.75
    g = _G()
    if (ctx.variant or {}).get("id") == "int8":
        mf, uf = "ideogram4_int8", "ideogram4_uncond_int8"
    else:
        mf, uf = "ideogram4_fp8", "ideogram4_uncond_fp8"
    main_n = params.get("model_file") or ctx.name(mf)
    unc_n = params.get("model_file_uncond") or ctx.name(uf)
    te, vae_n = ctx.need("qwen3vl_8b_fp8", "flux2_vae")
    wd = ctx.weight_dtype()
    model = _o(g.add("UNETLoader", unet_name=main_n, weight_dtype=wd))
    model = _apply_loras(g, model, params.get("loras"))
    unc = _o(g.add("UNETLoader", unet_name=unc_n, weight_dtype=wd))
    clip = g.add("CLIPLoader", clip_name=te, type="ideogram4", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    negz = g.add("ConditioningZeroOut", conditioning=_o(pos))
    ov = g.add("CFGOverride", model=model, cfg=3.0, start_percent=0.7, end_percent=1.0)
    guider = g.add("DualModelGuider", model=_o(ov), positive=_o(pos), model_negative=unc, negative=_o(negz),
                   cfg=_num(params, "cfg", d["cfg"]))
    lat = g.add("EmptyFlux2LatentImage", width=w, height=h, batch_size=1)
    s = g.add("SamplerCustomAdvanced", noise=_o(g.add("RandomNoise", noise_seed=seed)), guider=_o(guider),
              sampler=_o(g.add("KSamplerSelect", sampler_name="euler")),
              sigmas=_o(g.add("Ideogram4Scheduler", steps=steps, width=w, height=h, mu=0.0, std=std)),
              latent_image=_o(lat))
    _save_image(g, _o(g.add("VAEDecode", samples=_o(s), vae=_o(vae))), _prefix(mid, mode_id))
    return g.nodes


def _sdxl(mode_id, params, files, ctx: _Ctx):
    mid = "sdxl"
    md, w, h, _f, prompt, neg, seed = _common(mid, mode_id, params)
    d = md["defaults"]
    g = _G()
    ck = g.add("CheckpointLoaderSimple", ckpt_name=params.get("model_file") or ctx.name("sdxl_base"))
    model, clip = _apply_loras(g, _o(ck, 0), params.get("loras"), clip_ref=_o(ck, 1))
    pos = g.add("CLIPTextEncode", clip=clip, text=prompt)
    negn = g.add("CLIPTextEncode", clip=clip, text=neg)
    lat = g.add("EmptyLatentImage", width=w, height=h, batch_size=1)
    ks = g.add("KSampler", model=model, positive=_o(pos), negative=_o(negn), latent_image=_o(lat), seed=seed,
               steps=_num(params, "steps", d["steps"], int), cfg=_num(params, "cfg", d["cfg"]),
               sampler_name=params.get("sampler") or "dpmpp_2m", scheduler=params.get("scheduler") or "karras",
               denoise=1.0)
    _save_image(g, _o(g.add("VAEDecode", samples=_o(ks), vae=_o(ck, 2))), _prefix(mid, mode_id))
    return g.nodes


_BUILDERS = {
    "wan22_ti2v_5b": _wan5b, "wan22_14b": _wan14b,
    "ltx23": lambda *a: _ltx("ltx23", *a), "ltx25": lambda *a: _ltx("ltx25", *a),
    "hunyuan15": _hunyuan15, "minimax_h3": _minimax, "krea2_turbo": _krea2,
    "flux2_dev": lambda *a: _flux2("flux2_dev", *a), "flux2_klein_4b": lambda *a: _flux2("flux2_klein_4b", *a),
    "flux2_klein_9b": lambda *a: _flux2("flux2_klein_9b", *a), "flux1_dev": _flux1,
    "qwen_image": _qwen_image, "ideogram4": _ideogram4, "sdxl": _sdxl,
}


def build_prompt(model_id: str, mode_id: str, params: dict, files: dict, installed_files: dict) -> dict:
    """Возвращает API-промпт ComfyUI {node_id: {class_type, inputs}}. Бросает WorkflowError /
    MissingFilesError (с .file_ids) с понятным русским текстом."""
    if model_id not in _BUILDERS:
        m = _model(model_id)
        raise WorkflowError(m.get("unsupported_reason") or f"Генерация моделью {m.get('name')} не поддерживается")
    _mode_def(model_id, mode_id)
    ctx = _Ctx(model_id, dict(params or {}), installed_files or {})
    return _BUILDERS[model_id](mode_id, dict(params or {}), dict(files or {}), ctx)


def required_files(model_id: str, mode_id: str, params: dict | None = None,
                   installed_files: dict | None = None) -> list[str]:
    """file_id каталога, которые нужны для режима с данными params (с учётом установленных альтернатив)."""
    params = dict(params or {})
    params.setdefault("prompt", "x")
    files_all = load_catalog().get("files", {})
    inst = dict(installed_files or {})
    fake: dict[str, str] = {}
    dummy = {"start_image": "a.png", "end_image": "b.png", "control_image": "c.png", "ref_image": "r.png"}
    prompt = None
    for _ in range(64):
        try:
            prompt = build_prompt(model_id, mode_id, params, dummy, {**inst, **fake})
            break
        except MissingFilesError as e:
            for f in e.file_ids:
                fake[f] = (files_all.get(f) or {}).get("filename") or f
    used = set(fake)
    if prompt:
        values = set()
        for node in prompt.values():
            for v in node["inputs"].values():
                if isinstance(v, str):
                    values.add(v)
        used |= {fid for fid, nm in inst.items() if nm in values}
    return sorted(used)


def pick_variant(model: dict, hw: dict):
    from . import estimator  # noqa: WPS433
    return estimator.pick_variant(model, hw)
