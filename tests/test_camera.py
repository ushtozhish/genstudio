"""«Камера»: числа → английская формулировка (крупность при разных фокусных, ракурс, сторона, голландский угол,
движение), нормализация состояния, сборка промпта под стиль модели, сквозной сценарий генерации с камерой."""
import asyncio
import json
import math

from genstudio import camera as C
from genstudio import workflows as W
from test_e2e import Ctx, sparse, wait_job, wan_files


def _cam(**kw):
    return C.normalize({"enabled": True, **kw})


def test_normalize_and_defaults():
    s = C.normalize({"az": 400, "el": 120, "dist": -1, "focal": 5, "roll": 90, "subject": "alien", "target": "x",
                     "move": {"type": "warp", "amount": 7}, "junk": 1})
    assert s["az"] == 40 and s["el"] == 89 and s["dist"] == 0.15 and s["focal"] == 14 and s["roll"] == 45
    assert s["subject"] == "person" and s["target"] == "center" and s["move"] == {"type": "static", "amount": 1.0}
    assert "junk" not in s and not s["enabled"]
    assert C.normalize(json.loads(json.dumps(s))) == s                      # сериализация без потерь
    assert C.normalize({"ots": True})["ots"] is False                       # «через плечо» только для «Двое»
    assert C.normalize({"subject": "two", "ots": True})["ots"] is True
    d = C.normalize(C.DEFAULT)
    assert C.shot_id(d) == "ms"                                             # по умолчанию — средний план


def test_vfov_and_shot_sizes_at_different_focal_lengths():
    assert math.isclose(math.degrees(C.vfov(50, 1.5)), 27.0, abs_tol=0.1)   # 50 мм на 3:2 — вертикально 27°
    assert C.vfov(50, 0.8) > C.vfov(50, 1.5)                               # вертикальный кадр: длинная сторона — высота
    for f in (14, 24, 35, 50, 85, 135, 200):
        for sid in ("ecu", "cu", "mcu", "ms", "cowboy", "fs", "ws", "ews"):
            s = C.apply_preset(_cam(focal=f), "shot", sid)
            assert C.shot_id(s) == sid, (f, sid, s["dist"])
    cu24 = C.apply_preset(_cam(focal=24), "shot", "cu")
    cu135 = C.apply_preset(_cam(focal=135), "shot", "cu")
    assert cu135["dist"] > 4 * cu24["dist"]                                 # тот же план — длиннофокусный дальше
    assert C.apply_preset(_cam(), "shot", "cu")["target"] == "eyes"
    assert C.apply_preset(_cam(), "shot", "fs")["target"] == "center"
    # смена объектива сохраняет крупность (меняется только перспектива)
    ms = C.apply_preset(_cam(), "shot", "ms")
    assert C.shot_id(C.apply_preset(ms, "lens", "135")) == "ms"
    # предметы и машины — относительно своего размера
    assert C.shot_id(C.apply_preset(_cam(subject="object"), "shot", "cu")) == "cu"
    assert C.shot_id(C.apply_preset(_cam(subject="vehicle"), "shot", "ws")) == "ws"


def test_angles_sides_dutch_lens():
    p = C.parts(_cam(el=0))
    assert p["angle_en"] == "eye-level" and p["side_en"] == "front view"
    assert C.parts(_cam(el=30))["angle_en"] == "high angle"
    assert C.parts(_cam(el=-30))["angle_en"] == "low angle"
    assert C.parts(_cam(el=65))["angle_en"] == "bird's-eye view"
    assert C.parts(_cam(el=-70))["angle_en"].startswith("worm's-eye")
    assert C.parts(_cam(el=88, subject="object"))["angle_en"].startswith("top-down overhead shot (flat lay)")
    assert C.parts(_cam(az=40))["side_en"] == "three-quarter view from the subject's left"
    assert C.parts(_cam(az=-40))["side_ru"] == "3/4 справа"
    assert C.parts(_cam(az=90))["side_en"] == "left side profile view"
    assert C.parts(_cam(az=180))["side_en"] == "view from behind"
    assert C.parts(_cam(az=140))["side_en"].startswith("three-quarter rear")
    assert C.parts(C.apply_preset(_cam(subject="two"), "side", "ots"))["side_en"] == "over-the-shoulder shot"
    assert C.parts(_cam(roll=12))["dutch"] and not C.parts(_cam(roll=3))["dutch"]
    assert C.apply_preset(_cam(), "angle", "dutch")["roll"] == 15
    assert C.apply_preset(_cam(roll=15), "angle", "dutch")["roll"] == 0
    assert "ultra-wide" in C.lens_phrase(14) and "telephoto" in C.lens_phrase(135) and "portrait" in C.lens_phrase(85)
    assert C.caption_ru(_cam(az=40, el=-30, focal=35)).endswith("снизу · 3/4 слева · 35 мм")


