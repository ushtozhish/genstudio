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
    control_preprocess — "none" | "canny" | "pose" | "depth" — как сделать управляющую карту из примера
                       (none — файл уже карта; pose — SDPose; depth — Depth Anything 3; canny — контуры),
    ref_strength     — сила примера (LoRA-референса / IC-LoRA / направляющей), где у узла есть сила,
    ref_size         — "ref" (размер результата как у первого примера) | "custom" (width/height),
    quality          — для Ideogram: "default" | "quality".
files: {"start_image", "end_image", "control_video", "control_image", "ref_image",
        "ref_image_1".."ref_image_N"} — имена в ComfyUI/input.
Режимы «По примеру» (ref) и «Поза/глубина/контуры из примера» (control) — только нативные узлы ComfyUI
по официальным шаблонам (image_flux2, image_flux2_klein_image_edit_*, image_krea2_turbo_int8_image_style_reference,
image_qwen_image_union_control_lora, video_ltx2_3_ic_lora, utility_sdpose_ood_*, utility_depth_anything3_*).
Дополнительно: build_preprocess(kind, files, params, installed) — граф «только карта» для предпросмотра.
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
    "anima": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
    "anima_turbo": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
    "z_image_turbo": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
    "z_image": {"res_mult": 16, "presets": {"1024": (1024, 1024), "480p": (832, 480), "720p": (1280, 720)}},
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
    "ref": "По примеру", "control": "Поза / глубина / контуры из примера",
}

# Общие «инструменты» для автоматических карт (файлы каталога, общие для всех моделей)
TOOL_FILES = {"pose": "sdpose_wholebody_fp16", "depth": "da3_mono_large"}


def _mode(mid, title_id, inputs, is_video, defaults, options=None, notes=None, needs_extra=None, reference=None):
    d = {"id": title_id, "title": _MODE_TITLES[title_id], "inputs": inputs, "is_video": is_video,
         "defaults": defaults, "options": json.loads(json.dumps(options or []))}   # копии: сервер дописывает поля
    if notes:
        d["notes"] = notes
    if needs_extra:
        d["needs_extra"] = needs_extra
    if reference:
        d["reference"] = reference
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
# негатив из карточки Anima + теги против мозаики/полос (их много в данных Danbooru)
ANIMA_NEG = ("worst quality, low quality, score_1, score_2, score_3, artist name, blurry, jpeg artifacts, "
             "chromatic aberration, censored, mosaic censoring, bar censor")
_PREPROC_CHOICES = [["pose", "Поза"], ["depth", "Глубина"], ["canny", "Контуры"], ["none", "Как есть — уже готовая карта"]]
_PREPROC_HINTS = {"pose": "Скелет людей из обычного фото или видео (SDPose) — повторит позы и движения.",
                  "depth": "Карта глубины из обычного фото или видео (Depth Anything 3) — повторит объёмы и планы, "
                           "подходит для превиза.",
                  "canny": "Контуры из обычного фото или видео — повторит линии и композицию точнее всего.",
                  "none": "Файл уже является картой глубины, позы или контуров (например, рендер превиза) — "
                          "используется без обработки."}


def _opt_preproc(default: str) -> dict:
    return {"id": "control_preprocess", "title": "Что взять из примера", "type": "choice", "default": default,
            "choices": [list(c) for c in _PREPROC_CHOICES], "hints": dict(_PREPROC_HINTS), "group": "ref",
            "choice_files": {k: [v] for k, v in TOOL_FILES.items()}}


def _opt_strength(default: float, mx: float = 1.5, title: str = "Сила примера") -> dict:
    return {"id": "ref_strength", "title": title, "type": "range", "min": 0.0, "max": mx, "step": 0.05,
            "default": default, "group": "ref"}


_OPT_REF_SIZE = {"id": "ref_size", "title": "Размер результата", "type": "choice", "default": "ref", "group": "ref",
                 "choices": [["ref", "Как у первого примера"], ["custom", "Как задано в «Разрешении»"]]}


def _ref_images(n: int, hint: str) -> dict:
    return {"kind": "images", "roles": [f"ref_image_{i}" for i in range(1, n + 1)], "min": 1, "max": n,
            "title": "Пример / референс" if n == 1 else f"Примеры / референсы (до {n})", "hint": hint}


def _ref_inputs(n: int) -> list[str]:
    return ["ref_image_1"] + [f"ref_image_{i}?" for i in range(2, n + 1)]


def _ref_control(video: bool, hint: str) -> dict:
    return {"kind": "control", "roles": ["control_video", "control_image"] if video else ["control_image"],
            "accept": "media" if video else "image", "preview": True, "preprocess_option": "control_preprocess",
            "title": "Пример / референс", "hint": hint}
_OPT_IDEO_Q = {"id": "quality", "title": "Качество", "type": "choice", "default": "default",
               "choices": [["default", "Обычное (20 шагов)"], ["quality", "Высокое (48 шагов)"]]}


REF_MAX = {"flux2_dev": 6, "flux2_klein_4b": 4, "flux2_klein_9b": 4, "krea2_turbo": 3}


