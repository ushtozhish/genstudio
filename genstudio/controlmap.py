"""Карты управления из 3D «Сцены»: поза OpenPose (COCO-18) и глубина, кадр или видео.

Поза рисуется здесь (детерминированно, проверяемо): скелет рига (pose.py) → проекция через камеру шота →
18 точек COCO в порядке OpenPose → линии-«эллипсы» и точки стандартных цветов на чёрном фоне, как
controlnet_aux.open_pose.draw_bodypose (так их понимают Union-ControlNet / Fun Control / IC-LoRA).
Глубину рисует страница (WebGL, ближе — светлее, нормировано по шоту) и присылает PNG-кадры.
Видео-карта: кадры → mp4 (H.264, yuv420p) через PyAV — он есть во встроенном Python движка.
"""
from __future__ import annotations

import hashlib
import io
import math

from . import paths
from . import pose as PO

# порядок OpenPose COCO-18: R/L — стороны самого человека
KP = ["nose", "neck", "RShoulder", "RElbow", "RWrist", "LShoulder", "LElbow", "LWrist", "RHip", "RKnee", "RAnkle",
      "LHip", "LKnee", "LAnkle", "REye", "LEye", "REar", "LEar"]
# пары (1-based, как в controlnet_aux) и цвета
LIMBS = [(2, 3), (2, 6), (3, 4), (4, 5), (6, 7), (7, 8), (2, 9), (9, 10), (10, 11), (2, 12), (12, 13), (13, 14),
         (2, 1), (1, 15), (15, 17), (1, 16), (16, 18)]
COLORS = [(255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0), (85, 255, 0), (0, 255, 0),
          (0, 255, 85), (0, 255, 170), (0, 255, 255), (0, 170, 255), (0, 85, 255), (0, 0, 255), (85, 0, 255),
          (170, 0, 255), (255, 0, 255), (255, 0, 170), (255, 0, 85)]
_J = {"neck": "neck", "RShoulder": "shoulderR", "RElbow": "elbowR", "RWrist": "wristR", "LShoulder": "shoulderL",
      "LElbow": "elbowL", "LWrist": "wristL", "RHip": "hipR", "RKnee": "kneeR", "RAnkle": "ankleR", "LHip": "hipL",
      "LKnee": "kneeL", "LAnkle": "ankleL"}


def _norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1e-9
    return tuple(x / n for x in v)


def keypoints3d(sk: dict) -> dict[str, tuple]:
    """Скелет рига → 18 точек COCO в мире (нос, глаза, уши — от головы и направления лица)."""
    J = {k: PO._v(v) for k, v in (sk.get("joints") or {}).items()}
    out = {k: J[j] for k, j in _J.items() if j in J}
    if "head" in J:
        hd = J["head"]
        r = 0.066 * float(sk.get("height") or 1.75)
        f = _norm(PO.sub(J["face"], hd)) if "face" in J else (0.0, 1.0, 0.0)
        up = _norm(PO.sub(hd, J["neck"])) if "neck" in J else (0.0, 0.0, 1.0)
        side = _norm((up[1] * f[2] - up[2] * f[1], up[2] * f[0] - up[0] * f[2], up[0] * f[1] - up[1] * f[0]))  # к ЛЕВОЙ
        at = lambda a, b, c: (hd[0] + f[0] * a + up[0] * b + side[0] * c, hd[1] + f[1] * a + up[1] * b + side[1] * c,
                              hd[2] + f[2] * a + up[2] * b + side[2] * c)
        out["nose"] = at(0.97 * r, -0.1 * r, 0)
        out["LEye"], out["REye"] = at(0.8 * r, 0.2 * r, 0.38 * r), at(0.8 * r, 0.2 * r, -0.38 * r)
        out["LEar"], out["REar"] = at(-0.05 * r, 0.1 * r, 0.95 * r), at(-0.05 * r, 0.1 * r, -0.95 * r)
        out["_face"], out["_side"] = f, side
    return out