def test_movement_phrases():
    s = C.apply_preset(_cam(move={"type": "dolly_in", "amount": 0.9}), "shot", "ms")
    ph = C.movement_phrase(s)
    assert ph.startswith("The camera performs a fast dolly-in from a medium shot to a ") and "over the shot" in ph
    assert C.shot_id({**s, **C.end_pose(s)}) in ("mcu", "cu", "ecu")
    assert "dolly-out" in C.movement_phrase(_cam(move={"type": "dolly_out", "amount": 0.3}))
    assert C.movement_phrase(_cam(move={"type": "static"})).startswith("Static locked-off")
    assert C.movement_phrase(_cam(move={"type": "pan_left", "amount": 0.2})) == "A slow pan to the left."
    assert "orbits 60 degrees around the subject to the left" in C.movement_phrase(_cam(move={"type": "orbit_left", "amount": 0.5}))
    assert "crane up" in C.movement_phrase(_cam(move={"type": "crane_up", "amount": 0.6}))
    assert "Handheld" in C.movement_phrase(_cam(move={"type": "handheld"}))
    cust = _cam(move={"type": "custom"}, dist=4, az=0, end={"az": 60, "el": 0, "dist": 1.5, "focal": 50, "roll": 0,
                                                               "target": "eyes"})
    ph = C.movement_phrase(cust)
    assert ph.startswith("The camera pushes in from a ") and "orbits 60 degrees to the left" in ph


def test_assemble_per_style():
    s = C.apply_preset(_cam(az=40, el=-30, focal=35), "shot", "ms")
    out, cl = C.assemble("A woman on a rooftop at dusk", s, "photo_nl")
    assert out == "A woman on a rooftop at dusk. " + cl and cl.startswith("Medium shot, low angle, three-quarter view")
    assert "35mm lens" in cl
    out, cl = C.assemble("1girl, solo, rooftop", s, "anima_tags")
    assert out == "1girl, solo, rooftop, " + cl and cl == "upper body, waist up, from below, three-quarter view"
    out, cl = C.assemble("photo, woman", C.apply_preset(s, "angle", "dutch"), "sdxl_tags")
    assert "medium shot" in cl and "dutch angle" in cl and out.startswith("photo, woman, medium shot")
    v = {**s, "move": {"type": "dolly_in", "amount": 0.5}}
    out, cl = C.assemble("A woman walks.", v, "video", is_video=True)
    assert out.startswith("The camera performs a steady dolly-in") and "A woman walks. Medium shot" in out
    out, cl = C.assemble("A woman walks.", v, "video", is_video=True, image_conditioned=True)
    assert out.endswith("A woman walks.") and "Medium shot" not in out              # кадр задаёт картинка
    assert C.assemble("", s, "anima_tags")[0] == C.clause(s, "anima_tags")["text"]
    assert C.image_conditioned_mode({"inputs": ["prompt", "start_image"]})
    assert not C.image_conditioned_mode({"inputs": ["prompt", "negative"]})
    m = next(x for x in W.load_catalog()["models"] if x["id"] == "wan22_ti2v_5b")
    t = C.for_target(m, next(x for x in W.list_modes("wan22_ti2v_5b") if x["id"] == "i2v"), 832, 480)
    assert t == {"family": "video", "is_video": True, "image_conditioned": True, "aspect": 832 / 480}


def test_generate_with_camera(env):
    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "GenStudio_Models"
            m, v, _e = wan_files(c.app)
            files = c.app.mm.files()
            for fid in v["files"]:
                f = files[fid]
                sparse(md / f["dir"] / f["filename"].split("/")[-1], int(f.get("size") or float(f["size_gb"]) * 1e9))
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            info = await c.api("/api/camera/info")
            assert set(info["subjects"]) == {"person", "two", "group", "object", "vehicle"} and info["moves"]
            cam = await c.api("/api/camera/preset", {"camera": {"enabled": True, "az": 40, "el": -30, "focal": 35},
                                                     "kind": "shot", "value": "ms", "model_id": "wan22_ti2v_5b",
                                                     "mode_id": "t2v", "width": 832, "height": 480})
            cam["move"] = {"type": "dolly_in", "amount": 0.5}
            d = await c.api("/api/camera/describe", {"camera": cam, "model_id": "wan22_ti2v_5b", "mode_id": "t2v",
                                                     "width": 832, "height": 480})
            assert d["caption"].startswith("наезд · средний план · снизу · 3/4 слева · 35 мм") and d["end_pose"]
            assert d["clause"].startswith("The camera performs") and d["target"]["is_video"]
            params = {"prompt": "закат над морем", "width": 832, "height": 480, "seconds": 1, "steps": 3, "seed": 5,
                      "camera": cam}
            job = await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "params": params})
            assert job["meta"]["prompt"] == "закат над морем" and job["meta"]["camera"].startswith("наезд")
            j = await wait_job(c)
            assert j["status"] == "done", j
            p = c.fake.prompts[-1]
            texts = [n["inputs"].get("text") for n in p.values() if n["class_type"] == "CLIPTextEncode"]
            assert any(t and t.startswith("The camera performs a steady dolly-in") and "закат над морем" in t
                       and "Medium shot, low angle" in t for t in texts), texts
            h = (await c.api("/api/history"))[0]["params"]
            assert h["prompt_user"] == "закат над морем" and h["camera_clause"] == d["clause"]
            assert h["camera"]["focal"] == 35 and h["camera"]["enabled"]
            # без камеры (выключена) — промпт как есть, полей камеры нет
            params2 = {**params, "camera": {**cam, "enabled": False}, "seed": 6}
            await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "params": params2})
            await wait_job(c)
            h2 = (await c.api("/api/history"))[0]["params"]
            assert h2["prompt"] == "закат над морем" and "camera" not in h2 and "camera_clause" not in h2
            # i2v: кадр задаёт картинка — только движение
            d2 = await c.api("/api/camera/describe", {"camera": cam, "model_id": "wan22_ti2v_5b", "mode_id": "i2v"})
            assert d2["target"]["image_conditioned"] and "Medium shot" not in d2["clause"]
    asyncio.run(main())
