"""Перетаскивание результатов: карточка «Задач» → зона примера/кадра. Сервер выдаёт токен «out:…», движок читает
файл прямо из папки результатов (LoadImage «… [output]») — без копирования в inputs и без /upload/image.
Плюс структура CF_HDROP для «Копировать файл»."""
import asyncio
import struct

from genstudio import clipboard, paths
from test_e2e import Ctx, sparse, wait_job, wan_files


def test_hdrop_structure():
    files = [r"C:\Users\Аня\Pictures\gs_00001_.png", r"D:\out\видео 2.mp4"]
    data = clipboard.build_hdrop(files)
    p_files, x, y, f_nc, f_wide = struct.unpack("<IiiII", data[:20])
    assert (p_files, x, y, f_nc, f_wide) == (20, 0, 0, 0, 1)                 # DROPFILES: смещение 20, UTF-16
    assert data[20:].decode("utf-16-le") == files[0] + "\0" + files[1] + "\0\0"   # пути через \0 + двойной \0
    assert data.endswith(b"\0\0\0\0") and len(data) % 2 == 0
    assert clipboard.parse_hdrop(data) == files
    try:
        clipboard.build_hdrop([])
        assert False
    except ValueError:
        pass


def test_output_tokens(tmp_path):
    out = tmp_path / "out"
    (out / "2026-11").mkdir(parents=True)
    f = out / "2026-11" / "a.png"
    f.write_bytes(b"x")
    t = paths.output_token(f, out)
    assert t == "out:2026-11/a.png" and paths.output_rel(t) == "2026-11/a.png"
    assert paths.resolve_input(t, out) == out / "2026-11" / "a.png"
    assert paths.output_token(tmp_path / "elsewhere.png", out) is None
    for bad in ("out:../x.png", "out:/etc/passwd", "out:C:/x.png", "out:", "abc.png"):
        assert paths.output_rel(bad) is None


def test_drop_output_into_reference_without_upload(env, monkeypatch):
    monkeypatch.setenv("GENSTUDIO_COMFY_SHARED_OUTPUT", "1")   # фейковый ComfyUI пишет в ту же папку output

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
            await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2i", "params": {
                "prompt": "кадр", "width": 832, "height": 480, "photo": True, "steps": 2, "seed": 1}})
            assert (await wait_job(c))["status"] == "done"
            o = (await c.api("/api/history"))[0]["outputs"][0]
            # «перетащили» карточку на зону «Стартовый кадр»
            r = await c.api("/api/input/from_output", {"path": o["path"]})
            assert r["token"].startswith("out:") and r["kind"] == "image" and r["name"] == o["name"]
            async with c.http.get(c.base + "/api/input/" + r["token"]) as resp:
                assert resp.status == 200 and resp.content_type == "image/png"     # превью в зоне
            async with c.http.get(c.base + "/api/input/out:../secret.png") as resp:
                assert resp.status == 404
            st, bad = await c.post("/api/input/from_output", {"path": str(env / "nope.png")})
            assert st == 400
            before_inputs = set(paths.inputs_dir().iterdir())
            before_uploads = set(c.fake.in_dir.iterdir())
            await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "i2v", "params": {
                "prompt": "оживить", "width": 832, "height": 480, "seconds": 1, "steps": 2, "seed": 2},
                "files": {"start_image": r["token"]}})
            j = await wait_job(c)
            assert j["status"] == "done", j
            g = c.fake.prompts[-1]
            loads = [n["inputs"]["image"] for n in g.values() if n["class_type"] == "LoadImage"]
            assert loads == [paths.output_rel(r["token"]) + " [output]"], loads   # файл из папки output как есть
            assert set(c.fake.in_dir.iterdir()) == before_uploads                 # ничего не загружено в движок
            assert set(paths.inputs_dir().iterdir()) == before_inputs             # и не скопировано в inputs
            h = (await c.api("/api/history"))[0]
            assert h["files"]["start_image"] == r["token"]                       # «Повторить» возьмёт тот же файл
            # внешний движок с другой папкой output — файл передаётся загрузкой (но не копируется в inputs)
            monkeypatch.delenv("GENSTUDIO_COMFY_SHARED_OUTPUT")
            await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "i2v", "params": {
                "prompt": "оживить", "width": 832, "height": 480, "seconds": 1, "steps": 2, "seed": 3},
                "files": {"start_image": r["token"]}})
            assert (await wait_job(c))["status"] == "done"
            g = c.fake.prompts[-1]
            assert [n["inputs"]["image"] for n in g.values() if n["class_type"] == "LoadImage"] == ["gs_" + o["name"]]
            # «Копировать файл» вне Windows — понятная ошибка, не падение
            st, cp = await c.post("/api/clipboard/files", {"paths": [o["path"]]})
            assert (st == 200) or ("Windows" in cp["error"] or "скопировать" in cp["error"])
            st, nd = await c.post("/api/native/drag", {"path": o["path"]})
            assert st == 400 and "окне приложения" in nd["error"]
    asyncio.run(main())
