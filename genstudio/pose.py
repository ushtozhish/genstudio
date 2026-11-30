"""Поза → слова: скелет персонажа из 3D «Сцены» → короткий английский текст для промпта.

Вход — суставы в мировых координатах сцены (метры; x — восток, y — север, z — вверх, как в превизе):
    joints: pelvis, chest, neck, head, face (точка перед лицом — куда смотрит),
            shoulderL/R, elbowL/R, wristL/R, hipL/R, kneeL/R, ankleL/R, footL/R
    (L/R — левая/правая сторона САМОГО персонажа); forward — горизонтальное направление «вперёд» тела (x, y);
    height — рост, м. Предметы (props): {tag, x, y, z(низ), w, d, h, az} — коробки/цилиндры сцены.
    Камера: {x, y, z, yaw, pitch, hfov, aspect} — yaw 0 = север, 90 = восток (как в превизе).
Выход — описание позы, контактов с предметами, места в кадре и направления относительно камеры.
Одни правила для скелета превиза и будущих ригов с поворотами суставов (фаза 2) — нужен только этот формат.
"""
from __future__ import annotations

import math
from typing import Any

V = tuple[float, float, float]


def _v(p) -> V:
    if isinstance(p, dict):
        return (float(p.get("x", 0)), float(p.get("y", 0)), float(p.get("z", 0)))
    return (float(p[0]), float(p[1]), float(p[2]))


def sub(a: V, b: V) -> V:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a: V, b: V) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def length(a: V) -> float:
    return math.sqrt(dot(a, a))


def unit(a: V) -> V:
    n = length(a) or 1e-9
    return (a[0] / n, a[1] / n, a[2] / n)


def angle(a: V, b: V) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, dot(unit(a), unit(b))))))


def joint_angle(a: V, b: V, c: V) -> float:
    """Угол в суставе b (180 — прямая конечность)."""
    return angle(sub(a, b), sub(c, b))


# ---------------------------------------------------------------- предметы: касание кистью/стопой/тазом
def prop_contact(p: V, props: list[dict], tol: float = 0.07) -> tuple[dict, str] | None:
    """Точка у поверхности предмета → (предмет, 'top'|'side'). Коробка с поворотом az; цилиндр — как коробка."""
    best = None
    for pr in props or []:
        cx, cy = float(pr.get("x", 0)), float(pr.get("y", 0))
        z0 = float(pr.get("z", pr.get("dz", 0)) or 0)
        w, d, h = float(pr.get("w", 0.5)), float(pr.get("d", 0.5)), float(pr.get("h", 0.5))
        az = math.radians(float(pr.get("az", 0)))
        dx, dy = p[0] - cx, p[1] - cy
        # локальные оси предмета: «вперёд» = (sin az, cos az), «вправо» = (cos az, -sin az)
        lx = dx * math.cos(az) - dy * math.sin(az)
        ly = dx * math.sin(az) + dy * math.cos(az)
        ex, ey = max(0.0, abs(lx) - w / 2), max(0.0, abs(ly) - d / 2)
        top = z0 + h
        if ex <= tol and ey <= tol and abs(p[2] - top) <= tol + 0.03:
            dist, kind = abs(p[2] - top), "top"
        elif math.hypot(ex, ey) <= tol and z0 - 0.02 <= p[2] <= top + 0.02 and (ex > 0 or ey > 0):
            dist, kind = math.hypot(ex, ey), "side"
        else:
            continue
        if best is None or dist < best[0]:
            best = (dist, pr, kind)
    return (best[1], best[2]) if best else None


def _name(pr: dict) -> str:
    t = str(pr.get("tag") or pr.get("label") or "object").lstrip("@")
    return t if t.lower().startswith(("the ", "a ", "an ")) else "the " + t


