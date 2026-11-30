"""«Камера»: числа 3D-камеры → короткая английская формулировка для промпта (единственный источник правды).

Состояние камеры (то, что хранит панель и отправляет UI в params.camera):
    enabled, subject: person|two|group|object|vehicle,
    az — азимут, град: 0 — камера спереди объекта (лицом к нему), +90 — камера слева от объекта (с его левой стороны),
         -90 — справа, ±180 — со спины;
    el — угол подъёма камеры над точкой наводки, град (−89…89; + сверху, − снизу);
    dist — расстояние от камеры до точки наводки, м;
    focal — фокусное расстояние, мм (полный кадр 36×24, длинная сторона кадра = 36 мм);
    roll — голландский угол, град; target — точка наводки: eyes|chest|waist|feet|center;
    aperture — диафрагма (необязательно, f-число); ots — «через плечо» (для «Двое»);
    move — {type, amount} движение для видео; start/end — позы {az, el, dist, focal, roll, target} для «своего» движения.
Шаг кадра по высоте видимой области на дистанции наводки: H = 2·dist·tan(vfov/2), доля объекта r = H / высота объекта.
"""
from __future__ import annotations

import math
from typing import Any

SUBJECTS: dict[str, dict[str, Any]] = {
    "person": {"title": "Человек", "height": 1.75, "noun": "the subject",
               "targets": {"eyes": 1.62, "chest": 1.35, "waist": 1.05, "feet": 0.12, "center": 0.9}},
    "two": {"title": "Двое", "height": 1.75, "noun": "the two people",
            "targets": {"eyes": 1.62, "chest": 1.35, "waist": 1.05, "feet": 0.12, "center": 0.9}},
    "group": {"title": "Группа (3–5)", "height": 1.75, "noun": "the group",
              "targets": {"eyes": 1.62, "chest": 1.35, "waist": 1.05, "feet": 0.12, "center": 0.9}},
    "object": {"title": "Предмет", "height": 0.3, "noun": "the object",
               "targets": {"center": 0.9, "feet": 0.76, "eyes": 1.0, "chest": 0.95, "waist": 0.85}},
    "vehicle": {"title": "Крупный объект / машина", "height": 1.5, "noun": "the vehicle",
                "targets": {"center": 0.75, "feet": 0.1, "eyes": 1.3, "chest": 1.0, "waist": 0.6}},
}
TARGET_TITLES = {"eyes": "глаза", "chest": "грудь", "waist": "пояс", "feet": "ноги", "center": "центр"}

# крупность: (id, русское, english, danbooru-тег, верхняя граница доли r = видимая высота / высота человека)
SHOTS = [
    ("ecu", "сверхкрупный план", "extreme close-up", "extreme close-up", 0.16, "Сверхкрупный (ECU)"),
    ("cu", "крупный план", "close-up", "portrait, close-up", 0.30, "Крупный (CU)"),
    ("mcu", "средне-крупный план", "medium close-up", "upper body", 0.46, "Средне-крупный (MCU)"),
    ("ms", "средний план", "medium shot", "upper body, waist up", 0.70, "Средний (MS)"),
    ("cowboy", "план по колено", "cowboy shot", "cowboy shot", 0.98, "По колено"),
    ("fs", "общий план", "full shot", "full body", 1.6, "Общий (FS)"),
    ("ws", "дальний план", "wide shot", "wide shot", 4.0, "Дальний (WS)"),
    ("ews", "очень дальний план", "extreme wide shot", "very wide shot", 1e9, "Очень дальний (EWS)"),
]
# для предметов и машин доли относительно размера объекта
OBJECT_SHOTS = [("ecu", 0.7), ("cu", 1.6), ("mcu", 2.4), ("ms", 3.5), ("cowboy", 5.0), ("fs", 7.0), ("ws", 18.0),
                ("ews", 1e9)]
_SHOT = {s[0]: s for s in SHOTS}
# куда смотреть для пресета крупности (человек)
SHOT_TARGET = {"ecu": "eyes", "cu": "eyes", "mcu": "chest", "ms": "chest", "cowboy": "waist", "fs": "center",
               "ws": "center", "ews": "center"}

