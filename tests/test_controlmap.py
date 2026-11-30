"""Карты управления из 3D: поза OpenPose COCO-18 (цвета, стороны, линии) на известной позе, глубина/видео → входной файл,
e2e: «Снять шот» с картой → граф режима управления ссылается на загруженную карту."""
import asyncio
import base64
import io

import pytest

from genstudio import controlmap as CM
from test_scene import _person

CAM = {"x": 0, "y": 4, "z": 1.3, "yaw": 180, "pitch": 0, "roll": 0, "hfov": 40}   # с севера смотрит на юг


def _px(img, p):
    return img.getpixel((int(round(p[0])), int(round(p[1]))))


def test_pose_map_known_pose():
    sk = _person("@Abai", 0, 0)                     # лицом на север = к камере
    W, H = 512, 512
    kps = CM.keypoints2d(sk, {**CAM, "aspect": 1}, W, H)
    assert all(k is not None for k in kps)          # лицом к камере видно всё
    neck, rsh, lsh = kps[1], kps[2], kps[5]
    assert rsh[0] < neck[0] < lsh[0]                # правое плечо человека — слева в кадре (лицом к нам)
    assert abs(neck[0] - W / 2) < 2 and kps[0][1] < neck[1] < kps[8][1] < kps[9][1] < kps[10][1]
    img = CM.render_pose([sk], CAM, W, H)
    assert _px(img, rsh) == CM.COLORS[2] and _px(img, lsh) == CM.COLORS[5] and _px(img, neck) == CM.COLORS[1]
    mid = ((neck[0] + rsh[0]) / 2, (neck[1] + rsh[1]) / 2)
    assert _px(img, mid) == tuple(int(c * 0.6) for c in CM.COLORS[0])        # линия шея→правое плечо, прозрачность 0.6
    assert img.getpixel((5, 5)) == (0, 0, 0) and img.getpixel((W - 5, H - 5)) == (0, 0, 0)
    # спиной к камере: лица (нос, глаза) не видно, стороны меняются местами
    back = _person("@Abai", 0, 0, fwd=(0, -1))
    back["joints"].update({k.replace("L", "#").replace("R", "L").replace("#", "R"): v for k, v in back["joints"].items()
                           if k.endswith(("L", "R"))})
    kb = CM.keypoints2d(back, {**CAM, "aspect": 1}, W, H)
    assert kb[0] is None and kb[14] is None and kb[15] is None and kb[2][0] > kb[5][0]
    # завал камеры поворачивает картинку
    rolled = CM.keypoints2d(sk, {**CAM, "roll": 20, "aspect": 1}, W, H)
    assert abs(rolled[1][0] - neck[0]) > 1 or abs(rolled[13][0] - kps[13][0]) > 3


def test_mp4_encode_frames():
    pytest.importorskip("av")
    import av
    from PIL import Image
    frames = [CM.render_pose([_person("@A", 0.1 * i, 0)], CAM, 320, 240) for i in range(9)]
    data = CM.encode_mp4(frames, 16)
    with av.open(io.BytesIO(data)) as c:
        n = sum(1 for _ in c.decode(video=0))
    assert n == 9 and isinstance(frames[0], Image.Image)


def test_e2e_shot_with_pose_map(env):
    from test_e2e import Ctx, sparse, wait_job
    from genstudio import paths

    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "GenStudio_Models"
            m = c.app.mm.model("z_image_turbo")
            files = c.app.mm.files()
            mode = next(x for x in __import__("genstudio.workflows", fromlist=["x"]).list_modes("z_image_turbo") if x["id"] == "control")
            need = {fid for v in m["variants"] for fid in v["files"]} | {f for e in m.get("extras") or [] for f in e.get("files") or []}
            for fid in need:
                f = files[fid]
                sparse(md / f["dir"] / f["filename"].split("/")[-1], int(f.get("size") or float(f.get("size_gb") or 0.01) * 1e9))
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            cm = await c.api("/api/scene/control", {"kind": "pose", "width": 640, "height": 384,
                                                     "frames": [{"people": [_person("@Abai", 0, 0)], "camera": CAM}]})
            assert cm["kind"] == "image" and (paths.inputs_dir() / cm["token"]).exists()
            # глубина: кадры PNG со страницы → видео
            from PIL import Image
            pngs = []
            for i in range(5):
                b = io.BytesIO(); Image.new("RGB", (64, 64), (i * 40,) * 3).save(b, "PNG")
                pngs.append("data:image/png;base64," + base64.b64encode(b.getvalue()).decode())
            try:
                import av  # noqa: F401
                dv = await c.api("/api/scene/control", {"kind": "depth", "width": 64, "height": 64, "fps": 16, "frames": pngs})
                assert dv["kind"] == "video" and dv["token"].endswith(".mp4")
            except ImportError:
                pass
            ref = {"project": "p", "clip": "clip1", "cam": "c1", "label": "Блок 1 · шот 1"}
            await c.api("/api/generate", {"model_id": "z_image_turbo", "mode_id": "control", "files": {"control_image": cm["token"]},
                                          "params": {"prompt": "a man standing", "width": 640, "height": 384, "photo": True,
                                                     "steps": 4, "seed": 1, "control_preprocess": "none", "ref_size": "custom",
                                                     "scene_ref": ref}})
            j = await wait_job(c)
            assert j["status"] == "done", j
            g = c.fake.prompts[-1]
            loads = [n["inputs"]["image"] for n in g.values() if n["class_type"] == "LoadImage"]
            assert loads == ["gs_" + cm["token"]], loads                       # граф ссылается на карту позы
            assert not any("Preprocessor" in n["class_type"] or n["class_type"] in ("Canny", "DWPreprocessor") for n in g.values())
            assert mode["reference"]["kind"] == "control"
    asyncio.run(main())