# ---------------------------------------------------------------- поза тела
def classify(sk: dict, props: list[dict] | None = None) -> dict:
    """→ {posture, lean, head, arms{L,R}, legs, contacts[], words} — words: английская фраза позы."""
    J = {k: _v(v) for k, v in (sk.get("joints") or {}).items()}
    h = float(sk.get("height") or 1.75)
    fw = sk.get("forward") or (0, 1)
    fwd = unit((float(fw[0]), float(fw[1]), 0.0))
    up = (0.0, 0.0, 1.0)
    pelvis, neck = J["pelvis"], J.get("neck") or J["chest"]
    torso = sub(neck, pelvis)
    tilt = angle(torso, up)                                       # 0 — вертикально
    ground = float(sk.get("ground", 0.0))
    pz = pelvis[2] - ground
    knees = [J[k][2] - ground for k in ("kneeL", "kneeR") if k in J]
    wrists = [J[k][2] - ground for k in ("wristL", "wristR") if k in J]
    face = unit(sub(J["face"], J["head"])) if "face" in J and "head" in J else fwd
    seat = prop_contact((pelvis[0], pelvis[1], pelvis[2] - 0.12 * h), props or [], tol=0.12)
    knee_ang = [joint_angle(J["hip" + s], J["knee" + s], J["ankle" + s]) for s in "LR" if "knee" + s in J]
    contacts = []

    if tilt > 55 and pz >= 0.25 * h and wrists and min(wrists) < 0.12 * h and knees and min(knees) < 0.1 * h:
        posture = "on all fours"
    elif tilt > 60 and pz < 0.45 * h:
        posture = "lying on the back" if face[2] > 0.3 else "lying face down" if face[2] < -0.3 else "lying on the side"
    elif knees and min(knees) < 0.07 * h and pz > 0.25 * h:
        posture = "kneeling on both knees" if max(knees) < 0.07 * h else "kneeling on one knee"
    elif seat and seat[1] == "top" and pz < 0.75 * h:
        posture = f"sitting on {_name(seat[0])}"
        contacts.append({"part": "pelvis", "prop": seat[0].get("tag"), "where": "top"})
    elif pz < 0.18 * h:
        posture = "sitting cross-legged on the ground" if _crossed(J) or (knee_ang and min(knee_ang) < 70) else "sitting on the ground"
    elif pz < 0.45 * h:
        posture = "crouching"
    else:
        posture = "standing"

    # наклон корпуса — только у стоящих/сидящих/на коленях
    lean = ""
    if not posture.startswith(("lying", "on all fours")):
        hor = (torso[0], torso[1], 0.0)
        if tilt > 12:
            lean = "leaning forward" if dot(unit(hor), fwd) > 0.3 else "leaning back" if dot(unit(hor), fwd) < -0.3 else "leaning to the side"

    # оси тела: вверх — таз→шея, вперёд — поперёк линии бёдер (у лежащих и на четвереньках тоже верно)
    bup = unit(torso)
    if "hipL" in J and "hipR" in J:
        hx = sub(J["hipL"], J["hipR"])
        cr = (hx[1] * bup[2] - hx[2] * bup[1], hx[2] * bup[0] - hx[0] * bup[2], hx[0] * bup[1] - hx[1] * bup[0])
        bfw = unit(cr) if length(cr) > 1e-6 else fwd
    else:
        bfw = fwd
    bleft = (bup[1] * bfw[2] - bup[2] * bfw[1], bup[2] * bfw[0] - bup[0] * bfw[2], bup[0] * bfw[1] - bup[1] * bfw[0])

    # голова: поворот и наклон относительно корпуса
    head = ""
    fy, fx, fu = dot(face, bfw), dot(face, bleft), dot(face, bup)
    if not posture.startswith("lying"):
        yaw = math.degrees(math.atan2(fx, fy))                       # +: влево
        if abs(yaw) > 25 and math.hypot(fx, fy) > 0.25:
            head = "head turned to " + ("the left" if yaw > 0 else "the right")
        if fu > 0.45:
            head = (head + ", " if head else "") + "looking up"
        elif fu < -0.45:
            head = (head + ", " if head else "") + "looking down"

    arms = {}
    for s, side in (("L", "left"), ("R", "right")):
        if "wrist" + s not in J or "shoulder" + s not in J:
            continue
        sh, el, wr = J["shoulder" + s], J["elbow" + s], J["wrist" + s]
        ang = joint_angle(sh, el, wr)
        laps = [tuple((J["hip" + q][i] + J["knee" + q][i]) / 2 for i in range(3)) for q in "LR" if "hip" + q in J and "knee" + q in J]
        on_lap = posture.startswith(("sitting", "kneeling")) and laps and min(length(sub(wr, l)) for l in laps) < 0.085 * h
        c = None if on_lap else prop_contact(wr, props or [])
        if c:
            arms[s] = f"{side} hand resting on {_name(c[0])}" + (" edge" if c[1] == "side" else "")
            contacts.append({"part": "hand" + s, "prop": c[0].get("tag"), "where": c[1]})
            continue
        hip = J.get("hip" + s)
        other_el = J.get("elbow" + ("R" if s == "L" else "L"))
        d = sub(wr, sh)
        waist = tuple(hip[i] + bup[i] * 0.1 * h for i in range(3)) if hip is not None else None
        if posture.startswith(("on all fours", "kneeling", "crouching")) and wr[2] - ground < 0.1 * h:
            arms[s] = f"{side} hand on the ground"
        elif on_lap:
            arms[s] = f"{side} hand resting on the lap"
        elif tilt > 30 and sh[2] - wr[2] > 0.25 * h and ang > 140:
            arms[s] = f"{side} arm hanging down"
        elif waist is not None and length(sub(wr, waist)) < 0.09 * h and ang < 135:
            arms[s] = f"{side} hand on the hip"
        elif other_el is not None and length(sub(wr, other_el)) < 0.09 * h and ang < 140:
            arms[s] = f"{side} arm folded across the chest"
        elif dot(d, bup) > 0.05 * h:
            arms[s] = f"{side} arm raised"
        elif dot(d, bfw) > 0.22 * h and not posture.startswith(("lying", "on all fours")):
            arms[s] = f"{side} arm extended forward"
        elif ang < 125:
            arms[s] = f"{side} arm bent"
        else:
            arms[s] = f"{side} arm at the side"

    legs = []
    if not posture.startswith(("lying", "sitting cross")):
        if _crossed(J):
            legs.append("legs crossed")
        for s, side in (("L", "left"), ("R", "right")):
            if "foot" + s in J:
                c = prop_contact(J["foot" + s], props or [])
                if c and c[1] == "top":
                    legs.append(f"{side} foot on {_name(c[0])}")
                    contacts.append({"part": "foot" + s, "prop": c[0].get("tag"), "where": "top"})
        if posture == "standing" and knee_ang:
            bent = [s for s, a in zip(("left", "right"), knee_ang) if a < 150]
            if len(bent) == 2:
                legs.append("knees bent")
            elif len(bent) == 1:
                legs.append(f"{bent[0]} knee bent")

    arm_txt = _arms_text(arms)
    parts = [posture] + [x for x in (lean, head, arm_txt) if x] + legs
    return {"posture": posture, "lean": lean, "head": head, "arms": arms, "legs": legs, "contacts": contacts,
            "words": ", ".join(parts)}


