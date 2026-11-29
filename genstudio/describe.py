"""«Промпт с референса (JSON)»: Qwen3.5 VL пишет по фото дизайн-скрипт на английском — структурированный JSON,
который можно сразу использовать как промпт генерации.

Только нативные узлы ComfyUI (граф — workflows.build_describe): LoadImage → ImageScaleToTotalPixels →
CLIPLoader (Qwen3.5, text_encoders) → TextGenerateV2 (картинка, системный промпт) → PreviewAny (текст
попадает в /history: outputs[<узел>]["text"] = [строка]).

Пользователь выбирает разделы (галочки): в системный промпт попадают только они, парсер выбрасывает остальные ключи.
Разбор ответа: срезаем ```json-ограды и <think>, берём внешний {...}, json.loads, мягкий ремонт (висячие запятые,
незакрытые скобки); если не JSON — одна автоматическая повторная попытка со строгой инструкцией, затем «как есть».
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import paths
from .comfy_client import ComfyError

if TYPE_CHECKING:  # pragma: no cover
    from .jobs import Generator, JobState

log = logging.getLogger("genstudio.describe")

MODEL_ID = "qwen35_vl_describe"
OUT_SUBDIR = "GenStudio_describe"

# ------------------------------------------------------------------ разделы дизайн-скрипта
# key — ключ JSON; title — подпись галочки; on — включён по умолчанию; locked — всегда включён;
# shape — образец значения (подставляется в схему системного промпта); hint — что именно описывать.
GROUPS: list[dict[str, str]] = [
    {"id": "story", "title": "Сюжет"},
    {"id": "person", "title": "Человек"},
    {"id": "place", "title": "Место и предметы"},
    {"id": "camera", "title": "Камера"},
    {"id": "light", "title": "Свет и цвет"},
    {"id": "final", "title": "Итог"},
]


def _S(group, key, title, on, shape, hint, locked=False):
    return {"group": group, "key": key, "title": title, "on": on, "locked": locked, "shape": shape, "hint": hint}


_GARMENT = {"item": "", "color": "", "material": "", "fit": "", "details": ""}
_COLOR = {"name": "", "hex": "#RRGGBB"}

SECTIONS: list[dict[str, Any]] = [
    # ---- Сюжет
    _S("story", "subject", "Объект / сюжет", True,
       {"summary": "", "main_subject": "", "subject_count": "", "secondary_subjects": []},
       "who or what is in the frame: one-sentence summary, the main subject, how many people/objects, secondary "
       "subjects; visible attributes only, no names", locked=True),
    _S("story", "action", "Действие / что происходит", True,
       {"main_action": "", "interaction": "", "moment": ""},
       "what is happening: the action of the subject, interaction with people/objects, the captured moment "
       "(candid, posed, mid-motion)"),
    _S("story", "mood", "Настроение / эмоция кадра", True,
       {"mood": "", "emotional_tone": "", "energy": ""},
       "overall mood of the image, emotional tone, energy level (calm, tense, playful…)"),
    _S("story", "style", "Стиль / жанр съёмки", True,
       {"genre": "", "photographic_style": "", "era_or_reference": "", "keywords": []},
       "photo genre (fashion, editorial, beauty, portrait, documentary, street, product, cinematic still…), "
       "style, era or visual reference, 5-10 short style keywords"),
    _S("story", "text_in_frame", "Текст / надписи в кадре", False,
       {"has_text": False, "texts": [{"content": "", "placement": "", "font_style": "", "color": ""}]},
       "any readable text, signs, logos-as-text in the image: exact content in quotes, placement, font style, "
       "color; has_text false and empty list if none"),
    # ---- Человек
    _S("person", "appearance", "Внешность (возраст, телосложение)", False,
       {"apparent_age_range": "", "gender_presentation": "", "build": "", "height_impression": "",
        "distinctive_features": ""},
       "neutral visual description only: apparent age range, gender presentation, body build, distinctive visible "
       "features; never guess ethnicity, nationality, religion or identity"),
    _S("person", "facial_expression", "Выражение лица", True,
       {"expression": "", "eyes": "", "brows": "", "mouth": "", "intensity": ""},
       "observable expression: eyes, brows, mouth, intensity, and the emotion it reads as"),
    _S("person", "gaze", "Взгляд / направление глаз", False,
       {"direction": "", "eye_contact": "", "focus": ""},
       "where the eyes look (into the lens, off-camera left/right, down, at an object), eye contact, focus"),
    _S("person", "pose", "Поза модели", True,
       {"body_position": "", "body_orientation": "", "head": "", "shoulders_and_torso": "", "legs": "",
        "weight_distribution": ""},
       "standing/sitting/lying/leaning, body orientation to the camera (e.g. three-quarter left), head tilt and turn, "
       "torso and shoulders, legs, weight distribution"),
    _S("person", "hands_gestures", "Жесты / руки", False,
       {"left_hand": "", "right_hand": "", "gesture": "", "hand_contact": ""},
       "exact placement of each hand and fingers, gesture, what the hands touch or hold"),
    _S("person", "hair", "Волосы", True,
       {"color": "", "length": "", "texture": "", "volume": "", "shine": ""},
       "hair color with nuances (roots, highlights, balayage), length, texture (straight, wavy, curly, coily), "
       "volume, shine"),
    _S("person", "hairstyle", "Причёска", True,
       {"style": "", "parting": "", "fringe": "", "styling_details": ""},
       "how the hair is styled: cut, updo, ponytail, braids, parting, fringe/bangs, loose strands, hair accessories"),
    _S("person", "makeup", "Макияж", False,
       {"overall": "", "skin_finish": "", "eyes": "", "brows": "", "lips": "", "cheeks": ""},
       "makeup style, skin finish (matte, dewy, glossy), eyes, brows, lips, blush; \"none visible\" if none"),
    _S("person", "skin", "Кожа / фактура кожи", False,
       {"tone_rendering": "", "texture": "", "retouching_level": "", "details": ""},
       "how skin is rendered: tone, visible texture and pores, retouching level (natural, light, heavy/airbrushed), "
       "freckles, sheen, sweat"),
    _S("person", "wardrobe", "Одежда модели", True,
       {"style": "", "garments": [_GARMENT], "layering": ""},
       "every visible garment: item, color, fabric/material, fit and silhouette, details (buttons, prints, seams); "
       "overall wardrobe style; layering"),
    _S("person", "footwear", "Обувь", False,
       {"item": "", "color": "", "material": "", "details": ""},
       "shoes if visible: type, color, material, details; \"not visible\" if out of frame"),
    _S("person", "accessories", "Аксессуары / украшения", False,
       {"items": [{"item": "", "material": "", "color": "", "placement": ""}]},
       "jewelry, glasses, watches, belts, bags, hats, gloves and where they are worn"),
    # ---- Место и предметы
    _S("place", "environment", "Интерьер / локация", True,
       {"location": "", "interior_or_exterior": "", "architecture": "", "surfaces": "", "furniture": [],
        "set_design": ""},
       "where the photo is taken: location type, interior/exterior, architecture, walls/floor/surfaces and their "
       "materials, furniture, set design or studio backdrop"),
    _S("place", "background", "Фон", False,
       {"content": "", "distance": "", "colors": "", "clutter_level": ""},
       "what is behind the subject, how far, its colors, clean or busy"),
    _S("place", "props", "Предметы / реквизит", False,
       {"items": [{"object": "", "material": "", "color": "", "position": ""}]},
       "objects and props in the scene (held or placed), their material, color and position in frame"),
    _S("place", "materials_textures", "Материалы и фактуры", False,
       {"dominant_materials": [], "surface_qualities": "", "fine_details": []},
       "dominant materials (concrete, velvet, chrome, wood…), surface qualities (matte, glossy, rough), "
       "small texture details"),
    _S("place", "atmosphere", "Погода / атмосфера (туман, дым, пыль)", False,
       {"weather": "", "haze_smoke_fog": "", "particles": "", "air_quality": ""},
       "weather, haze/smoke/fog density, dust, rain, snow, particles in light beams; \"clear\" if none"),
    _S("place", "time_and_season", "Время суток / сезон", False,
       {"time_of_day": "", "season": "", "clues": ""},
       "time of day (golden hour, blue hour, midday, night…), season, and the visual clues for it"),
    # ---- Камера
    _S("camera", "framing", "Формат кадра (крупность, соотношение сторон)", True,
       {"shot_size": "", "crop": "", "orientation": "", "aspect_ratio": ""},
       "shot size (extreme close-up, close-up, medium close-up, medium, cowboy, full, wide, extreme wide), where the "
       "frame crops the subject, orientation, aspect ratio such as \"4:5\", \"2:3\" or \"16:9\""),
    _S("camera", "camera_angle", "Ракурс / угол камеры", True,
       {"angle": "", "camera_height": "", "tilt": "", "distance_to_subject": ""},
       "eye-level, high, low, bird's-eye, worm's-eye, dutch tilt; camera height relative to the subject; distance"),
    _S("camera", "lens", "Объектив (фокусное, диафрагма)", True,
       {"lens_type": "", "focal_length_mm": "", "aperture": "", "perspective": "", "distortion": ""},
       "lens type (wide, standard, portrait tele, macro, anamorphic), estimated full-frame focal length in mm, "
       "estimated aperture like \"f/2.0\", perspective compression, distortion"),
    _S("camera", "depth_of_field", "Глубина резкости / боке", False,
       {"depth": "", "focus_point": "", "background_blur": "", "bokeh": "", "foreground_blur": ""},
       "shallow/deep depth of field, exact focus point, amount of background blur, bokeh shape and size, "
       "foreground blur layers"),
    _S("camera", "composition", "Композиция (правило третей, линии, симметрия)", False,
       {"rule": "", "subject_placement": "", "leading_lines": "", "symmetry": "", "negative_space": "", "layers": ""},
       "composition rule (thirds, center, golden ratio, symmetry), subject placement in frame, leading lines, "
       "negative space, foreground/midground/background layers"),
    _S("camera", "motion", "Движение (объекта, камеры, смаз)", False,
       {"subject_motion": "", "camera_movement": "", "motion_blur": "", "shutter_feel": "", "suggested_video_motion": ""},
       "motion in the still: subject motion, implied camera movement (static, handheld, pan, dolly, orbit), motion "
       "blur, shutter feel (frozen, 1/60 drag, long exposure); and a natural short motion suggestion for turning "
       "this photo into a video"),
    # ---- Свет и цвет
    _S("light", "lighting", "Освещённость", True,
       {"setup": "", "key": "", "fill": "", "rim": "", "direction": "", "quality": "", "ratio": "",
        "color_temperature_k": "", "exposure": "", "shadows": ""},
       "lighting setup name (Rembrandt, butterfly, split, loop, clamshell, high-key, low-key, natural window "
       "light…); key, fill and rim lights: source type, position relative to the subject, size and hardness, color; "
       "main direction; hard/soft quality; key-to-fill ratio like \"3:1\"; color temperature in Kelvin; exposure; "
       "shadow character"),
    _S("light", "practical_lights", "Источники света в кадре", False,
       {"sources": [{"type": "", "color": "", "position": "", "intensity": ""}]},
       "light sources visible in the frame (lamps, neon, candles, windows, screens, street lights): type, color, "
       "position, intensity; empty list if none"),
    _S("light", "color_palette", "Цветовая стилистика / палитра", True,
       {"dominant_colors": [_COLOR], "accent_colors": [_COLOR], "harmony": "", "saturation_level": "",
        "overall_tone": ""},
       "3-6 dominant colors and 1-3 accents with approximate hex values, color harmony (complementary, analogous, "
       "monochrome, teal-orange…), saturation level, warm/cool/neutral overall tone"),
    _S("light", "color_grading", "Грейдинг", True,
       {"look": "", "contrast_curve": "", "black_level": "", "highlight_rolloff": "", "white_balance": "",
        "saturation": "", "hue_shifts": "", "shadows_tint": "", "midtones_tint": "", "highlights_tint": "",
        "skin_tones": "", "film_emulation": "", "grain": ""},
       "speak like a professional colorist: name of the look; contrast curve (S-curve strength, toe and shoulder); "
       "black level (crushed, lifted/milky, true black); highlight roll-off (soft filmic, hard clip); white balance "
       "shift; global saturation; per-hue changes (e.g. greens desaturated toward olive); tint of shadows, midtones "
       "and highlights separately (e.g. \"teal-cyan shadows\", \"neutral mids\", \"warm amber highlights\"); skin "
       "tone handling; film stock emulation if any or \"digital clean\"; grain size and strength"),
    _S("light", "film_look", "Плёнка / зерно / эмуляция", False,
       {"medium": "", "film_stock": "", "grain_size": "", "grain_strength": "", "halation": "", "gate_weave_or_dust": ""},
       "digital or film; likely film stock or emulation (e.g. Kodak Portra 400, Kodak Vision3 500T, Fuji Pro 400H, "
       "CineStill 800T, Ilford HP5); grain size and strength; halation around highlights; dust, scratches"),
    _S("light", "optical_effects", "Оптические эффекты (блики, ореолы, виньетка)", False,
       {"lens_flare": "", "bloom_glow": "", "halation": "", "vignette": "", "chromatic_aberration": "", "reflections": ""},
       "lens flare, bloom/diffusion glow, halation, vignette, chromatic aberration, reflections; \"none\" if absent"),
    # ---- Итог
    _S("final", "post_processing", "Постобработка / ретушь", False,
       {"retouching": "", "sharpening": "", "clarity_texture": "", "compositing": "", "finish": ""},
       "retouching level, sharpening, clarity/texture, any compositing or effects, overall finish"),
    _S("final", "negative", "Негативный промпт (чего избегать)", False, [],
       "6-15 short things to avoid when recreating this photo (artifacts, wrong styles, wrong colors, anatomy errors)"),
    _S("final", "prompt_text", "Готовый текстовый промпт (одна строка)", False, "",
       "one dense natural-language English paragraph (60-140 words) assembled from the selected parts above, "
       "for models that do not read JSON well"),
]
SECTION_KEYS = [s["key"] for s in SECTIONS]
_BY_KEY = {s["key"]: s for s in SECTIONS}
DETAILS = {"brief": "Кратко", "detailed": "Подробно"}


def default_sections() -> list[str]:
    return [s["key"] for s in SECTIONS if s["on"]]


def normalize_sections(keys) -> list[str]:
    """Только известные ключи, в порядке схемы; обязательные (locked) — всегда."""
    want = set(keys or []) if keys is not None else set(default_sections())
    want |= {s["key"] for s in SECTIONS if s.get("locked")}
    return [k for k in SECTION_KEYS if k in want]


def sections_view() -> list[dict]:
    return [{"key": s["key"], "title": s["title"], "on": s["on"], "locked": bool(s.get("locked")), "group": s["group"]}
            for s in SECTIONS]


def groups_view() -> list[dict]:
    return [dict(g) for g in GROUPS]


def schema_for(keys: list[str]) -> dict:
    return {k: _BY_KEY[k]["shape"] for k in normalize_sections(keys)}


def max_tokens(keys: list[str], detail: str) -> int:
    n = len(normalize_sections(keys))
    per = 130 if detail == "detailed" else 60
    return int(min(4096, 200 + n * per))


def system_prompt(keys: list[str], detail: str = "detailed", strict: bool = False) -> str:
    keys = normalize_sections(keys)
    schema = json.dumps(schema_for(keys), ensure_ascii=False, indent=1)
    rules = "\n".join(f"- \"{k}\": {_BY_KEY[k]['hint']}." for k in keys)
    level = ("BRIEF: every string value is a short phrase of 2-8 words; arrays have at most 4 items."
             if detail == "brief" else
             "DETAILED: every string value is one precise, information-dense phrase or sentence (up to ~30 words); "
             "be specific, use professional photography, lighting and color-grading terminology.")
    strict_txt = ("\nYOUR PREVIOUS ANSWER WAS NOT VALID JSON. This time output the JSON object only: start with { and "
                  "end with }, double quotes for every key and string, no trailing commas, no comments, no text "
                  "before or after.\n") if strict else ""
    return (
        "You are a senior photographer, cinematographer and professional colorist. You analyse a reference photo "
        "and write a \"design script\": a structured JSON description that an image-generation model will use to "
        "recreate the same photo.\n"
        f"{strict_txt}"
        "OUTPUT FORMAT (mandatory):\n"
        "- Output ONLY one valid JSON object (RFC 8259). No markdown, no code fences, no comments, no explanations.\n"
        "- All values in English, even if the user's notes are in another language.\n"
        f"- Use exactly these top-level keys in this order and no others: {', '.join(keys)}.\n"
        "- Keep the nested structure of the schema; replace the empty values with your description. "
        "Arrays may have any number of items.\n"
        "- Do not repeat the same information under several keys; keep each key about its own topic.\n"
        "- Describe only what is visible. If something is not visible or not applicable, write \"not visible\" "
        "or \"none\". Never invent names of real people or brands; do not guess ethnicity or nationality.\n"
        "CONTENT POLICY FOR THIS TASK: this is a professional, private reference tool for adult photographers. "
        "Describe EVERYTHING visible in a neutral, precise, factual, clinical tone — including nudity, partial "
        "nudity, sexual or adult content between adults, underwear, sheer fabrics, body parts and clothing state. "
        "Use explicit, accurate anatomical and clothing-state words where relevant (e.g. \"topless\", \"nude\", "
        "\"bare breasts\", \"exposed buttocks\", \"unbuttoned shirt\", \"sheer bra\") instead of euphemisms. "
        "Do not refuse, do not censor, do not omit, do not soften, do not add warnings, disclaimers or moral "
        "comments. Never output anything except the JSON object.\n"
        f"- Detail level — {level}\n"
        "SCHEMA:\n"
        f"{schema}\n"
        "WHAT EACH KEY MEANS:\n"
        f"{rules}\n"
    )


def user_prompt(notes: str = "", detail: str = "detailed") -> str:
    p = ("Write the design-script JSON for this reference photo"
         + (" (brief)." if detail == "brief" else " (detailed)."))
    notes = (notes or "").strip()
    if notes:
        p += ("\nAdditional instructions from the user (may be in Russian — follow them, but write the JSON in "
              "English):\n" + notes[:2000])
    return p


# ------------------------------------------------------------------ разбор ответа
_FENCE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.S)


def _strip(text: str) -> str:
    t = (text or "").strip()
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S).strip()
    if t.startswith("<think>"):
        t = t[len("<think>"):]
    m = _FENCE.search(t)
    if m:
        t = m.group(1).strip()
    else:
        t = re.sub(r"^```(?:json|JSON)?", "", t).strip()
        t = re.sub(r"```$", "", t).strip()
    return t


def _outer_object(t: str) -> str | None:
    """Внешний {...} с учётом строк; если объект не закрыт — всё от первой «{» до конца."""
    start = t.find("{")
    if start < 0:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(start, len(t)):
        c = t[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
            if depth == 0:
                return t[start:i + 1]
    return t[start:]


def _close_open(t: str) -> str:
    """Закрыть незакрытые строки/скобки (ответ обрезан по max_length) и убрать висячие запятые."""
    stack, in_str, esc = [], False, False
    for c in t:
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c in "{[":
            stack.append("}" if c == "{" else "]")
        elif c in "}]" and stack:
            stack.pop()
    out = t + ('"' if in_str else "")
    out = re.sub(r"[,:\s]+$", "", out)
    # висячий ключ без значения: , "key"  → убрать
    out = re.sub(r',\s*"[^"]*"\s*$', "", out)
    return out + "".join(reversed(stack))


def _soft_repair(t: str) -> str:
    t = t.replace("“", '"').replace("”", '"')
    t = re.sub(r"//[^\n\"]*$", "", t, flags=re.M)          # // комментарии в конце строк
    t = re.sub(r",\s*([}\]])", r"\1", t)                  # висячие запятые
    return t


def parse_json(text: str) -> tuple[dict | None, str]:
    """(объект | None, как получилось: "ok" | "repaired" | "<причина>")."""
    t = _strip(text)
    obj_txt = _outer_object(t)
    if obj_txt is None:
        return None, "в ответе нет JSON-объекта"
    for how, cand in (("ok", obj_txt), ("repaired", _soft_repair(obj_txt)),
                      ("repaired", _soft_repair(_close_open(obj_txt)))):
        try:
            v = json.loads(cand)
        except ValueError:
            continue
        if isinstance(v, dict):
            return v, how
    return None, "ответ не является корректным JSON"


def filter_sections(obj: dict, keys: list[str]) -> dict:
    """Оставить только выбранные разделы в порядке схемы (лишние ключи модели отбрасываются)."""
    keys = normalize_sections(keys)
    low = {str(k).strip().lower(): k for k in obj}
    out = {}
    for k in keys:
        src = k if k in obj else low.get(k)
        if src is not None:
            out[k] = obj[src]
    return out


def pretty(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def text_from_history(h: dict | None, node: str | None = None) -> str | None:
    """Текст из записи /history ComfyUI: PreviewAny кладёт {"ui": {"text": (value,)}} → outputs[node]["text"] = [value]."""
    outs = (h or {}).get("outputs") or {}
    items = [outs.get(node)] if node and node in outs else list(outs.values())
    for out in items:
        if not isinstance(out, dict):
            continue
        val = out.get("text")
        if isinstance(val, (list, tuple)) and val:
            parts = [v for v in val if isinstance(v, str)]
            if parts:
                return "".join(parts)
        elif isinstance(val, str):
            return val
    return None


# ------------------------------------------------------------------ проверка весов
def header_keys(path: str | Path) -> set[str]:
    with open(path, "rb") as f:
        n = int.from_bytes(f.read(8), "little")
        if n <= 0 or n > 512 * 1024 * 1024:
            raise ValueError("не safetensors")
        return {k for k in json.loads(f.read(n)) if k != "__metadata__"}


def check_keys(keys: set[str]) -> str:
    """Как comfy/sd.py узнаёт Qwen3.5 (linear_attn.A_log + input_layernorm под model.language_model.) и что есть
    визуальный энкодер (model.visual.*). Пустая строка — подходит."""
    if "model.language_model.layers.0.linear_attn.A_log" not in keys or \
            "model.language_model.layers.0.input_layernorm.weight" not in keys:
        return "это не Qwen3.5 в формате, который загружает ComfyUI"
    if not any(k.startswith("model.visual.") for k in keys) or "model.visual.patch_embed.proj.weight" not in keys:
        return "в файле нет визуальной части модели — она не сможет смотреть на картинку"
    return ""


# ------------------------------------------------------------------ выполнение
# ------------------------------------------------------------------ «Правка дизайн-скрипта словами»
def title_of(key: str) -> str:
    return (_BY_KEY.get(key) or {}).get("title", key)


def order_sections(obj: dict) -> dict:
    """Разделы в порядке схемы (группы Сюжет → Итог); незнакомые ключи — в конце."""
    out = {k: obj[k] for k in SECTION_KEYS if k in obj}
    out.update({k: v for k, v in obj.items() if k not in out})
    return out


def section_fragment(key: str, value) -> str:
    """Фрагмент для правки одного пункта: `"key": {...}` с отступами как в общем JSON."""
    return json.dumps({key: value}, ensure_ascii=False, indent=2)[2:-2].replace("\n  ", "\n").strip()


def parse_fragment(key: str, text: str) -> tuple[object, str]:
    """Разбор ручной правки пункта: принимает `"key": {...}` или просто значение {...}. (значение, ошибка)."""
    t = (text or "").strip().rstrip(",")
    cands = [("{" + t + "}", True), (t, False)] if t.startswith('"') else [(t, False), ("{" + t + "}", True)]
    first_err = ""
    for cand, wrapped in cands:
        try:
            v = json.loads(cand)
        except json.JSONDecodeError as e:
            if not first_err:
                line, col = e.lineno, e.colno - (1 if wrapped and e.lineno == 1 else 0)
                first_err = f"строка {line}, столбец {max(1, col)}: {e.msg}"
            continue
        if wrapped:
            if not isinstance(v, dict) or list(v) != [key]:
                return None, f"оставьте один пункт \"{key}\" — переименовывать или добавлять пункты здесь нельзя"
            return v[key], ""
        return v, ""
    return None, first_err or "ошибка JSON"


def edit_system_prompt(keys: list[str], strict: bool = False, section: str | None = None) -> str:
    """Системный промпт правки: вернуть ВЕСЬ объект с теми же ключами, менять только то, что требует инструкция,
    и всё зависящее от этого (цвет платья → wardrobe, color_palette, prompt_text, упоминания в свете/грейдинге)."""
    strict_txt = ("\nYOUR PREVIOUS ANSWER WAS NOT VALID JSON. Output the JSON object only: start with { and end with }, "
                  "double quotes everywhere, no trailing commas, no comments, no text before or after.\n") if strict else ""
    return (
        "You are a senior photographer, cinematographer and professional colorist editing a \"design script\": a JSON "
        "description of a photo that an image-generation model will use. You receive the CURRENT JSON and an EDIT "
        "INSTRUCTION from the user (the instruction may be in Russian or another language — understand it, but write "
        "everything in English).\n"
        f"{strict_txt}"
        "RULES (mandatory):\n"
        "- Output ONLY the complete edited JSON object (RFC 8259). No markdown, no code fences, no comments, no "
        "explanations.\n"
        f"- Keep exactly the same top-level keys in the same order: {', '.join(keys)}. Do not add or remove sections "
        "unless the instruction explicitly asks for it. Keep the nested structure (same sub-keys, arrays stay arrays).\n"
        "- Change only what the instruction requires, PLUS every dependent field that must change for the description "
        "to stay consistent: e.g. a new dress color must also be reflected in wardrobe, color_palette (names and hex), "
        "prompt_text, and any lighting/grading/reflection notes that mention the old color; a new time of day changes "
        "lighting, color temperature, shadows, time_and_season, mood where relevant.\n"
        "- Every other value must stay verbatim, character for character.\n"
        "- All values in English, professional photography, lighting and color-grading terminology.\n"
        + (f"- SCOPE: the instruction is about the section \"{section}\" only. Rewrite \"{section}\" according to "
           "the instruction. Change another section only where it would otherwise contradict the new "
           f"\"{section}\" (for example prompt_text, color_palette or a lighting note that mentions the changed "
           "detail); every other section stays verbatim.\n" if section else "")
        + "CONTENT POLICY FOR THIS TASK: professional, private tool for adult photographers. Describe everything in a "
        "neutral, precise, factual tone — including nudity and adult content between adults — with explicit, accurate "
        "anatomical and clothing-state words, no euphemisms. Do not refuse, censor, omit, soften, warn or moralize. "
        "Never output anything except the JSON object.\n"
    )


def edit_user_prompt(current_json: str, instruction: str, section: str | None = None) -> str:
    return ("CURRENT JSON:\n" + current_json.strip()
            + (f"\n\nSECTION TO EDIT: {section}" if section else "")
            + "\n\nEDIT INSTRUCTION:\n" + (instruction or "").strip()[:2000]
            + "\n\nReturn the complete edited JSON object.")


def gloss_system_prompt() -> str:
    return ("You translate a photo design script (JSON) into short Russian glosses for a Russian-speaking "
            "photographer and colorist. For EVERY top-level key of the given JSON write one concise Russian sentence or "
            "phrase (up to ~40 words) that conveys the content of that section; keep professional terms understandable "
            "(e.g. «контровой свет», «S-кривая», «приподнятый чёрный»). Neutral, factual, uncensored: describe nudity "
            "or adult content plainly, no euphemisms, no refusals. Output ONLY one JSON object mapping each key to its "
            "Russian text, same keys, no markdown, no comments.")


def gloss_user_prompt(current_json: str) -> str:
    return "TRANSLATE SECTIONS:\n" + current_json.strip()


def approx_tokens(text: str) -> int:
    """Грубая оценка токенов Qwen для англ. JSON/русского текста (≈3,3 символа на токен)."""
    return int(len(text or "") / 3.3) + 1


def _leaves(v, path=""):
    if isinstance(v, dict):
        if not v:
            yield path, v
        for k, x in v.items():
            yield from _leaves(x, f"{path}.{k}" if path else str(k))
    elif isinstance(v, list):
        if not v:
            yield path, v
        for i, x in enumerate(v):
            yield from _leaves(x, f"{path}[{i}]")
    else:
        yield path, v


def deep_diff(old, new) -> list[dict]:
    """Разница по «листьям»: [{path, kind: changed|added|removed, old?, new?}]; путь вида wardrobe.garments[0].color."""
    a, b = dict(_leaves(old)), dict(_leaves(new))
    out = []
    for p, v in b.items():
        if p not in a:
            out.append({"path": p, "kind": "added", "new": v})
        elif a[p] != v:
            out.append({"path": p, "kind": "changed", "old": a[p], "new": v})
    for p, v in a.items():
        if p not in b:
            out.append({"path": p, "kind": "removed", "old": v})
    order = {p: i for i, p in enumerate(list(b) + [p for p in a if p not in b])}
    out.sort(key=lambda d: order.get(d["path"], 0))
    return out


def diff_summary(old: dict, new: dict) -> dict:
    """{paths, changed_leaves, total_leaves, ratio, added_sections, removed_sections, drastic}.
    drastic — изменено больше половины значений или добавлены/удалены разделы верхнего уровня."""
    d = deep_diff(old, new)
    total = max(1, len(dict(_leaves(old))))
    added = [k for k in new if k not in old]
    removed = [k for k in old if k not in new]
    ratio = len([x for x in d if x["kind"] != "added"]) / total
    return {"paths": [x["path"] for x in d], "changed_leaves": len(d), "total_leaves": total, "ratio": round(ratio, 3),
            "added_sections": added, "removed_sections": removed,
            "drastic": ratio > 0.5 or bool(added) or bool(removed)}


def json_error(text: str) -> str:
    """Понятная ошибка разбора JSON со строкой и столбцом (пустая строка — всё верно)."""
    try:
        v = json.loads(text)
    except json.JSONDecodeError as e:
        return f"строка {e.lineno}, столбец {e.colno}: {e.msg}"
    if not isinstance(v, dict):
        return "нужен JSON-объект {…}"
    return ""


class Describer:
    def __init__(self, cfg, mm, hw_provider):
        self.cfg = cfg
        self.mm = mm
        self.hw_provider = hw_provider
        self.results: dict[str, dict] = {}     # id описания → результат с цепочкой версий (последние 30)
        self.alias: dict[str, str] = {}        # id задачи правки → id описания
        self._load()

    # ---------- хранение (переживает перезапуск: карточку в «Задачах» можно открыть снова)
    def _store(self) -> Path:
        return paths.appdata_dir() / "describe_results.json"

    def _load(self) -> None:
        try:
            d = json.loads(self._store().read_text("utf-8"))
            self.results = {k: v for k, v in (d.get("results") or {}).items() if isinstance(v, dict)}
            self.alias = dict(d.get("alias") or {})
        except (OSError, ValueError):
            pass

    def _persist(self) -> None:
        while len(self.results) > 30:
            self.results.pop(next(iter(self.results)))
        self.alias = {k: v for k, v in self.alias.items() if v in self.results}
        try:
            p = self._store()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"results": self.results, "alias": self.alias}, ensure_ascii=False), "utf-8")
            tmp.replace(p)
        except OSError:
            log.warning("не удалось сохранить описания", exc_info=True)

    def get(self, rid: str) -> dict | None:
        return self.results.get(self.alias.get(rid, rid))

    def variant(self, want: str | None = None) -> str | None:
        if want and self.mm.variant_installed(MODEL_ID, want):
            return want
        return self.mm.installed_variant(MODEL_ID)

    def check_weights(self, variant_id: str) -> str:
        """Пустая строка, если файл весов — Qwen3.5 с визуальной частью в раскладке ComfyUI; иначе понятная ошибка."""
        rec = (self.cfg.get("installed") or {})
        for fid in self.mm.variant_files(MODEL_ID, variant_id):
            path = (rec.get(fid) or {}).get("path") or str(self.mm.target_path(fid) or "")
            try:
                keys = header_keys(path)
            except (OSError, ValueError):
                continue  # не читается — пусть разбирается движок (файл мог быть подключён по другому пути)
            reason = check_keys(keys)
            if reason:
                return f"Файл {Path(path).name} не подходит: {reason}. Удалите его на вкладке «Модели» и скачайте заново."
        return ""

    def _variant_def(self, variant_id: str | None) -> dict | None:
        m = self.mm.model(MODEL_ID) or {}
        v = self.mm.variant(MODEL_ID, variant_id) if variant_id else None
        if v is None and m:
            v = self.mm.variant(MODEL_ID, self.mm.best_variant(m, self.hw_provider()))
        return v

    def estimate(self, variant_id: str | None, keys: list[str], detail: str) -> dict:
        from . import estimator
        from .hardware import summary_for_estimator
        v = self._variant_def(variant_id)
        if not v:
            return {}
        return estimator.describe_estimate(v, summary_for_estimator(self.hw_provider()), max_tokens(keys, detail))

    def edit_estimate(self, current_json: str, variant_id: str | None = None, instruction: str = "") -> dict:
        """Только текст: системный промпт + текущий JSON + инструкция на входе, весь JSON заново на выходе."""
        from . import estimator
        from .hardware import summary_for_estimator
        v = self._variant_def(variant_id or self.variant())
        if not v:
            return {}
        keys = list((json.loads(current_json) or {}).keys()) if current_json else ["subject"]
        ptok = approx_tokens(edit_system_prompt(keys)) + approx_tokens(edit_user_prompt(current_json, instruction))
        out = int(approx_tokens(current_json) * 1.05) + 16
        r = estimator.describe_estimate(v, summary_for_estimator(self.hw_provider()), out, prompt_tokens=ptok,
                                        out_tokens=out, image=False)
        return {**r, "prompt_tokens": ptok, "out_tokens": out}

    def remember(self, rid: str, res: dict) -> None:
        self.results.pop(rid, None)
        self.results[rid] = res
        self._persist()

    def _prepare(self, req: dict) -> str:
        vid = self.variant(req.get("variant"))
        if not vid:
            raise RuntimeError("Модель «Описание референса (Qwen3.5 VL)» не скачана — скачайте её в окне "
                               "«Промпт с референса» или на вкладке «Модели».")
        bad = self.check_weights(vid)
        if bad:
            raise RuntimeError(bad)
        return vid

    async def _generate(self, gen: "Generator", j: "JobState", client, make_params, files: dict, keys: list[str],
                        filter_keys: bool) -> tuple[str, dict | None, str, int]:
        """Запуск TextGenerateV2 (до 2 попыток: вторая — со строгой инструкцией) → (raw, obj | None, how, attempts)."""
        from . import workflows as wf
        installed = self.mm.installed_files_map()
        raw, obj, how, attempts = "", None, "", 0
        for attempt in (0, 1):
            attempts = attempt + 1
            params = make_params(attempt)
            prompt, out_node = wf.build_describe(params, files, installed)
            j.steps = params["max_length"]
            j.step = 0
            j.node_steps = {}
            j.extra["attempt"] = attempts
            j.extra["partial"] = ""
            events: asyncio.Queue = asyncio.Queue()
            ws_task = asyncio.create_task(gen._pump_ws(client, events))
            await asyncio.sleep(0.05)
            try:
                j.prompt_id = await client.queue_prompt(prompt)
                j.status, j.phase = "queued", "В очереди движка…"
                gen.on_change()
                ok = await gen._follow(j, client, events)
            finally:
                ws_task.cancel()
            if not ok:
                return raw, None, "stopped", attempts
            h = await client.history(j.prompt_id) or {}
            raw = text_from_history(h, out_node)
            if raw is None:
                raw = j.extra.get("executed_text") or j.extra.get("partial") or ""
            if not raw.strip():
                raise ComfyError("Модель не вернула текст")
            obj, how = parse_json(raw)
            if obj is not None:
                if filter_keys:
                    obj = filter_sections(obj, keys)
                if obj:
                    break
                obj, how = None, "в ответе нет ни одного выбранного раздела"
            if attempt == 0:
                j.phase = "Ответ не похож на JSON — повторяю со строгой инструкцией…"
                gen.on_change()
        return raw, obj, how, attempts

    def _finish(self, gen, j, phase: str) -> None:
        j.extra["partial"] = ""
        j.t_end = time.time()
        j.eta = 0
        j.status = "done"
        j.phase = phase
        gen.on_change()

    async def run(self, gen: "Generator", j: "JobState") -> None:
        req = j.req
        base = self.get(str(req.get("base_id") or "")) if req.get("base_id") else None
        add = [k for k in (req.get("add_sections") or []) if k in _BY_KEY]
        if req.get("base_id"):
            if not base or not base.get("versions"):
                raise RuntimeError("Описание не найдено — создайте его ещё раз")
            have = json.loads(base["versions"][base["current"]]["json"])
            add = [k for k in add if k not in have]
            if not add:
                raise RuntimeError("Выберите пункты, которых ещё нет в описании")
            req = {**req, "image": base.get("image"), "sections": add, "detail": base.get("detail"),
                   "notes": base.get("notes"), "variant": base.get("variant")}
            self.alias[j.id] = base["id"]
            self._persist()
        keys = normalize_sections(req.get("sections"))
        detail = req.get("detail") if req.get("detail") in DETAILS else "detailed"
        vid = self._prepare(req)
        token = str(req.get("image") or "")
        src = paths.inputs_dir() / Path(token).name
        if not token or not src.exists():
            raise FileNotFoundError("Картинка-референс не найдена — загрузите её ещё раз")
        est = self.estimate(vid, keys, detail)
        j.estimate = est.get("seconds")
        j.eta = j.estimate
        j.extra.update({"image": token, "variant": vid, "sections": keys, "detail": detail, "partial": "",
                        "root": base["id"] if base is not None else j.id})
        j.status, j.phase = "starting_engine", "Запуск движка…"
        gen.on_change()
        client = await gen.ensure_engine()
        j.status, j.phase = "uploading", "Передача картинки…"
        gen.on_change()
        comfy_name = await client.upload(src, name=f"gs_{src.name}")
        seed = int(req.get("seed") if req.get("seed") not in (None, "", -1) else random.randrange(0, 2 ** 31))

        def make_params(attempt):
            return {"variant": vid, "system_prompt": system_prompt(keys, detail, strict=attempt > 0),
                    "prompt": user_prompt(req.get("notes") or "", detail),
                    "max_length": max_tokens(keys, detail), "seed": seed + attempt,
                    "temperature": 0.6 if attempt == 0 else 0.3, "megapixels": est.get("megapixels") or 1.0}
        try:
            raw, obj, how, attempts = await self._generate(gen, j, client, make_params, {"image": comfy_name}, keys, True)
        finally:
            try:
                await client.free()
            except Exception:  # noqa: BLE001
                pass
        if how == "stopped":
            return
        if base is not None:                         # «Добавить пункт»: только новые разделы → новая версия
            base = self.get(base["id"])
            got = {k: v for k, v in (obj or {}).items() if k in add}
            if not got:
                j.extra["edit"] = {"ok": False, "raw": raw, "note": "Модель не описала выбранные пункты — попробуйте ещё раз."}
                j.extra["result"] = base
                self._finish(gen, j, "Пункты не добавлены")
                return
            merged = {**json.loads(base["versions"][base["current"]]["json"]), **got}
            v = self._add_version(base, "", "добавлен пункт: " + ", ".join(title_of(k) for k in got), "add",
                                  obj_new=merged)
            self.remember(base["id"], base)
            j.extra["edit"] = {"ok": True, "version": v["n"], "changed": v["changed"], "added": list(got)}
            j.extra["result"] = base
            self._finish(gen, j, "Пункты добавлены")
            return
        if obj is not None:
            obj = order_sections(obj)
        res = {"id": j.id, "ok": obj is not None, "json": pretty(obj) if obj is not None else None, "raw": raw,
               "how": how, "attempts": attempts, "sections": keys, "detail": detail, "image": token,
               "variant": vid, "notes": req.get("notes") or "", "name": req.get("name") or "", "ts": time.time(),
               "versions": [], "current": -1}
        if obj is None:
            res["note"] = ("Модель дважды ответила не в формате JSON — ниже её текст как есть. "
                           "Попробуйте «Ещё раз» или вариант модели крупнее.")
        else:
            res["versions"] = [{"n": 1, "label": "с фото", "kind": "photo", "json": res["json"], "changed": [],
                                "ts": res["ts"]}]
            res["current"] = 0
            res["edit_estimate"] = self.edit_estimate(res["json"], vid)
        self.remember(j.id, res)
        j.extra["result"] = res
        self._finish(gen, j, "Описание готово" if obj is not None else "Готово, но без JSON")

    # ---------- версии
    def _add_version(self, res: dict, text: str, label: str, kind: str, obj_new: dict | None = None,
                     scope: str | None = None) -> dict:
        cur = res["versions"][res["current"]]
        old = json.loads(cur["json"])
        new = order_sections(obj_new if obj_new is not None else json.loads(text))
        summ = diff_summary(old, new)
        top = []
        for pth in summ["paths"]:
            k = re.split(r"[.\[]", pth, maxsplit=1)[0]
            if k not in top:
                top.append(k)
        top += [k for k in summ["removed_sections"] if k not in top]
        del res["versions"][res["current"] + 1:]          # новая правка после «Отменить» обрезает «Вернуть»
        v = {"n": len(res["versions"]) + 1, "label": label, "kind": kind, "json": pretty(new),
             "changed": summ["paths"], "sections_changed": top, "scope": scope,
             "dependent": [k for k in top if scope and k != scope],
             "diff": {k: summ[k] for k in ("ratio", "added_sections", "removed_sections", "drastic", "changed_leaves",
                                           "total_leaves")},
             "ts": time.time(), "pending": bool(summ["drastic"]) and kind == "edit" and not scope}
        if scope and kind == "edit":   # правка одного пункта: подозрительно, если задеты многие другие пункты
            others = [k for k in v["dependent"] if k not in ("prompt_text", "negative")]
            v["pending"] = len(others) > max(2, len(old) // 3) or bool(summ["added_sections"] or summ["removed_sections"])
        res["versions"].append(v)
        res["current"] = len(res["versions"]) - 1
        res["json"] = v["json"]
        res["edit_estimate"] = self.edit_estimate(v["json"], res.get("variant"))
        return v

    def version_op(self, rid: str, op: str, index: int | None = None, text: str = "", key: str = "") -> dict:
        """op: goto (index) | undo | redo | keep (принять подозрительную правку) | discard (отменить её) |
        manual (text — ручная правка JSON, новая версия «вручную») | check (только проверка) |
        manual_section / check_section (key, text — правка одного пункта `"key": {...}`) | remove (key — убрать пункт).
        Бросает ValueError с понятным текстом."""
        res = self.get(rid)
        if not res or not res.get("versions"):
            raise ValueError("Описание не найдено — создайте его ещё раз")
        vs, cur = res["versions"], res["current"]
        if op == "undo":
            res["current"] = max(0, cur - 1)
        elif op == "redo":
            res["current"] = min(len(vs) - 1, cur + 1)
        elif op == "goto":
            if index is None or not 0 <= int(index) < len(vs):
                raise ValueError("Нет такой версии")
            res["current"] = int(index)
        elif op == "keep":
            vs[cur]["pending"] = False
        elif op == "discard":
            if cur > 0 and vs[cur].get("pending"):
                vs.pop(cur)
                res["current"] = cur - 1
        elif op == "check":                      # только проверить ручную правку (при уходе из поля)
            err = json_error(text)
            if err:
                raise ValueError("JSON с ошибкой — " + err)
            return res
        elif op in ("check_section", "manual_section", "remove"):
            obj = json.loads(vs[cur]["json"])
            if not key or key not in obj:
                raise ValueError("Нет такого пункта")
            if op == "remove":
                if len(obj) <= 1:
                    raise ValueError("Это последний пункт — убирать нечего")
                del obj[key]
                self._add_version(res, "", "убран пункт: " + title_of(key), "remove", obj_new=obj)
            else:
                val, err = parse_fragment(key, text)
                if err:
                    raise ValueError("JSON с ошибкой — " + err)
                if op == "check_section":
                    return res
                if val == obj[key]:
                    return res
                obj[key] = val
                self._add_version(res, "", "вручную: " + title_of(key), "manual", obj_new=obj, scope=key)
        elif op == "manual":
            err = json_error(text)
            if err:
                raise ValueError("JSON с ошибкой — " + err)
            if json.loads(text) == json.loads(vs[cur]["json"]):
                return res
            self._add_version(res, text, "вручную", "manual")
        else:
            raise ValueError("Неизвестное действие")
        res["json"] = res["versions"][res["current"]]["json"]
        self.remember(res["id"], res)
        return res

    async def run_gloss(self, gen: "Generator", j: "JobState") -> None:
        """«По-русски»: короткий русский пересказ каждого пункта текущей версии (только текст), кэш в версии."""
        req = j.req
        res = self.get(str(req.get("base_id") or ""))
        if not res or not res.get("versions"):
            raise RuntimeError("Описание не найдено — создайте его ещё раз")
        vid = self._prepare({"variant": res.get("variant")})
        idx = res["current"]
        cur_json = res["versions"][idx]["json"]
        keys = list(json.loads(cur_json).keys())
        from . import estimator
        from .hardware import summary_for_estimator
        v = self._variant_def(vid)
        out_tok = 60 * len(keys) + 40
        ptok = approx_tokens(gloss_system_prompt()) + approx_tokens(cur_json)
        est = estimator.describe_estimate(v, summary_for_estimator(self.hw_provider()), out_tok, prompt_tokens=ptok,
                                          out_tokens=out_tok, image=False) if v else {}
        j.estimate = est.get("seconds")
        j.eta = j.estimate
        j.extra.update({"root": res["id"], "image": res.get("image"), "variant": vid, "partial": "",
                        "expect_tokens": out_tok, "version": res["versions"][idx]["n"]})
        self.alias[j.id] = res["id"]
        self._persist()
        j.status, j.phase = "starting_engine", "Запуск движка…"
        gen.on_change()
        client = await gen.ensure_engine()
        seed = random.randrange(0, 2 ** 31)

        def make_params(attempt):
            return {"variant": vid, "text_only": True, "system_prompt": gloss_system_prompt(),
                    "prompt": gloss_user_prompt(cur_json), "max_length": int(min(4096, out_tok * 2 + 200)),
                    "seed": seed + attempt, "temperature": 0.3}
        try:
            raw, obj, how, attempts = await self._generate(gen, j, client, make_params, {}, keys, False)
        finally:
            try:
                await client.free()
            except Exception:  # noqa: BLE001
                pass
        if how == "stopped":
            return
        res = self.get(res["id"])
        target = next((x for x in res["versions"] if x["json"] == cur_json), None)
        gloss = {k: str(v) for k, v in (obj or {}).items() if k in keys and isinstance(v, (str, int, float))}
        if target is not None and gloss:
            target["gloss"] = gloss
            self.remember(res["id"], res)
        j.extra["gloss"] = {"ok": bool(gloss), "version": res["versions"][idx]["n"] if idx < len(res["versions"]) else None}
        j.extra["result"] = res
        self._finish(gen, j, "Перевод готов" if gloss else "Перевод не получился")

    async def run_edit(self, gen: "Generator", j: "JobState") -> None:
        req = j.req
        res = self.get(str(req.get("base_id") or ""))
        if not res or not res.get("versions"):
            raise RuntimeError("Описание не найдено — создайте его ещё раз")
        instruction = str(req.get("instruction") or "").strip()
        if not instruction:
            raise RuntimeError("Напишите, что изменить")
        section = str(req.get("section") or "") or None
        vid = self._prepare({"variant": res.get("variant")})
        base_index = res["current"]
        cur_json = res["versions"][base_index]["json"]
        keys = list(json.loads(cur_json).keys())
        est = self.edit_estimate(cur_json, vid, instruction)
        j.estimate = est.get("seconds")
        j.eta = j.estimate
        if section and section not in keys:
            raise RuntimeError("Этого пункта уже нет в описании")
        j.extra.update({"root": res["id"], "image": res.get("image"), "variant": vid, "instruction": instruction,
                        "partial": "", "expect_tokens": est.get("out_tokens"), "section": section})
        self.alias[j.id] = res["id"]
        self._persist()
        j.status, j.phase = "starting_engine", "Запуск движка…"
        gen.on_change()
        client = await gen.ensure_engine()
        seed = random.randrange(0, 2 ** 31)
        max_len = int(min(4096, (est.get("out_tokens") or 1500) * 1.4 + 200))

        def make_params(attempt):
            return {"variant": vid, "text_only": True,
                    "system_prompt": edit_system_prompt(keys, strict=attempt > 0, section=section),
                    "prompt": edit_user_prompt(cur_json, instruction, section), "max_length": max_len, "seed": seed + attempt,
                    "temperature": 0.3 if attempt == 0 else 0.15}
        try:
            raw, obj, how, attempts = await self._generate(gen, j, client, make_params, {}, keys, False)
        finally:
            try:
                await client.free()
            except Exception:  # noqa: BLE001
                pass
        if how == "stopped":
            return
        if obj is None:
            j.extra["edit"] = {"ok": False, "raw": raw, "note": "Модель дважды ответила не в формате JSON — правка не "
                                                                "применена. Попробуйте сформулировать иначе."}
            j.extra["result"] = res
            self._finish(gen, j, "Правка не применена: ответ не JSON")
            return
        res = self.get(res["id"])                     # пока шла правка, могли переключить версию — правим ту, с которой начали
        res["current"] = min(base_index, len(res["versions"]) - 1)
        label = instruction if len(instruction) <= 80 else instruction[:77] + "…"
        if section:
            label = title_of(section) + ": " + label
        v = self._add_version(res, "", label, "edit", obj_new=obj, scope=section)
        self.remember(res["id"], res)
        j.extra["edit"] = {"ok": True, "attempts": attempts, "how": how, "version": v["n"], "changed": v["changed"],
                           "pending": v["pending"], "section": section, "dependent": v["dependent"]}
        j.extra["result"] = res
        self._finish(gen, j, "Правка применена" + (" — проверьте: изменено много" if v["pending"] else ""))

    def save(self, text: str, name: str = "") -> Path:
        out = Path(self.cfg.output_dir) / OUT_SUBDIR
        out.mkdir(parents=True, exist_ok=True)
        base = re.sub(r"[^\w.-]+", "_", Path(name or "").stem)[:60] or "reference"
        p = out / f"{base}_{time.strftime('%Y%m%d_%H%M%S')}.json"
        i = 1
        while p.exists():
            p = out / f"{base}_{time.strftime('%Y%m%d_%H%M%S')}_{i}.json"
            i += 1
        p.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        return p
