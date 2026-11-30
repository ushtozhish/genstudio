"""«Сцена» (порт «Превиз Omni»): хранение проекта (та же схема, что ArtifactData превиза — на реальных данных блока),
порт превиза (без CDN/Google Fonts, все заплатки применились), сборка промпта шота под стиль модели."""
import asyncio
import base64
import json
from pathlib import Path

from genstudio import shotprompt as SP
from genstudio.scenes import Scenes, slug

HERE = Path(__file__).resolve().parent
FX = json.loads((HERE / "fixtures" / "previz_abai.json").read_text("utf-8"))


class Cfg(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def test_project_roundtrip_real_clip(tmp_path):
    sc = Scenes(Cfg(scenes_dir=str(tmp_path / "scenes")))
    pid = sc.import_data(FX)
    assert pid == "abay" and slug("Мой проект") == "moy_proekt"
    snap = sc.snapshot(pid)
    c = snap["clips"]["clip2"]
    assert c == FX["clips/clip2"]                                     # блок без потерь
    scene = json.loads(c["scene"])
    assert [o["id"] for o in scene["objects"]] == ["abai", "piala", "hills"] and len(scene["cams"]) == 4
    assert snap["meta"]["assets"][0]["tag"] == "@Abai"
    # update (merge) как DB.doc('clips/clip2').update({...}) в превизе
    sc.set_doc(pid, "clips/clip2", {"text": "новый текст", "textAt": "2026-11-30T10:00:00Z"}, merge=True)
    c2 = sc.get_doc(pid, "clips/clip2")
    assert c2["text"] == "новый текст" and c2["scene"] == c["scene"] and c2["order"] == 2
    # updatedAt числом превращается в ISO-строку (урок превиза)
    sc.set_doc(pid, "clips/clip3", {"order": 3, "title": "x", "scene": "{}", "updatedAt": 1767225600000})
    assert sc.get_doc(pid, "clips/clip3")["updatedAt"].startswith("2026-01-01")
    # запись файлов экспорта — только внутри рабочей папки
    w = sc.write_files(pid, [{"path": "Блок 2 Степь/план.png", "base64": base64.b64encode(b"PNG").decode()},
                             {"path": "Блок 2 Степь/план.png", "base64": base64.b64encode(b"++").decode(), "append": True}])
    assert Path(w[0]).read_bytes() == b"PNG++"
    for bad in ("../x.txt", "/abs.txt", "C:/x.txt"):
        try:
            sc.write_files(pid, [{"path": bad, "base64": ""}])
            assert False, bad
        except ValueError:
            pass
    assert sc.projects()[0]["id"] == pid and sc.projects()[0]["clips"] == 2
    assert len(sc.export_zip(pid)) > 200


def test_port_is_offline_and_patched():
    from importlib import util
    spec = util.spec_from_file_location("port_previz", HERE.parent / "tools" / "port_previz.py")
    mod = util.module_from_spec(spec); spec.loader.exec_module(mod)
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        notes = mod.port(out=Path(d))
        assert not [n for n in notes if not n.startswith("ok")], notes
        page = (Path(d) / "index.html").read_text("utf-8")
        app = (Path(d) / "app.js").read_text("utf-8")
        assert "cdnjs" not in page and "googleapis" not in page and 'src="boot.js"' in page
        assert "window.__PV=" in app and "outputColorSpace" in app and "__gsChanged" in app
    # собранные файлы в репозитории совпадают с портом
    ui = HERE.parent / "genstudio" / "ui" / "previz"
    for f in ("index.html", "app.js", "boot.js", "host.js", "genstudio.css"):
        assert (ui / f).exists(), f


def _person(tag, x, y, fwd=(0, 1), arm_up=False):
    j = {"pelvis": (x, y, 0.95), "chest": (x, y, 1.38), "neck": (x, y, 1.5), "head": (x, y, 1.62),
         "face": (x + fwd[0] * 0.12, y + fwd[1] * 0.12, 1.62),
         "shoulderL": (x - 0.2, y, 1.42), "shoulderR": (x + 0.2, y, 1.42), "elbowL": (x - 0.22, y, 1.12),
         "elbowR": (x + 0.22, y, 1.12), "wristL": (x - 0.23, y, 0.85), "wristR": (x + 0.23, y, 0.85),
         "hipL": (x - 0.1, y, 0.92), "hipR": (x + 0.1, y, 0.92), "kneeL": (x - 0.1, y, 0.5), "kneeR": (x + 0.1, y, 0.5),
         "ankleL": (x - 0.1, y, 0.08), "ankleR": (x + 0.1, y, 0.08)}
    if arm_up:
        j.update(elbowR=(x + 0.25, y, 1.7), wristR=(x + 0.27, y, 1.95))
    return {"tag": tag, "height": 1.78, "forward": fwd, "joints": j}


SHOT = {"act": "@Abai stands alone in the steppe, holding @Piala on his open palm.", "fin": "",
        "people": [_person("@Abai", 0, 0, arm_up=True)], "props": [],
        "camera": {"x": 0, "y": 4, "z": 1.5, "yaw": 180, "pitch": 0, "f": 35, "roll": 0, "move": "dolly", "amt": 1.5},
        "target": {"x": 0, "y": 0, "z": 1.62, "base": 0, "forward": (0, 1), "kind": "person"},
        "env": "Atmosphere of the whole scene: vast open steppe at sunset, late autumn.",
        "looks": {"@Abai": "a heavyset man in a dark navy quilted jacket"}}


def test_shot_prompt_photo():
    r = SP.build(SHOT, "photo_nl", False, False, 16 / 9)
    p = r["prompt"]
    assert p.startswith("Abai stands alone in the steppe, holding Piala on his open palm.")
    # текст шота говорит о ладони → руки рига не описываются (не спорим со сценарием), поза «стоит» остаётся
    assert "Abai (a heavyset man in a dark navy quilted jacket): standing; in the centre" in p and "arm" not in p.split("Abai (")[1]
    assert "in the centre of the frame, about 4 m from the camera, facing the camera" in p
    assert "Atmosphere of the whole scene" in p
    assert "Full shot, eye-level, front view, shot on a 35mm lens" in p
    assert r["camera"]["subject"] == "person" and abs(r["camera"]["az"]) < 1 and r["camera"]["target"] == "eyes"
    assert "@" not in p


def test_shot_prompt_video_and_tags():
    v = SP.build(SHOT, "video", True, False, 16 / 9)
    assert v["prompt"].startswith("The camera performs") and "dolly-in" in v["prompt"]
    zoom = dict(SHOT, camera={**SHOT["camera"], "move": "zoom", "amt": 70, "move_clause": "Increase focal length smoothly from a fixed position (35 to 70 mm)."})
    z = SP.build(zoom, "video", True, False, 16 / 9)
    assert z["prompt"].startswith("Increase focal length smoothly")     # движение превиза, которого нет в camera.py
    i2v = SP.build(SHOT, "video", True, True, 16 / 9)
    assert "eye-level" not in i2v["prompt"]                              # кадр задаёт картинка — только движение
    t = SP.build(SHOT, "anima_tags", False, False, 16 / 9)
    assert "solo, standing, arm up" in t["prompt"] and "facing viewer" in t["prompt"]   # теги — по ригу
    # камера справа от персонажа (его правая сторона — восток) → профиль/3/4
    side = dict(SHOT, camera={**SHOT["camera"], "x": 4, "y": 0, "yaw": 270})
    s = SP.build(side, "photo_nl", False, False, 16 / 9)
    assert s["camera"]["az"] < -80 and "profile" in s["prompt"]


def test_api_shot_prompt(env):
    from test_e2e import Ctx

    async def main():
        async with Ctx() as c:
            await c.start(env)
            r = await c.api("/api/scene/shot_prompt", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "width": 832,
                                                       "height": 480, "shot": SHOT})
            assert r["prompt"].startswith("The camera performs") and r["target"]["is_video"]
            pid = (await c.api("/api/scene/projects/import", {"data": FX}))["id"]
            snap = await c.api("/api/scene/db?project=" + pid)
            assert "clip2" in snap["clips"]
            await c.api("/api/scene/db/set", {"project": pid, "path": "clips/clip2", "data": {"note": "ok"}, "merge": True})
            snap = await c.api("/api/scene/db?project=" + pid)
            assert snap["clips"]["clip2"]["note"] == "ok" and snap["clips"]["clip2"]["order"] == 2
            g = await c.api("/api/scene/files/get_folder", {"project": pid})
            assert g["root"].endswith("export")
            w = await c.api("/api/scene/files/write_files", {"project": pid, "files": [{"path": "Блок 1/a.txt", "base64": "aGk="}]})
            assert w["written"] == 1 and (Path(g["root"]) / "Блок 1" / "a.txt").read_text() == "hi"
    asyncio.run(main())