def _crossed(J: dict) -> bool:
    """Ноги скрещены: лодыжки поменялись сторонами относительно бёдер."""
    if not all(k in J for k in ("hipL", "hipR", "ankleL", "ankleR")):
        return False
    hx = sub(J["hipL"], J["hipR"])
    ax = sub(J["ankleL"], J["ankleR"])
    hx2, ax2 = (hx[0], hx[1], 0.0), (ax[0], ax[1], 0.0)
    return length(hx2) > 0 and dot(unit(hx2), ax2) < -0.05     # лодыжки зашли друг за друга больше чем на 5 см


def _arms_text(arms: dict) -> str:
    if not arms:
        return ""
    a, b = arms.get("L"), arms.get("R")
    if a and b:
        ka, kb = a.split(" ", 1)[1], b.split(" ", 1)[1]
        if ka == kb:
            if ka == "arm folded across the chest":
                return "arms crossed over the chest"
            return "both " + ka.replace("arm ", "arms ").replace("hand ", "hands ").replace("the side", "the sides").replace("the hip", "the hips").replace("the lap", "the lap")
        return f"{a}, {b}"
    return a or b or ""


# ---------------------------------------------------------------- место в кадре
def frame_position(p: V, cam: dict) -> dict | None:
    """Точка → координаты в кадре (-1..1 по x вправо, по y вверх) и расстояние; None — за камерой."""
    yaw, pitch = math.radians(float(cam.get("yaw", 0))), math.radians(float(cam.get("pitch", 0)))
    fwd = (math.sin(yaw) * math.cos(pitch), math.cos(yaw) * math.cos(pitch), math.sin(pitch))
    right = (math.cos(yaw), -math.sin(yaw), 0.0)
    upv = (right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2], right[0] * fwd[1] - right[1] * fwd[0])
    d = sub(p, _v(cam))
    z = dot(d, fwd)
    if z <= 0.05:
        return None
    hf = math.radians(float(cam.get("hfov", 50)))
    aspect = float(cam.get("aspect", 16 / 9))
    tx = math.tan(hf / 2)
    ty = tx / aspect
    xr, yr = dot(d, right), dot(d, upv)
    roll = math.radians(float(cam.get("roll") or 0))
    if roll:   # превиз: камера повёрнута rotateZ(−roll) — в кадре точки поворачиваются на +roll
        xr, yr = xr * math.cos(roll) - yr * math.sin(roll), xr * math.sin(roll) + yr * math.cos(roll)
    return {"x": xr / z / tx, "y": yr / z / ty, "depth": z, "dist": length(d)}