ANGLES = [  # id, русское, el (град), extra
    ("eye", "на уровне глаз", 0.0), ("high", "сверху", 30.0), ("low", "снизу", -25.0),
    ("bird", "птичий полёт", 65.0), ("worm", "из-под ног", -65.0), ("top", "строго сверху", 88.0),
    ("dutch", "голландский угол", None),
]
SIDES = [("front", "анфас", 0.0), ("tq_left", "3/4 слева", 40.0), ("tq_right", "3/4 справа", -40.0),
         ("profile_left", "профиль слева", 90.0), ("profile_right", "профиль справа", -90.0),
         ("back", "со спины", 180.0), ("ots", "через плечо", 155.0)]
LENSES = [14, 24, 35, 50, 85, 135]
MOVES = [("static", "статика"), ("dolly_in", "наезд"), ("dolly_out", "отъезд"), ("truck_left", "трек влево"),
         ("truck_right", "трек вправо"), ("pan_left", "панорама влево"), ("pan_right", "панорама вправо"),
         ("tilt_up", "наклон вверх"), ("tilt_down", "наклон вниз"), ("orbit_left", "облёт влево"),
         ("orbit_right", "облёт вправо"), ("crane_up", "кран вверх"), ("crane_down", "кран вниз"),
         ("handheld", "ручная камера"), ("custom", "своё: начало → конец")]
_MOVE_IDS = {m[0] for m in MOVES}

DEFAULT = {"enabled": False, "subject": "person", "az": 0.0, "el": 0.0, "dist": 2.1, "focal": 50.0, "roll": 0.0,
           "target": "chest", "aperture": None, "ots": False, "move": {"type": "static", "amount": 0.5},
           "start": None, "end": None}


def _num(v, default, lo, hi):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    if math.isnan(x):
        return default
    return max(lo, min(hi, x))


def normalize(state: dict | None) -> dict:
    """Проверенное и ограниченное состояние (лишние поля отброшены) — так же хранится в params/истории."""
    s = dict(state or {})
    subj = s.get("subject") if s.get("subject") in SUBJECTS else DEFAULT["subject"]
    az = _num(s.get("az"), 0.0, -1e6, 1e6)
    az = ((az + 180) % 360) - 180
    out = {"enabled": bool(s.get("enabled")), "subject": subj, "az": round(az, 2),
           "el": round(_num(s.get("el"), 0.0, -89, 89), 2), "dist": round(_num(s.get("dist"), DEFAULT["dist"], 0.15, 200), 3),
           "focal": round(_num(s.get("focal"), 50.0, 14, 200), 1), "roll": round(_num(s.get("roll"), 0.0, -45, 45), 1),
           "target": s.get("target") if s.get("target") in SUBJECTS[subj]["targets"] else
           (DEFAULT["target"] if s.get("target") is None and subj in ("person", "two", "group") else "center"),
           "aperture": (round(_num(s.get("aperture"), 2.8, 0.95, 22), 1) if s.get("aperture") not in (None, "", 0)
                        else None),
           "ots": bool(s.get("ots")) and subj == "two"}
    mv = s.get("move") or {}
    out["move"] = {"type": mv.get("type") if mv.get("type") in _MOVE_IDS else "static",
                   "amount": round(_num(mv.get("amount"), 0.5, 0.05, 1.0), 2)}
    for k in ("start", "end"):
        p = s.get(k)
        out[k] = pose(p, subj) if isinstance(p, dict) else None
    if isinstance(mv.get("text"), str) and mv["text"].strip():   # движение «Сцены», которого нет в списке (зум, вертиго…)
        out["move"]["text"] = mv["text"].strip()[:400]
    return out


def pose(p: dict, subject: str = "person") -> dict:
    p = p or {}
    return {"az": round(((_num(p.get("az"), 0, -360, 360) + 180) % 360) - 180, 2),
            "el": round(_num(p.get("el"), 0, -89, 89), 2), "dist": round(_num(p.get("dist"), 3.2, 0.15, 200), 3),
            "focal": round(_num(p.get("focal"), 50, 14, 200), 1), "roll": round(_num(p.get("roll"), 0, -45, 45), 1),
            "target": p.get("target") if p.get("target") in SUBJECTS[subject]["targets"] else "center"}


