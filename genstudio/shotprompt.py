"""«Снять шот»: шот «Сцены» → промпт для локальной модели (один шот = одна генерация).

Источник истины для слов о камере — camera.py (те же фразы, что у панели «Камера» на «Создать»): камера превиза
(точка, взгляд, фокусное, завал, движение) переводится в состояние camera.py относительно объекта, на который она
смотрит. Поза и место персонажей — pose.py. Собирается под prompt_style модели:
  photo_nl / ideogram — действие → персонажи и позы → обстановка → кадр (предложением в конце);
  video               — движение камеры → действие → позы → обстановка → кадр;
  anima_tags / sdxl_tags — действие, затем теги позы, обстановки и кадра через запятую.
"""
from __future__ import annotations

import math
import re

from . import camera as CAM
from . import pose as PO

# движения превиза → camera.py (остальные — английская фраза превиза как есть)
_MOVE_MAP = {"static": ("static", None), "handheld": ("handheld", None)}


def _move(cam: dict) -> dict:
    mv, a = str(cam.get("move") or "static"), float(cam.get("amt") or 0)
    amount = max(0.05, min(1.0, abs(a) / 3.0)) if mv in ("dolly", "truck", "pedestal") else \
        max(0.05, min(1.0, abs(a) / 120.0)) if mv in ("arc", "pan", "tilt") else 0.5
    t = {"static": "static", "handheld": "handheld",
         "dolly": "dolly_in" if a >= 0 else "dolly_out", "truck": "truck_right" if a >= 0 else "truck_left",
         "pan": "pan_right" if a >= 0 else "pan_left", "tilt": "tilt_up" if a >= 0 else "tilt_down",
         "pedestal": "crane_up" if a >= 0 else "crane_down", "arc": "orbit_left" if a >= 0 else "orbit_right"}.get(mv)
    if t:
        return {"type": t, "amount": round(amount, 2)}
    return {"type": "static", "amount": 0.5, "text": str(cam.get("move_clause") or "").strip()}


def camera_state(cam: dict, target: dict | None, n_people: int = 1) -> dict:
    """Камера превиза → состояние camera.py. target: {x,y,z (точка взгляда), base (низ объекта), forward (x,y), kind}."""
    st: dict = {"enabled": True, "focal": float(cam.get("f") or 35), "roll": float(cam.get("roll") or 0),
                "move": _move(cam)}
    if not target:
        st.update({"subject": "object", "az": 0, "el": float(cam.get("pitch") or 0) * -1, "dist": 5, "target": "center"})
        return CAM.normalize(st)
    kind = target.get("kind") or "person"
    subj = ("two" if n_people == 2 else "group" if n_people >= 3 else "person") if kind == "person" else "object"
    tx, ty, tz = float(target["x"]), float(target["y"]), float(target["z"])
    dx, dy, dz = float(cam["x"]) - tx, float(cam["y"]) - ty, float(cam["z"]) - tz
    fw = target.get("forward") or (0, 1)
    f = (float(fw[0]), float(fw[1]))
    fl = math.hypot(*f) or 1
    f = (f[0] / fl, f[1] / fl)
    # азимут: 0 — камера спереди, + — с левой стороны объекта (против часовой сверху)
    az = math.degrees(math.atan2(f[0] * dy - f[1] * dx, f[0] * dx + f[1] * dy))
    horiz = math.hypot(dx, dy)
    el = math.degrees(math.atan2(dz, horiz))
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    # точка прицела → ближайшая «цель» camera.py по высоте над низом объекта
    base = float(target.get("base") or 0)
    rel = tz - base
    targets = CAM.SUBJECTS[subj]["targets"]
    tname = min(targets, key=lambda k: abs(targets[k] - rel)) if subj != "object" else "center"
    st.update({"subject": subj, "az": az, "el": el, "dist": dist, "target": tname})
    return CAM.normalize(st)


def _clean(t: str) -> str:
    t = re.sub(r"@(?!image\d)([\w\-]+)", r"\1", t or "")         # @Abai → Abai (метки примеров @imageN остаются)
    return re.sub(r"\s+", " ", t).strip()


def _sent(t: str) -> str:
    t = t.strip()
    if not t:
        return ""
    t = t[0].upper() + t[1:]
    return t if t.endswith((".", "!", "?")) else t + "."


def build(shot: dict, family: str = "photo_nl", is_video: bool = False, image_conditioned: bool = False,
          aspect: float = 16 / 9) -> dict:
    """shot: {act, fin, people:[скелеты pose.py + tag], props:[...], camera:{x,y,z,yaw,pitch,f,roll,move,amt,move_clause,
    hfov}, target:{x,y,z,base,forward,kind}, env, looks:{tag: look}} → {prompt, parts, camera}."""
    cam = dict(shot.get("camera") or {})
    if "hfov" not in cam:
        cam["hfov"] = math.degrees(2 * math.atan(18 / float(cam.get("f") or 35)))
    cam.setdefault("aspect", aspect)
    rows = PO.describe(shot.get("people") or [], shot.get("props") or [], cam, shot.get("looks") or {},
                       text=f"{shot.get('act') or ''} {shot.get('fin') or ''}",
                       people_end=shot.get("people_end") if is_video else None)
    state = camera_state(cam, shot.get("target"), len(rows) or 1)
    act = _clean(shot.get("act") or "")
    fin = _clean(shot.get("fin") or "")
    env = _clean(shot.get("env") or "")
    if family in ("anima_tags", "sdxl_tags"):
        tags = []
        if len(rows) == 1:
            tags.append("solo")
        for r in rows:
            tags += PO.pose_tags(r["pose"])
        bits = [act.rstrip(".")] + [", ".join(dict.fromkeys(tags))] + [env.rstrip(".")]
        base = ", ".join(b for b in bits if b)
    else:
        action = act
        if fin:
            action = (action.rstrip(".") + (", then " if is_video else "; ") + fin) if action else fin
        people = " ".join(_sent(_clean(r["text"])) for r in rows)
        base = " ".join(x for x in (_sent(action), people, _sent(env)) if x)
    prompt, cam_text = CAM.assemble(base, state, family, aspect, is_video, image_conditioned)
    return {"prompt": prompt, "camera": state, "camera_text": cam_text,
            "parts": {"action": act, "fin": fin, "people": [r["text"] for r in rows], "env": env,
                      "poses": [{"tag": r["tag"], **r["pose"]} for r in rows]}}