def placement(sk: dict, cam: dict) -> dict:
    J = {k: _v(v) for k, v in (sk.get("joints") or {}).items()}
    c = J.get("chest") or J["pelvis"]
    fp = frame_position(c, cam)
    if fp is None:
        return {"in_frame": False, "words": "behind the camera"}
    x = fp["x"]
    where = ("on the far left of the frame" if x < -0.6 else "on the left of the frame" if x < -0.2 else
             "in the centre of the frame" if x <= 0.2 else "on the right of the frame" if x <= 0.6 else
             "on the far right of the frame")
    if abs(x) > 1.05:
        where = "just out of frame " + ("left" if x < 0 else "right")
    # к камере лицом / профиль / спиной: «вперёд» тела против направления на камеру
    fw = sk.get("forward") or (0, 1)
    f = unit((float(fw[0]), float(fw[1]), 0.0))
    to_cam = unit((cam["x"] - c[0], cam["y"] - c[1], 0.0))
    a = angle(f, to_cam)
    if a < 40:
        facing = "facing the camera"
    elif a > 140:
        facing = "with the back to the camera"
    else:
        # куда смотрит в кадре: проекция «вперёд» на ось «вправо» камеры
        yaw = math.radians(float(cam.get("yaw", 0)))
        right = (math.cos(yaw), -math.sin(yaw), 0.0)
        facing = ("in profile, facing screen right" if dot(f, right) > 0 else "in profile, facing screen left") if a > 65 else \
            ("three-quarter view, facing screen right" if dot(f, right) > 0 else "three-quarter view, facing screen left")
    dist = fp["dist"]
    return {"in_frame": abs(x) <= 1.05, "x": x, "depth": fp["depth"], "dist": dist, "facing": facing,
            "words": f"{where}, about {dist:.0f} m from the camera, {facing}" if dist >= 1.5 else
                     f"{where}, close to the camera, {facing}"}