# ------------------------------------------------------------------ геометрия
def vfov(focal: float, aspect: float = 1.5) -> float:
    """Вертикальный угол обзора (рад): длинная сторона кадра = 36 мм полного кадра."""
    if aspect >= 1:
        hf = 2 * math.atan(18.0 / focal)
        return 2 * math.atan(math.tan(hf / 2) / aspect)
    return 2 * math.atan(18.0 / focal)


def coverage(s: dict, aspect: float = 1.5) -> float:
    """Видимая высота кадра на дистанции наводки / высота объекта."""
    sub = SUBJECTS[s["subject"]]
    h = 2 * s["dist"] * math.tan(vfov(s["focal"], aspect) / 2)
    return h / sub["height"]


def shot_id(s: dict, aspect: float = 1.5) -> str:
    r = coverage(s, aspect)
    table = OBJECT_SHOTS if s["subject"] in ("object", "vehicle") else [(x[0], x[4]) for x in SHOTS]
    for sid, lim in table:
        if r < lim:
            return sid
    return "ews"


def dist_for_shot(sid: str, s: dict, aspect: float = 1.5) -> float:
    """Расстояние, при котором объект займёт кадр как нужно (середина диапазона крупности)."""
    table = OBJECT_SHOTS if s["subject"] in ("object", "vehicle") else [(x[0], x[4]) for x in SHOTS]
    ids = [t[0] for t in table]
    i = ids.index(sid)
    lo = table[i - 1][1] if i > 0 else table[0][1] * 0.6
    hi = table[i][1] if table[i][1] < 1e8 else lo * 2.5
    r = math.sqrt(lo * hi)
    h = r * SUBJECTS[s["subject"]]["height"]
    return h / (2 * math.tan(vfov(s["focal"], aspect) / 2))


def angle_parts(s: dict) -> tuple[str, str, str]:
    """(id, русское, english) ракурса по подъёму камеры и её высоте."""
    el = s["el"]
    sub = SUBJECTS[s["subject"]]
    cam_h = sub["targets"][s["target"]] + s["dist"] * math.sin(math.radians(el))
    if el >= 80:
        return "top", "строго сверху", "top-down overhead shot (flat lay)" if s["subject"] == "object" else \
            "straight top-down overhead shot"
    if el >= 50:
        return "bird", "птичий полёт", "bird's-eye view"
    if el >= 22:
        return "high", "сверху", "high angle"
    if el >= 8:
        return "high_s", "чуть сверху", "slightly high angle"
    if el > -8:
        return "eye", "на уровне глаз", "eye-level"
    if el > -22 and cam_h > 0.2:
        return "low_s", "чуть снизу", "slightly low angle"
    if el > -50 and cam_h > 0.2:
        return "low", "снизу", "low angle"
    return "worm", "из-под ног", "worm's-eye view from ground level"


def side_parts(s: dict) -> tuple[str, str, str]:
    a = s["az"]
    left = a > 0
    aa = abs(a)
    lr = "left" if left else "right"
    lr_ru = "слева" if left else "справа"
    if s.get("ots") and aa >= 120:
        return "ots", "через плечо", "over-the-shoulder shot"
    if aa <= 20:
        return "front", "анфас", "front view"
    if aa <= 65:
        return "tq", f"3/4 {lr_ru}", f"three-quarter view from the subject's {lr}"
    if aa <= 115:
        return "profile", f"профиль {lr_ru}", f"{lr} side profile view"
    if aa <= 160:
        return "tq_back", f"3/4 со спины {lr_ru}", f"three-quarter rear view from the {lr}"
    return "back", "со спины", "view from behind"


def lens_phrase(f: float) -> str:
    mm = int(round(f))
    if f <= 18:
        return f"{mm}mm ultra-wide lens with strong perspective distortion"
    if f <= 28:
        return f"{mm}mm wide-angle lens with exaggerated perspective"
    if f <= 42:
        return f"{mm}mm lens with a natural wide perspective"
    if f <= 65:
        return f"{mm}mm lens with natural perspective"
    if f <= 110:
        return f"{mm}mm portrait lens with flattering compression"
    return f"{mm}mm telephoto lens with strong background compression"