def list_modes(model_id: str) -> list[dict]:
    m = model_id
    W5 = {"width": 832, "height": 480, "steps": 20, "cfg": 5.0, "fps": 24, "seconds": 3, "negative": WAN_NEG}
    if m == "wan22_ti2v_5b":
        return [
            _mode(m, "t2v", ["prompt", "negative"], True, dict(W5)),
            _mode(m, "t2i", ["prompt", "negative"], False, dict(W5, width=1280, height=704, seconds=0)),
            _mode(m, "i2v", ["prompt", "negative", "start_image"], True, dict(W5)),
            _mode(m, "depth", ["prompt", "negative", "control_video|control_image", "ref_image?"], True, dict(W5),
                  options=[_opt_preproc("none")], needs_extra="fun_control",
                  reference=_ref_control(True, "Обычное видео или фото (например, рендер превиза или ролик с "
                                               "телефона) — движение и композиция будут взяты из него."),
                  notes="Пример — видео или одна картинка (растягивается на всю длину). Референсный кадр — "
                        "необязательный: задаёт внешность и цвета."),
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
        res = [_mode(m, "t2v", ["prompt", "negative"], True, dict(D), notes=n),
               _mode(m, "i2v", ["prompt", "negative", "start_image"], True, dict(D), notes=n)]
        if m == "ltx23":
            res.append(_mode(m, "control", ["prompt", "negative", "control_video|control_image", "start_image?"], True,
                             dict(D, steps=8), options=[_opt_preproc("canny"), _opt_strength(1.0, 1.0)],
                             needs_extra="ic_union",
                             reference=_ref_control(True, "Обычное видео или фото (превиз, ролик с телефона): "
                                                          "модель повторит позы, глубину или контуры."),
                             notes="IC-LoRA Union Control (официальный шаблон LTX-2.3): один проход 8 шагов, видео "
                                   "со звуком. Стартовый кадр — необязательный: задаёт внешность первого кадра."))
        return res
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
        D = {"width": 1024, "height": 1024, "steps": 8, "cfg": 1.0, "no_cfg": True}
        return [_mode(m, "t2i", ["prompt"], False, dict(D)),
                _mode(m, "ref", ["prompt"] + _ref_inputs(REF_MAX[m]), False, dict(D),
                      options=[_opt_strength(1.0, 1.5, "Сила стиля")], needs_extra="style_ref",
                      reference=_ref_images(REF_MAX[m], "Картинка-образец стиля: цвет, свет, фактура, манера. "
                                                        "Что изображено — задаёт промпт."),
                      notes="Style Reference LoRA (официальный шаблон Krea 2): стиль берётся из примера, "
                            "содержание — из промпта.")]
    if m == "flux2_dev":
        D = {"width": 1024, "height": 1024, "steps": 20, "cfg": 4.0, "cfg_is_guidance": True, "steps_turbo": 8}
        return [_mode(m, "t2i", ["prompt"], False, dict(D), options=[_OPT_TURBO_F2]),
                _mode(m, "ref", ["prompt"] + _ref_inputs(REF_MAX[m]), False, dict(D),
                      options=[_OPT_TURBO_F2, _OPT_REF_SIZE],
                      reference=_ref_images(REF_MAX[m], "Фото людей, предметов, места, позы или стиля. В промпте "
                                                        "скажите, что взять: «эта поза», «этот костюм», «как на "
                                                        "фото 2»."),
                      notes="Каждый пример добавляется как референс (ReferenceLatent): можно редактировать фото "
                            "или собирать сцену из нескольких картинок.")]
    if m in ("flux2_klein_4b", "flux2_klein_9b"):
        D = {"width": 1024, "height": 1024, "steps": 4, "cfg": 1.0}
        return [_mode(m, "t2i", ["prompt"], False, dict(D)),
                _mode(m, "ref", ["prompt"] + _ref_inputs(REF_MAX[m]), False, dict(D), options=[_OPT_REF_SIZE],
                      reference=_ref_images(REF_MAX[m], "Фото для редактирования или образцы (человек, предмет, "
                                                        "поза, стиль). В промпте скажите, что сделать: «поставь "
                                                        "в эту позу», «надень эту сумку»."),
                      notes="Редактирование и сборка по примерам (официальный шаблон FLUX.2 klein image edit), "
                            "4 шага.")]
    if m == "flux1_dev":
        return [_mode(m, "t2i", ["prompt"], False, {"width": 1024, "height": 1024, "steps": 20, "cfg": 3.5,
                                                    "cfg_is_guidance": True})]
    if m == "qwen_image":
        return [_mode(m, "t2i", ["prompt", "negative"], False, {"width": 1328, "height": 1328, "steps": 20, "cfg": 4.0,
                                                                "negative": "", "steps_turbo": 8},
                      options=[_OPT_LIGHTNING]),
                _mode(m, "control", ["prompt", "negative", "control_image"], False,
                      {"width": 1024, "height": 1024, "steps": 20, "cfg": 2.5, "negative": " ", "steps_turbo": 8},
                      options=[_OPT_LIGHTNING, _opt_preproc("canny"), _opt_strength(1.0, 1.5), _OPT_REF_SIZE],
                      needs_extra="union_control",
                      reference=_ref_control(False, "Обычное фото: из него возьмётся поза, глубина или контуры, "
                                                    "а всё остальное — из промпта."),
                      notes="Union Control LoRA (официальный шаблон Qwen-Image): поза, глубина, контуры.")]
    if m == "ideogram4":
        return [_mode(m, "t2i", ["prompt"], False, {"width": 1024, "height": 1024, "steps": 20, "cfg": 7.0},
                      options=[_OPT_IDEO_Q],
                      notes="Понимает обычный текст и структурированные JSON-промпты Ideogram.")]
    if m in ("anima", "anima_turbo"):
        hint = ("Промпт: теги Danbooru через запятую (строчными, без подчёркиваний) и/или обычный английский текст "
                "(2+ предложения). В начало можно «masterpiece, best quality, score_7,»; художник — «@имя». "
                "Если появляются мозаика или полосы цензуры — добавьте тег «uncensored».")
        if m == "anima_turbo":
            return [_mode(m, "t2i", ["prompt"], False, {"width": 1024, "height": 1024, "steps": 8, "cfg": 1.0,
                                                        "no_cfg": True},
                          notes="Anima Turbo: 8 шагов, CFG 1. " + hint)]
        return [_mode(m, "t2i", ["prompt", "negative"], False,
                      {"width": 1024, "height": 1024, "steps": 30, "cfg": 4.0, "negative": ANIMA_NEG},
                      notes="Официальный шаблон Anima Base v1: 30 шагов, CFG 4 (до 50 шагов и CFG 5 — тщательнее). " + hint)]
    if m == "z_image_turbo":
        D = {"width": 1024, "height": 1024, "steps": 8, "cfg": 1.0, "no_cfg": True}
        return [_mode(m, "t2i", ["prompt"], False, dict(D),
                      notes="Официальный шаблон Z-Image-Turbo: 8 шагов, CFG 1 (негативный промпт не используется)."),
                _mode(m, "control", ["prompt", "control_image"], False, dict(D),
                      options=[_opt_preproc("canny"), _opt_strength(1.0, 1.5), _OPT_REF_SIZE],
                      needs_extra="fun_union",
                      reference=_ref_control(False, "Обычное фото: из него возьмётся поза, глубина или контуры, "
                                                    "а всё остальное — из промпта."),
                      notes="Fun ControlNet Union (официальный шаблон Z-Image-Turbo): поза, глубина, контуры.")]
    if m == "z_image":
        return [_mode(m, "t2i", ["prompt", "negative"], False, {"width": 1024, "height": 1024, "steps": 25, "cfg": 4.0,
                                                                "negative": ""},
                      notes="Официальный шаблон Z-Image (базовая): 25 шагов, CFG 4, негативный промпт работает.")]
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
        ctrl = _control_frames(g, files, params, frames, ctx, CANNY[mid])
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


CANNY = {"wan22_ti2v_5b": (0.1, 0.6), "qwen_image": (0.26, 0.35), "ltx23": (0.4, 0.8), "z_image_turbo": (0.1, 0.32)}


def _preproc_kind(params: dict) -> str:
    k = (params.get("control_preprocess") or "none").strip()
    if k not in ("none", "canny", "pose", "depth"):
        raise WorkflowError(f"Неизвестная обработка примера: {k}")
    return k


def _preprocess(g: _G, img: list, kind: str, ctx: "_Ctx", params: dict, video: bool, canny=(0.1, 0.6)) -> list:
    """Управляющая карта из обычного фото/видео нативными узлами ComfyUI.
    pose  — SDPose (utility_sdpose_ood_*), depth — Depth Anything 3 (utility_depth_anything3_*), canny — Canny."""
    if kind == "none":
        return img
    if kind == "canny":
        return _o(g.add("Canny", image=img, low_threshold=float(params.get("canny_low", canny[0])),
                        high_threshold=float(params.get("canny_high", canny[1]))))
    if kind == "pose":
        ck = g.add("CheckpointLoaderSimple", ckpt_name=ctx.name(TOOL_FILES["pose"]))
        rs = g.add("ResizeImageMaskNode", input=img, resize_type="scale longer dimension",
                   **{"resize_type.longer_size": 1024}, scale_method="lanczos" if video else "area")
        kp = g.add("SDPoseKeypointExtractor", model=_o(ck, 0), vae=_o(ck, 2), image=_o(rs), batch_size=16)
        return _o(g.add("SDPoseDrawKeypoints", keypoints=_o(kp), draw_body=True, draw_hands=True, draw_face=True,
                        draw_feet=True, stick_width=4, face_point_size=2, score_threshold=0.5, draw_head=True))
    if kind == "depth":
        m = g.add("LoadDA3Model", model_name=ctx.name(TOOL_FILES["depth"]), weight_dtype="default")
        inf = g.add("DA3Inference", da3_model=_o(m), image=img, resolution=504,
                    resize_method="lower_bound_resize" if video else "upper_bound_resize", mode="mono")
        return _o(g.add("DA3Render", da3_geometry=_o(inf), output="depth",
                        **{"output.normalization": "v2_style", "output.apply_sky_clip": False}))
    raise WorkflowError(f"Неизвестная обработка примера: {kind}")


def _control_frames(g: _G, files: dict, params: dict, frames: int, ctx: "_Ctx" = None, canny=(0.1, 0.6)) -> list:
    """Управляющие кадры: видео (LoadVideo → GetVideoComponents → первые frames кадров) или одна картинка,
    повторённая frames раз. Обработка (поза/глубина/контуры) — до повторения картинки, чтобы считать один кадр."""
    files = files or {}
    kind = _preproc_kind(params)
    if files.get("control_video"):
        lv = g.add("LoadVideo", file=files["control_video"])
        ref = _o(g.add("GetVideoComponents", video=_o(lv)), 0)
        ref = _o(g.add("ImageFromBatch", image=ref, batch_index=0, length=int(frames)))
        return _preprocess(g, ref, kind, ctx, params, True, canny)
    if files.get("control_image"):
        li = _o(g.add("LoadImage", image=files["control_image"]))
        li = _preprocess(g, li, kind, ctx, params, False, canny)
        return _o(g.add("RepeatImageBatch", image=li, amount=int(frames)))
    raise WorkflowError("Загрузите пример: видео или фото (или готовую карту глубины/контура/позы)")


def _ref_list(files: dict, n_max: int) -> list[str]:
    """Имена загруженных примеров ref_image_1..N (без пропусков), минимум один."""
    files = files or {}
    names = [files[f"ref_image_{i}"] for i in range(1, n_max + 1) if files.get(f"ref_image_{i}")]
    if not names:
        raise WorkflowError("Добавьте хотя бы одну картинку-пример")
    return names


def _strength(params: dict, default: float = 1.0) -> float:
    return _num(params, "ref_strength", default)


# ------------------------------------------------------------------ предпросмотр карты
def build_preprocess(kind: str, files: dict, params: dict | None, installed_files: dict) -> dict:
    """Граф «только карта»: фото → PNG, видео → MP4 (первые params.frames кадров, по умолчанию до 121).
    kind: pose | depth | canny. Выход — SaveImage/SaveVideo с префиксом GenStudio_preview/map_<kind>."""
    params = dict(params or {})
    params["control_preprocess"] = kind
    if kind not in ("pose", "depth", "canny"):
        raise WorkflowError("Для предпросмотра выберите «Поза», «Глубина» или «Контуры»")

    class _PCtx:
        def __init__(self, inst):
            self.installed = inst or {}

        def name(self, fid):
            if fid not in self.installed:
                raise MissingFilesError([fid])
            return self.installed[fid]

    ctx = _PCtx(installed_files)
    files = files or {}
    g = _G()
    canny = CANNY.get(params.get("model_id") or "", (0.1, 0.6))
    prefix = f"GenStudio_preview/map_{kind}" + (f"_{params['nonce']}" if params.get("nonce") else "")
    if files.get("control_video"):
        frames = max(1, min(int(_num(params, "frames", 121, int)), 481))
        lv = g.add("LoadVideo", file=files["control_video"])
        comp = g.add("GetVideoComponents", video=_o(lv))
        ref = _o(g.add("ImageFromBatch", image=_o(comp, 0), batch_index=0, length=frames))
        ref = _o(g.add("ResizeImageMaskNode", input=ref, resize_type="scale longer dimension",
                       **{"resize_type.longer_size": 1024}, scale_method="area"))
        out = _preprocess(g, ref, kind, ctx, params, True, canny)
        v = g.add("CreateVideo", images=out, fps=_o(comp, 2))
        g.add("SaveVideo", video=_o(v), filename_prefix=prefix, format="mp4", **{"format.codec": "h264"})
    else:
        name = files.get("control_image") or files.get("image")
        if not name:
            raise WorkflowError("Загрузите фото или видео-пример")
        ref = _o(g.add("LoadImage", image=name))
        ref = _o(g.add("ResizeImageMaskNode", input=ref, resize_type="scale longer dimension",
                       **{"resize_type.longer_size": 1024}, scale_method="area"))
        _save_image(g, _preprocess(g, ref, kind, ctx, params, False, canny), prefix)
    return g.nodes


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
def _ltx23_control(params, files, ctx: _Ctx):
    """LTX-2.3 + IC-LoRA Union Control (шаблон video_ltx2_3_ic_lora): один проход 8 шагов, guide = карта."""
    model_id, mode_id = "ltx23", "control"
    md, w, h, frames, prompt, neg, seed = _common(model_id, mode_id, params)
    fps = int(round(_num(params, "fps", md["defaults"]["fps"])))
    steps = _num(params, "steps", md["defaults"]["steps"], int)
    g = _G()
    ck_fid = ctx.vfile("ltx23_dev_fp8", "ltx23_distilled_fp8", "ltx23_uncensored_fp8")
    ck_name = params.get("model_file") or ctx.name(ck_fid)
    te, ic = ctx.need("gemma3_12b_fp4", "ltx23_ic_union_lora")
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
    model = _o(g.add("LoraLoaderModelOnly", model=model, lora_name=ic, strength_model=1.0))
    icp = g.add("GetICLoRAParameters", iclora_model=model)
    model = _apply_loras(g, model, params.get("loras"))
    ctrl = _control_frames(g, files, params, frames, ctx, CANNY[model_id])
    pos = g.add("CLIPTextEncode", clip=clip, text=prompt)
    negn = g.add("CLIPTextEncode", clip=clip, text=neg)
    cond = g.add("LTXVConditioning", positive=_o(pos), negative=_o(negn), frame_rate=float(fps))
    vlat = _o(g.add("EmptyLTXVLatentVideo", width=w, height=h, length=frames, batch_size=1))
    start = _img(g, files, "start_image", required=False)
    if start is not None:
        vlat = _o(g.add("LTXVImgToVideoInplace", vae=vae, image=start, latent=vlat, strength=1.0, bypass=False))
    guide = g.add("LTXVAddGuide", positive=_o(cond, 0), negative=_o(cond, 1), vae=vae, latent=vlat, image=ctrl,
                  frame_idx=0, strength=_strength(params, 1.0), iclora_parameters=_o(icp))
    alat = g.add("LTXVEmptyLatentAudio", frames_number=frames, frame_rate=fps, batch_size=1, audio_vae=audio_vae)
    av = g.add("LTXVConcatAVLatent", video_latent=_o(guide, 2), audio_latent=_o(alat))
    ks = g.add("KSampler", model=model, positive=_o(guide, 0), negative=_o(guide, 1), latent_image=_o(av), seed=seed,
               steps=steps, cfg=1.0, sampler_name="euler_ancestral", scheduler="linear_quadratic", denoise=1.0)
    sep = g.add("LTXVSeparateAVLatent", av_latent=_o(ks))
    crop = g.add("LTXVCropGuides", positive=_o(guide, 0), negative=_o(guide, 1), latent=_o(sep, 0))
    dec = g.add("VAEDecodeTiled", samples=_o(crop, 2), vae=vae, tile_size=768, overlap=64, temporal_size=4096,
                temporal_overlap=64)
    aud = g.add("LTXVAudioVAEDecode", samples=_o(sep, 1), audio_vae=audio_vae)
    _save_video(g, _o(dec), fps, _prefix(model_id, mode_id), audio=_o(aud))
    return g.nodes


def _ltx(model_id, mode_id, params, files, ctx: _Ctx):
    if mode_id == "control":
        return _ltx23_control(params, files, ctx)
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
    model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
    if mode_id == "ref":
        refs = _ref_list(files, REF_MAX[mid])
        lora = ctx.name("krea2_style_ref_lora")
        model = _o(g.add("LoraLoaderModelOnly", model=model, lora_name=lora, strength_model=_strength(params, 1.0)))
    model = _apply_loras(g, model, params.get("loras"))
    clip = g.add("CLIPLoader", clip_name=te, type="krea2", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    if mode_id == "ref":
        # шаблон image_krea2_turbo_int8_image_style_reference (без «улучшения промпта» TextGenerate)
        model = _o(g.add("ModelSamplingFlux", model=model, max_shift=1.15, base_shift=0.5, width=w, height=h))
        imgs = {f"image{i + 1}": _o(g.add("LoadImage", image=n)) for i, n in enumerate(refs[:3])}
        enc = g.add("TextEncodeQwenImageEditPlus", clip=_o(clip), prompt=prompt, vae=_o(vae), **imgs)
        pos = g.add("FluxKontextMultiReferenceLatentMethod", conditioning=_o(enc),
                    reference_latents_method="index_timestep_zero")
        negz = g.add("ConditioningZeroOut", conditioning=_o(pos))
        guider = g.add("CFGGuider", model=model, positive=_o(pos), negative=_o(negz), cfg=_num(params, "cfg", d["cfg"]))
        lat = g.add("EmptyLatentImage", width=w, height=h, batch_size=1)
        smp = g.add("SamplerCustomAdvanced", noise=_o(g.add("RandomNoise", noise_seed=seed)), guider=_o(guider),
                    sampler=_o(g.add("KSamplerSelect", sampler_name="euler")),
                    sigmas=_o(g.add("BasicScheduler", model=model, scheduler="simple",
                                    steps=_num(params, "steps", d["steps"], int), denoise=1.0)),
                    latent_image=_o(lat))
        _save_image(g, _o(g.add("VAEDecode", samples=_o(smp), vae=_o(vae))), _prefix(mid, mode_id))
        return g.nodes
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
    ref_lats, size = [], (w, h)
    if mode_id == "ref":
        # шаблоны image_flux2 (dev) и image_flux2_klein_image_edit_*: каждый пример → 1 Мп → VAEEncode →
        # ReferenceLatent (цепочкой); размер результата — как у первого примера (GetImageSize) или заданный
        method = "lanczos" if model_id == "flux2_dev" else "nearest-exact"
        first = None
        for n in _ref_list(files, REF_MAX[model_id]):
            sc = g.add("ImageScaleToTotalPixels", image=_o(g.add("LoadImage", image=n)), upscale_method=method,
                       megapixels=1.0, resolution_steps=1)
            first = first or sc
            ref_lats.append(_o(g.add("VAEEncode", pixels=_o(sc), vae=_o(vae))))
        if (params.get("ref_size") or "ref") == "ref":
            gs = g.add("GetImageSize", image=_o(first))
            size = (_o(gs, 0), _o(gs, 1))

    def chain(c):
        for rl in ref_lats:
            c = _o(g.add("ReferenceLatent", conditioning=c, latent=rl))
        return c
    if model_id == "flux2_dev":
        fg = g.add("FluxGuidance", conditioning=_o(pos), guidance=_num(params, "cfg", d["cfg"]))
        guider = g.add("BasicGuider", model=model, conditioning=chain(_o(fg)))
    elif mode_id == "ref":
        negz = g.add("ConditioningZeroOut", conditioning=_o(pos))
        guider = g.add("CFGGuider", model=model, positive=chain(_o(pos)), negative=chain(_o(negz)),
                       cfg=_num(params, "cfg", d["cfg"]))
    else:
        negn = g.add("CLIPTextEncode", clip=_o(clip), text="")
        guider = g.add("CFGGuider", model=model, positive=_o(pos), negative=_o(negn), cfg=_num(params, "cfg", d["cfg"]))
    lat = g.add("EmptyFlux2LatentImage", width=size[0], height=size[1], batch_size=1)
    s = g.add("SamplerCustomAdvanced", noise=_o(g.add("RandomNoise", noise_seed=seed)), guider=_o(guider),
              sampler=_o(g.add("KSamplerSelect", sampler_name="euler")),
              sigmas=_o(g.add("Flux2Scheduler", steps=steps, width=size[0], height=size[1])), latent_image=_o(lat))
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
    if mode_id == "control":
        # шаблон image_qwen_image_union_control_lora: Union LoRA + карта → VAEEncode → ReferenceLatent (pos/neg)
        model = _o(g.add("LoraLoaderModelOnly", model=model, lora_name=ctx.name("qwen_image_union_lora"),
                         strength_model=_strength(params, 1.0)))
    model = _apply_loras(g, model, params.get("loras"))
    model = _o(g.add("ModelSamplingAuraFlow", model=model, shift=3.1))
    clip = g.add("CLIPLoader", clip_name=te, type="qwen_image", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    negn = g.add("CLIPTextEncode", clip=_o(clip), text=neg)
    p_ref, n_ref = _o(pos), _o(negn)
    if mode_id == "control":
        name = (files or {}).get("control_image")
        if not name:
            raise WorkflowError("Загрузите фото-пример (или готовую карту позы/глубины/контуров)")
        src = _o(g.add("LoadImage", image=name))
        if (params.get("ref_size") or "ref") == "ref":
            base = _o(g.add("ImageScaleToTotalPixels", image=src, upscale_method="lanczos", megapixels=1.0,
                            resolution_steps=1))
            gs = g.add("GetImageSize", image=base)
            tw, th = _o(gs, 0), _o(gs, 1)
        else:
            base = _o(g.add("ImageScale", image=src, upscale_method="lanczos", width=w, height=h, crop="center"))
            tw, th = w, h
        kind = _preproc_kind(params)
        cmap = _preprocess(g, base, kind, ctx, params, False, CANNY[mid])
        if kind in ("pose", "depth"):  # карта другого размера — приводим к размеру результата
            cmap = _o(g.add("ImageScale", image=cmap, upscale_method="lanczos", width=tw, height=th, crop="disabled"))
        enc = _o(g.add("VAEEncode", pixels=cmap, vae=_o(vae)))
        p_ref = _o(g.add("ReferenceLatent", conditioning=p_ref, latent=enc))
        n_ref = _o(g.add("ReferenceLatent", conditioning=n_ref, latent=enc))
        lat = enc
    else:
        lat = _o(g.add("EmptySD3LatentImage", width=w, height=h, batch_size=1))
    ks = g.add("KSampler", model=model, positive=p_ref, negative=n_ref, latent_image=lat, seed=seed,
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


def _anima(model_id, mode_id, params, files, ctx: _Ctx):
    """Шаблон image_anima_base_v1: UNETLoader → [LoRA] → KSampler(euler/simple); CLIPLoader qwen_3_06b_base
    (type stable_diffusion — sd.py узнаёт Qwen3-0.6B и берёт энкодер Anima), VAELoader qwen_image_vae,
    EmptyLatentImage. Anima Turbo (отдельный дистиллированный чекпойнт): 8 шагов, CFG 1; Base/Aesthetic: 30 шагов,
    CFG 4, негатив из карточки модели (+ теги против мозаики)."""
    md, w, h, _f, prompt, neg, seed = _common(model_id, mode_id, params)
    d = md["defaults"]
    g = _G()
    if model_id == "anima_turbo":
        unet_name = params.get("model_file") or ctx.name("anima_turbo")
    else:
        unet_name = params.get("model_file") or ctx.name(ctx.vfile("anima_aesthetic", "anima_base"))
    te, vae_n = ctx.need("qwen3_06b_base", "qwen_image_vae")
    model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
    model = _apply_loras(g, model, params.get("loras"))
    clip = g.add("CLIPLoader", clip_name=te, type="stable_diffusion", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    steps = _num(params, "steps", d["steps"], int)
    cfg = _num(params, "cfg", d["cfg"])
    negn = g.add("CLIPTextEncode", clip=_o(clip), text=(neg if model_id == "anima" else "") or "")
    lat = g.add("EmptyLatentImage", width=w, height=h, batch_size=1)
    ks = g.add("KSampler", model=model, positive=_o(pos), negative=_o(negn), latent_image=_o(lat), seed=seed,
               steps=steps, cfg=cfg, sampler_name="euler", scheduler="simple", denoise=1.0)
    _save_image(g, _o(g.add("VAEDecode", samples=_o(ks), vae=_o(vae))), _prefix(model_id, mode_id))
    return g.nodes


def _z_image(model_id, mode_id, params, files, ctx: _Ctx):
    """Шаблоны image_z_image_turbo / image_z_image / image_z_image_turbo_fun_union_controlnet:
    UNETLoader → [LoRA] → [QwenImageDiffsynthControlnet] → ModelSamplingAuraFlow(3) → KSampler(res_multistep/simple);
    CLIPLoader qwen_3_4b (type lumina2), VAELoader ae, EmptySD3LatentImage. Turbo: 8 шагов, CFG 1, негатив —
    ConditioningZeroOut; базовая: 25 шагов, CFG 4, негативный CLIPTextEncode."""
    turbo = model_id == "z_image_turbo"
    md, w, h, _f, prompt, neg, seed = _common(model_id, mode_id, params)
    d = md["defaults"]
    g = _G()
    if turbo:
        cands = ("zit_bf16", "zit_int8", "zit_nvfp4")
    else:
        cands = ("zi_bf16", "zi_int8")
    unet_name = params.get("model_file") or ctx.name(ctx.vfile(*cands))
    te = ctx.name(ctx.vfile("qwen3_4b", "qwen3_4b_fp8") if (ctx.variant or {}).get("files") else
                  ctx.first("qwen3_4b_fp8", "qwen3_4b"))
    vae_n = ctx.name("flux_ae")
    model = _o(g.add("UNETLoader", unet_name=unet_name, weight_dtype=ctx.weight_dtype()))
    model = _apply_loras(g, model, params.get("loras"))
    clip = g.add("CLIPLoader", clip_name=te, type="lumina2", device="default")
    vae = g.add("VAELoader", vae_name=vae_n)
    pos = g.add("CLIPTextEncode", clip=_o(clip), text=prompt)
    if mode_id == "control":
        name = (files or {}).get("control_image")
        if not name:
            raise WorkflowError("Загрузите фото-пример (или готовую карту позы/глубины/контуров)")
        src = _o(g.add("LoadImage", image=name))
        if (params.get("ref_size") or "ref") == "ref":
            base = _o(g.add("ImageScaleToMaxDimension", image=src, upscale_method="lanczos", largest_size=1024))
            gs = g.add("GetImageSize", image=base)
            tw, th = _o(gs, 0), _o(gs, 1)
        else:
            base = _o(g.add("ImageScale", image=src, upscale_method="lanczos", width=w, height=h, crop="center"))
            tw, th = w, h
        kind = _preproc_kind(params)
        cmap = _preprocess(g, base, kind, ctx, params, False, CANNY[model_id])
        if kind in ("pose", "depth"):
            cmap = _o(g.add("ImageScale", image=cmap, upscale_method="lanczos", width=tw, height=th, crop="disabled"))
        patch = g.add("ModelPatchLoader", name=ctx.name("zit_fun_union"))
        model = _o(g.add("QwenImageDiffsynthControlnet", model=model, model_patch=_o(patch), vae=_o(vae), image=cmap,
                         strength=_strength(params, 1.0)))
        lat = g.add("EmptySD3LatentImage", width=tw, height=th, batch_size=1)
    else:
        lat = g.add("EmptySD3LatentImage", width=w, height=h, batch_size=1)
    model = _o(g.add("ModelSamplingAuraFlow", model=model, shift=3.0))
    cfg = _num(params, "cfg", d["cfg"])
    if turbo or cfg <= 1.0:
        negc = _o(g.add("ConditioningZeroOut", conditioning=_o(pos)))
    else:
        negc = _o(g.add("CLIPTextEncode", clip=_o(clip), text=neg))
    ks = g.add("KSampler", model=model, positive=_o(pos), negative=negc, latent_image=_o(lat), seed=seed,
               steps=_num(params, "steps", d["steps"], int), cfg=cfg, sampler_name="res_multistep",
               scheduler="simple", denoise=1.0)
    _save_image(g, _o(g.add("VAEDecode", samples=_o(ks), vae=_o(vae))), _prefix(model_id, mode_id))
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
    "z_image_turbo": lambda *a: _z_image("z_image_turbo", *a), "z_image": lambda *a: _z_image("z_image", *a),
    "anima": lambda *a: _anima("anima", *a), "anima_turbo": lambda *a: _anima("anima_turbo", *a),
}


TE_LOADERS = {"CLIPLoader", "DualCLIPLoader", "TripleCLIPLoader", "QuadrupleCLIPLoader", "LTXAVTextEncoderLoader"}


def build_prompt(model_id: str, mode_id: str, params: dict, files: dict, installed_files: dict) -> dict:
    """Возвращает API-промпт ComfyUI {node_id: {class_type, inputs}}. Бросает WorkflowError /
    MissingFilesError (с .file_ids) с понятным русским текстом."""
    if model_id not in _BUILDERS:
        m = _model(model_id)
        raise WorkflowError(m.get("unsupported_reason") or f"Генерация моделью {m.get('name')} не поддерживается")
    _mode_def(model_id, mode_id)
    ctx = _Ctx(model_id, dict(params or {}), installed_files or {})
    prompt = _BUILDERS[model_id](mode_id, dict(params or {}), dict(files or {}), ctx)
    # Текстовый энкодер на процессоре: освобождает видеопамять под саму модель генерации.
    if (params or {}).get("te_device") == "cpu":
        for node in prompt.values():
            if node.get("class_type") in TE_LOADERS and "device" in node.get("inputs", {}):
                node["inputs"]["device"] = "cpu"
    return prompt


def required_files(model_id: str, mode_id: str, params: dict | None = None,
                   installed_files: dict | None = None) -> list[str]:
    """file_id каталога, которые нужны для режима с данными params (с учётом установленных альтернатив)."""
    params = dict(params or {})
    params.setdefault("prompt", "x")
    files_all = load_catalog().get("files", {})
    inst = dict(installed_files or {})
    fake: dict[str, str] = {}
    dummy = {"start_image": "a.png", "end_image": "b.png", "control_image": "c.png", "ref_image": "r.png",
             "ref_image_1": "r1.png"}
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


# ------------------------------------------------------------------ «Вшить LoRA в модель»
# Граф: загрузчик диффузионной модели ровно как в генерации (UNETLoader с файлом варианта; для чекпойнтов —
# CheckpointLoaderSimple) → цепочка LoraLoaderModelOnly (SDXL: LoraLoader, модель + энкодер) → ModelSave
# (чекпойнты: CheckpointSave). Файл пишется в папку вывода ComfyUI: <output>/<prefix>_00001_.safetensors.
# weight_dtype всегда "default": вшиваем в веса в том виде, в каком они лежат в файле (FP16 остаётся FP16).

BAKE_BLOCKED = {
    "ltx23": ("LTX-2.3 хранится одним чекпойнтом: модель + видео-VAE + аудио-VAE + текстовый коннектор. ComfyUI "
              "умеет сохранить из него только модель и видео-VAE — звук и текстовая часть пропали бы, и файл не "
              "запустился бы. Подключайте LoRA при генерации (блок «LoRA» на вкладке «Создать»)."),
}


def _bake_parts_raw(model_id: str, variant: dict | None) -> list[dict]:
    """Части модели, в которые можно вшить LoRA: [{id, title, files: {main|high|low: file_id}, modes, loader}]."""
    vid = (variant or {}).get("id")
    vf = set((variant or {}).get("files") or [])

    def vfile(*c):
        for x in c:
            if x in vf:
                return x
        return c[0]

    P = lambda pid, title, files, modes, loader="unet": {"id": pid, "title": title, "files": files,  # noqa: E731
                                                          "modes": modes, "loader": loader}
    if model_id == "wan22_ti2v_5b":
        return [P("main", "Основная модель (текст → видео, кадр → видео, фото)", {"main": "wan22_ti2v_5b_fp16"},
                  ["t2v", "t2i", "i2v"]),
                P("fun_control", "Fun Control 5B (управление глубиной / контуром / позой)",
                  {"main": "wan22_fun_control_5b_bf16"}, ["depth"]),
                P("fun_inpaint", "Fun Inpaint 5B (первый + последний кадр)", {"main": "wan22_fun_inpaint_5b_bf16"},
                  ["flf"])]
    if model_id == "wan22_14b":
        prec = "fp16" if vid == "fp16" else "fp8"
        return [P("t2v", "Текст → видео / фото (high + low noise)",
                  {"high": f"wan22_t2v_high_14b_{prec}", "low": f"wan22_t2v_low_14b_{prec}"}, ["t2v", "t2i"]),
                P("i2v", "Кадр → видео, первый + последний кадр (high + low noise)",
                  {"high": f"wan22_i2v_high_14b_{prec}", "low": f"wan22_i2v_low_14b_{prec}"}, ["i2v", "flf"])]
    if model_id == "hunyuan15":
        return [P("t2v", "Текст → видео", {"main": "hy15_720p_t2v_fp16"}, ["t2v"]),
                P("i2v", "Кадр → видео", {"main": "hy15_720p_i2v_fp16"}, ["i2v"])]
    if model_id == "flux1_dev" and vid == "dev_fp8_ckpt":
        return [P("main", "Чекпойнт целиком (модель + энкодеры + VAE)", {"main": "flux1_dev_fp8_ckpt"}, [], "ckpt")]
    if model_id == "sdxl":
        return [P("main", "Чекпойнт целиком (LoRA вшивается и в модель, и в текстовый энкодер)",
                  {"main": "sdxl_base"}, [], "ckpt_clip")]
    single = {
        "ltx25": lambda: vfile("ltx25_int8", "ltx25_fp8_unsloth"),
        "minimax_h3": lambda: "mmh3_int8",
        "krea2_turbo": lambda: vfile("krea2_turbo_fp8", "krea2_turbo_int8"),
        "flux2_dev": lambda: "flux2_dev_fp8mixed",
        "flux2_klein_4b": lambda: vfile("klein4b_bf16", "klein4b_fp8"),
        "flux2_klein_9b": lambda: "klein9b_fp8",
        "flux1_dev": lambda: vfile("flux1_krea_dev_fp8", "flux1_dev_fp16"),
        "qwen_image": lambda: vfile("qwen_image_fp8", "qwen_image_bf16"),
        "z_image_turbo": lambda: vfile("zit_bf16", "zit_int8", "zit_nvfp4"),
        "z_image": lambda: vfile("zi_bf16", "zi_int8"),
        "anima": lambda: vfile("anima_aesthetic", "anima_base"),
        "anima_turbo": lambda: "anima_turbo",
        "ideogram4": lambda: "ideogram4_int8" if vid == "int8" else "ideogram4_fp8",
    }
    if model_id in single:
        title = "Основная модель" + (" (unconditional-модель не меняется)" if model_id == "ideogram4" else "")
        return [P("main", title, {"main": single[model_id]()}, [])]
    return []


def _precision_of(name: str) -> str:
    n = (name or "").lower()
    if n.endswith(".gguf") or "gguf" in n:
        return "gguf"
    if "nvfp4" in n or "_fp4" in n or "mxfp4" in n:
        return "nvfp4"
    if "int8" in n or "int4" in n:
        return "int8"
    if "fp8" in n or "e4m3" in n or "e5m2" in n:
        return "fp8"
    if "bf16" in n:
        return "bf16"
    if "fp32" in n:
        return "fp32"
    return "fp16"


def bake_info(model_id: str, variant_id: str | None = None) -> dict:
    """Можно ли вшивать LoRA в модель/вариант: {supported, reason, parts, precision, full_variant, lora_target}.
    precision — по файлам частей ("fp16"/"bf16"/"fp8"/"int8"/"nvfp4"/"gguf")."""
    try:
        m = _model(model_id)
    except WorkflowError as e:
        return {"supported": False, "reason": str(e), "parts": []}
    if model_id in BAKE_BLOCKED:
        return {"supported": False, "reason": BAKE_BLOCKED[model_id], "parts": []}
    if m.get("kind") == "describe":
        return {"supported": False, "reason": "Это модель описания картинок, а не генерации — LoRA к ней не вшиваются",
                "parts": []}
    if model_id not in _BUILDERS or m.get("supported") is False:
        return {"supported": False, "reason": m.get("unsupported_reason") or "Модель не поддерживается", "parts": []}
    vs = m.get("variants") or []
    v = next((x for x in vs if x.get("id") == variant_id), vs[0] if vs else None)
    files = load_catalog().get("files", {})
    parts = _bake_parts_raw(model_id, v)
    if not parts:
        return {"supported": False, "reason": "Для этой модели вшивание LoRA не предусмотрено", "parts": []}
    for p in parts:
        p["precision"] = _precision_of(" ".join(f + " " + (files.get(f) or {}).get("filename", f) for f in p["files"].values()))
        p["dir"] = (files.get(next(iter(p["files"].values()))) or {}).get("dir", "diffusion_models")
    prec = parts[0]["precision"]
    full = None
    for x in vs:   # вариант модели в полной точности — рекомендовать при FP8/INT8
        xp = _bake_parts_raw(model_id, x)
        if xp and all(_precision_of(" ".join(f + " " + (files.get(f) or {}).get("filename", f) for f in q["files"].values()))
                      in ("fp16", "bf16", "fp32") for q in xp[:1]):
            full = {"id": x["id"], "title": x.get("title", x["id"])}
            break
    return {"supported": True, "reason": "", "parts": parts, "precision": prec, "full_variant": full,
            "variant": (v or {}).get("id"), "lora_target": model_id == "wan22_14b",
            "lora_clip": model_id == "sdxl"}


def build_bake(model_id: str, variant_id: str | None, part_id: str, loras: list, installed_files: dict,
               prefix: str, base_override: dict | None = None, only_slots: list | None = None) -> tuple[dict, dict]:
    """Граф «вшить LoRA». Возвращает (prompt, saves): saves = {"main"|"high"|"low": filename_prefix} —
    только для частей, в которые реально попадает хотя бы одна LoRA. base_override: {"main"/"high"/"low":
    имя файла как видит ComfyUI} — вшивать в свои веса вместо файла каталога. only_slots — собрать граф только
    для этих частей (Wan 14B: high и low по очереди, чтобы в ОЗУ одновременно была одна модель)."""
    info = bake_info(model_id, variant_id)
    if not info["supported"]:
        raise WorkflowError(info["reason"])
    part = next((p for p in info["parts"] if p["id"] == part_id), None)
    if part is None:
        raise WorkflowError(f"Неизвестная часть модели: {part_id}")
    if info["precision"] == "gguf" or part["precision"] == "gguf":
        raise WorkflowError("GGUF-веса нельзя изменить: ComfyUI не умеет сохранять квантованный GGUF. "
                            "Выберите вариант модели FP16/BF16 или FP8.")
    los = [lo for lo in (loras or []) if (lo.get("file") or lo.get("name"))]
    if not los:
        raise WorkflowError("Выберите хотя бы одну LoRA")
    inst = installed_files or {}
    over = base_override or {}

    def fname(slot):
        if over.get(slot):
            return over[slot]
        fid = part["files"][slot]
        if fid not in inst:
            raise MissingFilesError([fid])
        return inst[fid]

    g = _G()
    saves: dict[str, str] = {}
    if part["loader"] in ("ckpt", "ckpt_clip"):
        ck = g.add("CheckpointLoaderSimple", ckpt_name=fname("main"))
        if part["loader"] == "ckpt_clip":
            model, clip = _apply_loras(g, _o(ck, 0), los, clip_ref=_o(ck, 1))
        else:
            model, clip = _apply_loras(g, _o(ck, 0), los), _o(ck, 1)
        g.add("CheckpointSave", model=model, clip=clip, vae=_o(ck, 2), filename_prefix=prefix + "_main")
        saves["main"] = prefix + "_main"
        return g.nodes, saves
    slots = ["high", "low"] if "high" in part["files"] else ["main"]
    for slot in slots:
        target = slot if slot in ("high", "low") else "both"
        mine = [lo for lo in los if target == "both" or lo.get("target", "both") in ("both", target)]
        if not mine or (only_slots and slot not in only_slots):
            continue
        m = _o(g.add("UNETLoader", unet_name=fname(slot), weight_dtype="default"))
        m = _apply_loras(g, m, mine, target)
        g.add("ModelSave", model=m, filename_prefix=f"{prefix}_{slot}")
        saves[slot] = f"{prefix}_{slot}"
    if not saves:
        raise WorkflowError("Ни одна LoRA не попадает в выбранную часть модели (проверьте «куда вшить»)")
    return g.nodes, saves


# ------------------------------------------------------------------ «Промпт с референса (JSON)»
# Только нативные узлы ComfyUI 0.46: LoadImage → ImageScaleToTotalPixels (≈1 Мп: Qwen3.5 VL берёт картинку почти в
# исходном размере — 12 Мп дали бы ~12 тыс. токенов) → CLIPLoader (text_encoders/qwen3.5_*; type "stable_diffusion":
# для Qwen3.5 sd.py выбирает обычный qwen35 по ширине слоя, особые типы moss_image/pan2 не нужны) →
# TextGenerateV2 (images.image1, системный промпт, без «размышлений») → PreviewAny (текст в /history).
DESCRIBE_MODEL = "qwen35_vl_describe"


def build_describe(params: dict, files: dict, installed_files: dict) -> tuple[dict, str]:
    """(API-промпт, id выходного узла PreviewAny). params: variant, prompt, system_prompt, max_length, seed,
    temperature, megapixels, text_only (без картинки — правка готового JSON). files: {"image": "<имя в ComfyUI/input>"}."""
    params = dict(params or {})
    text_only = bool(params.get("text_only"))      # «Правка дизайн-скрипта словами»: только текст, без картинки
    if not text_only and not (files or {}).get("image"):
        raise WorkflowError("Загрузите картинку-референс")
    ctx = _Ctx(DESCRIBE_MODEL, params, installed_files or {})
    te = ctx.name((ctx.variant or {}).get("files", [None])[0])
    g = _G()
    imgs = {}
    if not text_only:
        img = _o(g.add("LoadImage", image=files["image"]))
        mp = max(0.1, min(4.0, float(params.get("megapixels") or 1.0)))
        imgs["images.image1"] = _o(g.add("ImageScaleToTotalPixels", image=img, upscale_method="area", megapixels=mp,
                                          resolution_steps=32))
    clip = _o(g.add("CLIPLoader", clip_name=te, type="stable_diffusion",
                    device="cpu" if params.get("te_device") == "cpu" else "default"))
    temp = float(params.get("temperature", 0.6))
    sampling = ({"sampling_mode": "off"} if temp <= 0 else
                {"sampling_mode": "on", "sampling_mode.temperature": round(temp, 3),
                 "sampling_mode.top_k": int(params.get("top_k", 20)), "sampling_mode.top_p": float(params.get("top_p", 0.9)),
                 "sampling_mode.min_p": 0.0, "sampling_mode.repetition_penalty": float(params.get("repetition_penalty", 1.05)),
                 "sampling_mode.presence_penalty": 0.0,
                 "sampling_mode.seed": int(params.get("seed", 0)) % (2 ** 63)})
    gen = g.add("TextGenerateV2", clip=clip, prompt=str(params.get("prompt") or "Describe this image."),
                **imgs, max_length=int(params.get("max_length", 1500)), **sampling,
                thinking=False, use_default_template=True, mtp="auto",
                system_prompt=str(params.get("system_prompt") or ""))
    out = g.add("PreviewAny", source=_o(gen, 0))
    return g.nodes, out