# ---------------------------------------------------------------- текст шота главнее позы рига
_DEFER = [
    ("posture", r"\b(kneel\w*|knee[s]? (on|to)|on (one|both|his|her) knees?|sit\w*|seated|lies|lying|lie down|lay down|"
                r"crouch\w*|squat\w*|stand(s|ing)? up|gets? up|rises?|lowers? (himself|herself|themselves)|"
                r"on all fours|falls?|jump\w*|walk\w*|run\w*)\b"),
    ("lean", r"\b(lean\w*|bend\w* (forward|over|down)|bows?|bowing|hunch\w*)\b"),
    ("head", r"\b(head|looks?|looking|gaze\w*|glanc\w*|nods?|nodding|turns? (to|toward)|stares?|eyes)\b"),
    ("armL", r"\b(left (arm|hand|palm|fist|elbow)|both (arms|hands)|his hands|her hands|their hands|arms|hands)\b"),
    ("armR", r"\b(right (arm|hand|palm|fist|elbow)|both (arms|hands)|his hands|her hands|their hands|arms|hands)\b"),
    ("legs", r"\b(legs?|feet|foot|knees?|kicks?|steps?|stepping)\b"),
]


def deferred_parts(text: str) -> set[str]:
    """Что текст шота уже говорит о теле — эти части поза из рига не описывает (не противоречим сценарию)."""
    import re as _re
    t = (text or "").lower()
    out = {k for k, pat in _DEFER if _re.search(pat, t)}
    # «arm/hand/palm» без стороны («his arm extended», «on his palm») — неизвестно какая: обе руки
    if _re.search(r"\b(arm|hand|palm)\b", t) and not _re.search(r"\b(left|right) (arm|hand|palm)\b", t):
        out |= {"armL", "armR"}
    return out


def words(pose: dict, drop: set[str] | None = None) -> str:
    """Фраза позы без частей из drop (posture, lean, head, armL, armR, legs)."""
    drop = drop or set()
    arms = {k: v for k, v in pose["arms"].items() if "arm" + k not in drop}
    parts = ([] if "posture" in drop else [pose["posture"]]) + \
        [x for k, x in (("lean", pose["lean"]), ("head", pose["head"])) if x and k not in drop] + \
        ([_arms_text(arms)] if arms else []) + ([] if "legs" in drop else list(pose["legs"]))
    return ", ".join(p for p in parts if p)


def changes(a: dict, b: dict, drop: set[str] | None = None) -> str:
    """Поза в начале (a) → в конце шота (b): что изменилось, по-английски; '' — ничего."""
    drop = drop or set()
    out = []
    if a["posture"] != b["posture"] and "posture" not in drop:
        out.append(b["posture"])
    if a["lean"] != b["lean"] and "lean" not in drop:
        out.append(b["lean"] or "upright")
    if a["head"] != b["head"] and "head" not in drop and b["head"]:
        out.append(b["head"])
    for s in ("L", "R"):
        if a["arms"].get(s) != b["arms"].get(s) and "arm" + s not in drop and b["arms"].get(s):
            out.append(b["arms"][s])
    return ", ".join(out)


def _text_per_person(text: str, people: list[dict], names: dict) -> dict:
    """Какие куски текста шота относятся к какому персонажу: фразы с его именем; фразы без имён («who sits…»,
    «he kneels») — к последнему названному; если имён в тексте нет совсем — всё к каждому."""
    import re as _re
    clauses = [c for c in _re.split(r"(?<=[.;!?])\s+|,\s+", text or "") if c.strip()]
    low = lambda s: s.lower()
    mentioned_any = False
    per: dict = {id(sk): [] for sk in people}
    last: list = []
    for c in clauses:
        who = [sk for sk in people if any(_re.search(r"\b" + _re.escape(low(n)) + r"\b", low(c)) for n in names[id(sk)])]
        if who:
            mentioned_any = True
            last = [who[-1]] if len(who) > 1 and _re.search(r"\b(who|whom)\b", low(c)) else who
            # «A raises his hand to greet B»: действие — у первого названного
            target = [who[0]] if len(who) > 1 else who
        else:
            target = last
        for sk in target:
            per[id(sk)].append(c)
        if who and len(who) > 1:
            last = [who[-1]]
    if not mentioned_any:
        return {k: text or "" for k in per}
    return {k: " ".join(v) for k, v in per.items()}