def lens_tag(f: float) -> str:
    if f <= 18:
        return "fisheye, ultra-wide angle"
    if f <= 28:
        return "wide angle"
    if f >= 110:
        return "telephoto, background compression"
    return ""


# ------------------------------------------------------------------ движение (видео)
def end_pose(s: dict, aspect: float = 1.5) -> dict:
    """Конечная поза для типа движения (или заданная «Конец»)."""
    st = pose(s, s["subject"])
    mv = s["move"]
    k = mv["amount"]
    t = mv["type"]
    e = dict(st)
    if t == "custom" and s.get("end"):
        return dict(s["end"])
    if t == "dolly_in":
        e["dist"] = max(0.3, st["dist"] * (1 - 0.65 * k))
    elif t == "dolly_out":
        e["dist"] = st["dist"] * (1 + 1.6 * k)
    elif t in ("orbit_left", "orbit_right"):
        e["az"] = ((st["az"] + (1 if t == "orbit_left" else -1) * 120 * k + 180) % 360) - 180
    elif t in ("crane_up", "crane_down"):
        e["el"] = max(-80, min(80, st["el"] + (1 if t == "crane_up" else -1) * 50 * k))
    return e


def _shot_en(p: dict, s: dict, aspect: float) -> str:
    return _SHOT[shot_id({**s, **p}, aspect)][2]


def movement_phrase(s: dict, aspect: float = 1.5) -> str:
    mv = s["move"]
    if mv.get("text"):
        return mv["text"]
    t, k = mv["type"], mv["amount"]
    pace = "slow" if k < 0.4 else ("steady" if k < 0.75 else "fast")
    if t == "static":
        return "Static locked-off camera on a tripod, no camera movement."
    if t == "handheld":
        return "Handheld camera with subtle natural shake, following the action."
    if t in ("dolly_in", "dolly_out"):
        st = pose(s, s["subject"])
        e = end_pose(s, aspect)
        a, b = _shot_en(st, s, aspect), _shot_en(e, s, aspect)
        verb = "dolly-in" if t == "dolly_in" else "dolly-out"
        return (f"The camera performs a {pace} {verb} from a {a} to a {b} over the shot." if a != b else
                f"The camera performs a {pace} {verb} toward the subject over the shot." if t == "dolly_in" else
                f"The camera performs a {pace} {verb} away from the subject over the shot.")
    if t in ("truck_left", "truck_right"):
        return f"The camera trucks {t.split('_')[1]} alongside {SUBJECTS[s['subject']]['noun']} at a {pace} pace."
    if t in ("pan_left", "pan_right"):
        return f"A {pace} pan to the {t.split('_')[1]}."
    if t in ("tilt_up", "tilt_down"):
        return f"A {pace} tilt {t.split('_')[1]}."
    if t in ("orbit_left", "orbit_right"):
        deg = int(round(120 * k / 15) * 15) or 15
        return (f"The camera orbits {deg} degrees around {SUBJECTS[s['subject']]['noun']} to the "
                f"{t.split('_')[1]} at a {pace} pace.")
    if t in ("crane_up", "crane_down"):
        st = pose(s, s["subject"])
        e = end_pose(s, aspect)
        a = angle_parts({**s, **st})[2]
        b = angle_parts({**s, **e})[2]
        return f"A {pace} crane {t.split('_')[1]}, the view moving from {a} to {b}."
    if t == "custom":
        st = pose(s, s["subject"])
        e = end_pose(s, aspect)
        bits = []
        if e["dist"] < st["dist"] * 0.85:
            bits.append(f"pushes in from a {_shot_en(st, s, aspect)} to a {_shot_en(e, s, aspect)}")
        elif e["dist"] > st["dist"] * 1.15:
            bits.append(f"pulls back from a {_shot_en(st, s, aspect)} to a {_shot_en(e, s, aspect)}")
        daz = ((e["az"] - st["az"] + 180) % 360) - 180
        if abs(daz) >= 15:
            bits.append(f"orbits {int(abs(daz))} degrees to the {'left' if daz > 0 else 'right'}")
        if abs(e["el"] - st["el"]) >= 10:
            bits.append("rises" if e["el"] > st["el"] else "lowers")
        if abs(e["focal"] - st["focal"]) >= 10:
            bits.append(f"zooms {'in' if e['focal'] > st['focal'] else 'out'} to {int(e['focal'])}mm")
        return ("The camera " + ", then ".join(bits) + " over the shot.") if bits else \
            "Static locked-off camera on a tripod, no camera movement."
    return ""