def keypoints2d(sk: dict, cam: dict, width: int, height: int) -> list[tuple[float, float] | None]:
    """18 точек в пикселях (None — не видна: за камерой; глаза/нос — лицо от камеры; ухо — с дальней стороны)."""
    P = keypoints3d(sk)
    camp = PO._v(cam)
    res: list = []
    to_cam = None
    if "_face" in P and "nose" in P:
        to_cam = _norm(PO.sub(camp, P["nose"]))
    for name in KP:
        p = P.get(name)
        if p is None:
            res.append(None)
            continue
        if to_cam and name in ("nose", "LEye", "REye") and PO.dot(P["_face"], to_cam) < -0.15:
            res.append(None)
            continue
        if to_cam and name in ("LEar", "REar"):
            sd = P["_side"] if name == "LEar" else tuple(-x for x in P["_side"])
            if PO.dot(sd, to_cam) < -0.35:
                res.append(None)
                continue
        fp = PO.frame_position(p, cam)
        if fp is None:
            res.append(None)
            continue
        res.append(((fp["x"] + 1) / 2 * width, (1 - fp["y"]) / 2 * height))
    return res


def draw_pose(people_kps: list[list], width: int, height: int):
    """Чёрный кадр с позами в стиле OpenPose (controlnet_aux draw_bodypose)."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (width, height), (0, 0, 0))
    over = Image.new("RGB", (width, height), (0, 0, 0))
    d = ImageDraw.Draw(over)
    stick = max(4, round(min(width, height) / 128))
    for kps in people_kps:
        for i, (a, b) in enumerate(LIMBS):
            pa, pb = kps[a - 1], kps[b - 1]
            if pa is None or pb is None:
                continue
            (x1, y1), (x2, y2) = pa, pb
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            ln = math.hypot(x2 - x1, y2 - y1) / 2
            ang = math.atan2(y2 - y1, x2 - x1)
            pts = [(mx + ln * math.cos(t) * math.cos(ang) - stick * math.sin(t) * math.sin(ang),
                    my + ln * math.cos(t) * math.sin(ang) + stick * math.sin(t) * math.cos(ang))
                   for t in [k * math.pi / 18 for k in range(36)]]
            d.polygon(pts, fill=COLORS[i])
    # линии — с прозрачностью 0.6 поверх чёрного, точки — полным цветом (как в оригинале)
    img = Image.blend(img, over, 0.6)
    d = ImageDraw.Draw(img)
    for kps in people_kps:
        for i, p in enumerate(kps):
            if p is None:
                continue
            x, y = p
            d.ellipse((x - stick, y - stick, x + stick, y + stick), fill=COLORS[i])
    return img


def render_pose(people: list[dict], cam: dict, width: int, height: int):
    cam = {**cam, "aspect": width / height}
    return draw_pose([keypoints2d(sk, cam, width, height) for sk in people], width, height)


def png_bytes(img) -> bytes:
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def encode_mp4(frames: list, fps: float) -> bytes:
    """Кадры (PIL.Image) → mp4 H.264 yuv420p (размер чётный). PyAV — из встроенного Python движка."""
    import av
    import numpy as np
    w, h = frames[0].size
    w2, h2 = w - w % 2, h - h % 2
    buf = io.BytesIO()
    with av.open(buf, "w", format="mp4") as c:
        st = c.add_stream("libx264", rate=max(1, int(round(fps))))
        st.width, st.height, st.pix_fmt = w2, h2, "yuv420p"
        st.options = {"crf": "12", "preset": "veryfast"}
        for im in frames:
            arr = np.asarray(im.convert("RGB"))[:h2, :w2]
            for p in st.encode(av.VideoFrame.from_ndarray(arr, format="rgb24")):
                c.mux(p)
        for p in st.encode():
            c.mux(p)
    return buf.getvalue()


def save_input(data: bytes, ext: str) -> str:
    """В папку входных файлов по хэшу (как /api/upload) → токен."""
    token = hashlib.sha1(data).hexdigest()[:20] + ext
    dest = paths.inputs_dir() / token
    if not dest.exists():
        dest.write_bytes(data)
    return token


def load_png(b: bytes, size: tuple[int, int] | None = None):
    from PIL import Image
    im = Image.open(io.BytesIO(b)).convert("RGB")
    if size and im.size != size:
        im = im.resize(size)
    return im