def describe(people: list[dict], props: list[dict], cam: dict | None, looks: dict | None = None,
             text: str = "", people_end: list[dict] | None = None) -> list[dict]:
    """Все персонажи кадра → [{tag, text}], ближние к камере — первыми; «in front of / behind» — между ними.
    text — действие шота: части тела, о которых он говорит, поза рига не описывает. people_end — скелеты
    в конце шота (видео): изменения позы — «by the end, …»."""
    names = {id(sk): [n for n in (str(sk.get("tag") or "").lstrip("@"), str(sk.get("label") or "")) if n] for sk in people}
    per = _text_per_person(text, people, names)
    ends = {sk.get("id") or sk.get("tag"): sk for sk in people_end or []}
    out = []
    for sk in people:
        pose = classify(sk, props)
        drop = deferred_parts(per.get(id(sk), ""))
        pose["words"] = words(pose, drop)
        end = ends.get(sk.get("id") or sk.get("tag"))
        if end is not None:
            ch = changes(pose, classify(end, props), drop)
            pose["end"] = ch
        pl = placement(sk, cam) if cam else {"in_frame": True, "words": "", "depth": 0}
        if cam and not pl.get("in_frame", True):
            continue
        name = str(sk.get("tag") or sk.get("label") or "a person").lstrip("@")
        look = (looks or {}).get(sk.get("tag") or "", "")
        out.append({"tag": sk.get("tag"), "name": name, "pose": pose, "place": pl, "depth": pl.get("depth", 0), "look": look})
    out.sort(key=lambda r: r["depth"])
    for i, r in enumerate(out):
        rel = ""
        if len(out) > 1 and cam:
            if i == 0 and out[1]["depth"] - r["depth"] > 1.0:
                rel = f"in front of {out[1]['name']}"
            elif i > 0 and r["depth"] - out[0]["depth"] > 1.0:
                rel = f"behind {out[0]['name']}"
        who = r["name"] + (f" ({r['look']})" if r["look"] else "")
        bits = [x for x in (r["pose"]["words"], r["place"].get("words"), rel) if x]
        if r["pose"].get("end"):
            bits.append("by the end of the shot: " + r["pose"]["end"])
        r["text"] = f"{who}: " + "; ".join(bits)
    return out


def pose_tags(pose: dict) -> list[str]:
    """Для тег-моделей (Anima/SDXL): поза → теги Danbooru."""
    p = pose["posture"]
    t = {"standing": "standing", "crouching": "squatting", "on all fours": "all fours",
         "lying on the back": "lying, on back", "lying face down": "lying, on stomach", "lying on the side": "lying, on side",
         "kneeling on both knees": "kneeling", "kneeling on one knee": "on one knee",
         "sitting on the ground": "sitting, on ground", "sitting cross-legged on the ground": "indian style, sitting"}.get(p)
    tags = [t] if t else (["sitting"] if p.startswith("sitting") else [])
    if pose["lean"] == "leaning forward":
        tags.append("leaning forward")
    if pose["lean"] == "leaning back":
        tags.append("leaning back")
    if "looking up" in pose["head"]:
        tags.append("looking up")
    if "looking down" in pose["head"]:
        tags.append("looking down")
    arms = " ".join(pose["arms"].values())
    if arms.count("raised") == 2:
        tags.append("arms up")
    elif "raised" in arms:
        tags.append("arm up")
    if "extended forward" in arms:
        tags.append("outstretched arm")
    if "at the side" in arms and arms.count("at the side") == 2:
        tags.append("arms at sides")
    if "legs crossed" in pose["legs"]:
        tags.append("crossed legs")
    return tags


def summary(rows: list[dict]) -> str:
    return " ".join(r["text"].rstrip(".") + "." for r in rows)