# ------------------------------------------------------------------ формулировки
def parts(state: dict, aspect: float = 1.5) -> dict:
    s = normalize(state)
    sid = shot_id(s, aspect)
    a = angle_parts(s)
    sd = side_parts(s)
    return {"shot": sid, "shot_ru": _SHOT[sid][1], "shot_en": _SHOT[sid][2], "shot_tag": _SHOT[sid][3],
            "angle": a[0], "angle_ru": a[1], "angle_en": a[2], "side": sd[0], "side_ru": sd[1], "side_en": sd[2],
            "lens_en": lens_phrase(s["focal"]), "focal": int(round(s["focal"])),
            "dutch": abs(s["roll"]) >= 5, "roll": s["roll"], "coverage": round(coverage(s, aspect), 3)}


def caption_ru(state: dict, aspect: float = 1.5, image_conditioned: bool = False, video: bool = False) -> str:
    s = normalize(state)
    p = parts(s, aspect)
    bits = [] if image_conditioned else [p["shot_ru"], p["angle_ru"], p["side_ru"], f"{p['focal']} мм"]
    if p["dutch"] and not image_conditioned:
        bits.append(f"голландский угол {int(abs(s['roll']))}°")
    if video:
        bits.insert(0, dict(MOVES)[s["move"]["type"]])
    return " · ".join(bits)


def _framing_sentence(s: dict, p: dict) -> str:
    bits = [f"{p['shot_en']}, {p['angle_en']}, {p['side_en']}", f"shot on a {p['lens_en']}"]
    if p["dutch"]:
        bits.append(f"dutch angle tilted {int(abs(s['roll']))} degrees")
    if s.get("aperture"):
        bits.append(f"f/{s['aperture']:g}, " + ("shallow depth of field" if s["aperture"] <= 4 else
                                                "deep depth of field"))
    t = ", ".join(bits)
    return t[0].upper() + t[1:] + "."


def _tags(s: dict, p: dict, family: str) -> str:
    angle_tag = {"top": "from above, overhead", "bird": "from above", "high": "from above", "high_s": "from above",
                 "eye": "straight-on", "low_s": "from below", "low": "from below", "worm": "from below, ground level"}
    side_tag = {"front": "facing viewer", "tq": "three-quarter view", "profile": "from side, profile",
                "tq_back": "from behind, looking back", "back": "from behind", "ots": "over shoulder"}
    if family == "anima_tags":
        tags = [p["shot_tag"], angle_tag[p["angle"]], side_tag[p["side"]]]
    else:
        tags = [p["shot_en"], p["angle_en"], p["side_en"], f"{p['focal']}mm lens"]
    lt = lens_tag(s["focal"])
    if lt:
        tags.append(lt)
    if p["dutch"]:
        tags.append("dutch angle")
    if s.get("aperture") and s["aperture"] <= 4:
        tags.append("depth of field" if family == "anima_tags" else "shallow depth of field")
    return ", ".join(t for t in tags if t)


def clause(state: dict, family: str = "photo_nl", aspect: float = 1.5, is_video: bool = False,
           image_conditioned: bool = False) -> dict:
    """{"before": текст перед промптом, "after": после, "text": всё вместе} под стиль модели."""
    s = normalize(state)
    p = parts(s, aspect)
    if family in ("anima_tags", "sdxl_tags"):
        t = _tags(s, p, family) if not image_conditioned else ""
        return {"before": "", "after": t, "text": t}
    mv = movement_phrase(s, aspect) if is_video else ""
    fr = "" if image_conditioned else _framing_sentence(s, p)
    return {"before": mv, "after": fr, "text": " ".join(x for x in (mv, fr) if x)}