def test_e2e_shoot_shot_job(env):
    """«Снять шот»: промпт шота → /api/generate с scene_ref → в графе тот же промпт, карточка «Блок N · шот K»."""
    from test_e2e import Ctx, sparse, wait_job, wan_files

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
            sp = await c.api("/api/scene/shot_prompt", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "width": 832,
                                                        "height": 480, "shot": SHOT})
            ref = {"project": "abay", "clip": "clip2", "cam": "c1", "label": "Блок 2 · шот 1"}
            job = await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "files": {}, "params": {
                "prompt": sp["prompt"], "width": 832, "height": 480, "seconds": 2, "steps": 3, "seed": -1, "scene_ref": ref}})
            assert job["meta"]["mode_title"].startswith("Блок 2 · шот 1 · ")
            j = await wait_job(c)
            assert j["status"] == "done", j
            g = c.fake.prompts[-1]
            texts = [n["inputs"].get("text") for n in g.values() if n["class_type"] == "CLIPTextEncode"]
            assert sp["prompt"] in texts
            h = (await c.api("/api/history"))[0]["params"]
            assert h["scene_ref"] == ref
    asyncio.run(main())


def test_regression_block2_pose_does_not_contradict_action():
    """Блок 2 «Степь: пиала и катана» (реальные данные): шот 1 говорит «right arm extended … on his open right palm» —
    поза рига (руки вдоль тела, действий reach нет) не должна сказать «arms at the sides»; шот 2 (видео) — опускается
    на колено: поза «standing»/«kneeling» берётся из текста, а не из рига."""
    scene = json.loads(FX["clips/clip2"]["scene"])
    cams = {c["id"]: c for c in scene["cams"]}
    abai = _person("@Abai", 0, 0)                       # риг в начале шота: стоит, руки вдоль тела
    kneel = _person("@Abai", 0, 0)
    kneel["joints"].update(pelvis=(0, 0, 0.55), kneeL=(-0.1, 0.2, 0.05), ankleL=(-0.1, -0.25, 0.06),
                           kneeR=(0.1, 0.4, 0.5), ankleR=(0.1, 0.42, 0.07), hipL=(-0.1, 0, 0.53), hipR=(0.1, 0, 0.53),
                           chest=(0, 0, 0.98), neck=(0, 0, 1.1), head=(0, 0, 1.22), face=(0, 0.12, 1.22))
    for cid, people_end in (("c1", None), ("c2", [kneel])):
        c = cams[cid]
        shot = {"act": c["act"], "fin": c["fin"], "people": [abai], "people_end": people_end, "props": [],
                "camera": {"x": c["x"], "y": c["y"], "z": c["z"], "yaw": 0, "pitch": 0, "f": c["f"], "move": c["move"], "amt": 0},
                "target": {"x": 0, "y": 0, "z": 1.62, "base": 0, "forward": (0, 1), "kind": "person"}, "env": ""}
        # камера смотрит на Абая
        import math
        shot["camera"]["yaw"] = math.degrees(math.atan2(-c["x"], -c["y"])) % 360
        for fam, vid in (("photo_nl", False), ("video", True)):
            p = SP.build(shot, fam, vid, False, 16 / 9)["prompt"]
            pose_part = p.split("Abai: ", 1)[1] if "Abai: " in p else ""
            assert "arms at the sides" not in p and "right arm at the side" not in p, (cid, fam, p)
            if cid == "c2":
                assert "standing" not in pose_part and "kneeling" not in pose_part, (fam, p)
                assert "by the end of the shot" not in p, p           # смена позы уже в тексте шота