def assemble(prompt: str, state: dict, family: str = "photo_nl", aspect: float = 1.5, is_video: bool = False,
             image_conditioned: bool = False) -> tuple[str, str]:
    """(итоговый промпт, добавленный текст камеры). Видео: движение — перед описанием, кадр — после;
    теги — через запятую в конце; фото — предложение в конце."""
    c = clause(state, family, aspect, is_video, image_conditioned)
    base = (prompt or "").strip()
    if not c["text"]:
        return base, ""
    if family in ("anima_tags", "sdxl_tags"):
        return (base.rstrip(" ,.") + ", " + c["after"]) if base else c["after"], c["text"]
    out = base
    if c["after"]:
        out = (out.rstrip() + ("" if out.rstrip().endswith((".", "!", "?")) or not out else ".") + " " + c["after"]).strip()
    if c["before"]:
        out = (c["before"] + " " + out).strip()
    return out, c["text"]


def apply_preset(state: dict, kind: str, value: str, aspect: float = 1.5) -> dict:
    """Пресеты кнопок: shot | angle | side | lens. Возвращает новое состояние (камера анимируется в UI)."""
    s = normalize(state)
    if kind == "shot" and value in _SHOT:
        if s["subject"] in ("person", "two", "group"):
            s["target"] = SHOT_TARGET[value]
        else:
            s["target"] = "center"
        s["dist"] = round(dist_for_shot(value, s, aspect), 3)
    elif kind == "angle":
        a = next((x for x in ANGLES if x[0] == value), None)
        if a and a[0] == "dutch":
            s["roll"] = 0.0 if abs(s["roll"]) >= 5 else 15.0
        elif a:
            s["el"] = a[2]
            if value == "worm" and s["subject"] in ("person", "two", "group"):
                s["target"] = "chest"
    elif kind == "side":
        sd = next((x for x in SIDES if x[0] == value), None)
        if sd:
            s["az"] = sd[2]
            s["ots"] = value == "ots" and s["subject"] == "two"
    elif kind == "lens":
        try:
            f = float(value)
        except ValueError:
            return s
        sid = shot_id(s, aspect)   # сохраняем крупность — меняется только перспектива
        s["focal"] = max(14.0, min(200.0, f))
        s["dist"] = round(dist_for_shot(sid, s, aspect), 3) if s["subject"] else s["dist"]
    return normalize(above_ground(s))


def above_ground(s: dict, min_h: float = 0.05) -> dict:
    """Камера не уходит под землю: при необходимости уменьшаем угол «снизу»."""
    ty = SUBJECTS[s["subject"]]["targets"].get(s["target"], 0.9)
    if ty + s["dist"] * math.sin(math.radians(s["el"])) < min_h:
        s["el"] = round(math.degrees(math.asin(max(-1.0, (min_h - ty) / s["dist"]))), 2)
    return s


def image_conditioned_mode(mode: dict | None) -> bool:
    ins = " ".join((mode or {}).get("inputs") or [])
    return any(k in ins for k in ("start_image", "end_image", "control_video", "control_image"))


def info() -> dict:
    return {"subjects": {k: {"title": v["title"], "height": v["height"], "targets": v["targets"]}
                         for k, v in SUBJECTS.items()},
            "target_titles": TARGET_TITLES, "shots": [[s[0], s[5]] for s in SHOTS],
            "angles": [[a[0], a[1]] for a in ANGLES], "sides": [[x[0], x[1]] for x in SIDES], "lenses": LENSES,
            "moves": [list(m) for m in MOVES], "default": dict(DEFAULT)}


def for_target(model: dict | None, mode: dict | None, width=None, height=None) -> dict:
    """Параметры формулировки для модели/режима: семейство стиля, видео ли, задан ли кадр картинкой, соотношение сторон."""
    ps = (model or {}).get("prompt_style") or {}
    is_video = (model or {}).get("kind") == "video" and bool((mode or {}).get("is_video", True))
    try:
        aspect = float(width) / float(height) if width and height else 1.5
    except (TypeError, ValueError, ZeroDivisionError):
        aspect = 1.5
    return {"family": ps.get("family") or ("video" if is_video else "photo_nl"), "is_video": is_video,
            "image_conditioned": is_video and image_conditioned_mode(mode), "aspect": max(0.2, min(5.0, aspect))}
