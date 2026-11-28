"""LoRA с Civitai: сопоставление базовых моделей, разбор ответа API, скачивание без HEAD с ключом в ?token=,
401 → понятная ошибка, описание рядом с файлом и подхват в списке LoRA, восстановление очереди после перезапуска."""
import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestServer

from genstudio import civitai
from genstudio.downloader import Downloader
from tests.test_downloader import make_mm, wait_for

ENUMS = ["SD 1.5", "SDXL 1.0", "Pony", "Illustrious", "Flux.1 D", "Flux.1 Krea", "Flux.2 D", "Flux.2 Klein 4B",
         "Flux.2 Klein 9B", "Wan Video 2.2 TI2V-5B", "Wan Video 2.2 T2V-A14B", "Wan Video 2.2 I2V-A14B",
         "Wan Video 14B t2v", "LTXV 2", "LTX 2.3", "Hunyuan Video", "Hunyuan Video 1.5", "Qwen", "Qwen Image Edit", "Other"]


def test_match_bases():
    assert civitai.match_bases("wan22_ti2v_5b", ENUMS) == ["Wan Video 2.2 TI2V-5B"]
    assert set(civitai.match_bases("wan22_14b", ENUMS)) == {"Wan Video 2.2 T2V-A14B", "Wan Video 2.2 I2V-A14B"}
    assert civitai.match_bases("flux2_klein_4b", ENUMS) == ["Flux.2 Klein 4B"]
    assert civitai.match_bases("flux2_dev", ENUMS) == ["Flux.2 D"]
    assert set(civitai.match_bases("flux1_dev", ENUMS)) == {"Flux.1 D", "Flux.1 Krea"}
    assert civitai.match_bases("qwen_image", ENUMS) == ["Qwen"]
    assert civitai.match_bases("hunyuan15", ENUMS) == ["Hunyuan Video 1.5"]
    assert set(civitai.match_bases("sdxl", ENUMS)) == {"SDXL 1.0", "Pony", "Illustrious"}
    assert civitai.match_bases("hunyuan_image3", ENUMS) == []


ITEM = {"id": 11, "name": "Film look", "nsfw": False, "creator": {"username": "bob"},
        "stats": {"downloadCount": 1234, "thumbsUpCount": 50},
        "modelVersions": [
            {"id": 101, "name": "v2", "baseModel": "Wan Video 2.2 TI2V-5B", "trainedWords": ["filmlook", " "],
             "files": [{"name": "film_v2.safetensors", "type": "Model", "primary": True, "sizeKB": 1024.0,
                        "downloadUrl": "https://civitai.com/api/download/models/101", "hashes": {"SHA256": "AB"}},
                       {"name": "train.zip", "type": "Training Data", "sizeKB": 99}],
             "images": [{"url": "https://image.civitai.com/x.jpeg", "nsfwLevel": 1, "type": "image"}]},
            {"id": 100, "name": "sdxl", "baseModel": "SDXL 1.0", "files": [{"name": "f.safetensors", "type": "Model"}]}]}


def test_simplify_filters_versions_and_files():
    r = civitai.simplify(ITEM, ["Wan Video 2.2 TI2V-5B"])
    assert r and len(r["versions"]) == 1
    v = r["versions"][0]
    assert v["file"] == "film_v2.safetensors" and v["trained_words"] == ["filmlook"] and v["sha256"] == "ab"
    assert r["page"].endswith("/models/11") and v["images"][0]["nsfw"] is False
    assert civitai.simplify(ITEM, ["Flux.2 D"]) is None


DATA = b"L" * (2 * 1024 * 1024 + 7)


def test_custom_download_flow(env):
    async def main():
        seen = {"head": 0, "tokens": []}

        async def dl_get(req):
            seen["tokens"].append(req.query.get("token"))
            if req.match_info["vid"] == "403":
                return web.json_response({"error": "Unauthorized"}, status=401)
            raise web.HTTPFound("/cdn/lora.bin")

        async def any_head(req):
            seen["head"] += 1
            return web.Response(status=405)

        async def cdn(req):
            assert "Authorization" not in req.headers
            return web.Response(body=DATA, headers={"Content-Type": "application/octet-stream"})

        app = web.Application()
        app.router.add_get("/api/download/models/{vid}", dl_get, allow_head=False)
        app.router.add_route("HEAD", "/api/download/models/{vid}", any_head)
        app.router.add_get("/cdn/lora.bin", cdn)
        srv = TestServer(app)
        await srv.start_server()
        base = str(srv.make_url("")).rstrip("/")
        cfg, mm = make_mm(env, base)
        cfg.set("civitai_token", "SECRET")
        dl = Downloader(cfg, mm)
        done = []
        dl.on_custom_done = lambda it: (civitai.write_sidecar(it.dest, dict(it.info, file=it.dest.name)), done.append(it.file_id))
        # ключ передаётся параметром только для civitai.com; для теста подменяем проверку хоста
        dl._auth_url = lambda url: url + ("&" if "?" in url else "?") + "token=SECRET"
        await dl.start()
        try:
            dest = env / "models" / "loras" / "civitai" / "film_v2.safetensors"
            info = {"name": "Film look", "trained_words": ["filmlook"], "for_model": "wan22_ti2v_5b", "base": "Wan Video 2.2 TI2V-5B"}
            r = dl.add_custom("civitai:101", f"{base}/api/download/models/101", dest, "LoRA: Film look", 1024 * 1024, info)
            assert r["added"] == ["civitai:101"]
            assert await wait_for(lambda: dl.items["civitai:101"].status in ("done", "error"), 20)
            it = dl.items["civitai:101"]
            assert it.status == "done", it.error
            assert dest.read_bytes() == DATA and seen["head"] == 0 and seen["tokens"][0] == "SECRET"
            assert done == ["civitai:101"]
            loras = mm.list_loras()
            lo = next(x for x in loras if x["name"] == "film_v2")
            assert lo["trained_words"] == ["filmlook"] and lo["for_model"] == "wan22_ti2v_5b"
            assert "civitai:101" not in (cfg.get("installed") or {})
            # 401 → понятное сообщение про ключ
            dest2 = env / "models" / "loras" / "civitai" / "locked.safetensors"
            dl.add_custom("civitai:403", f"{base}/api/download/models/403", dest2, "LoRA: locked", None, {})
            assert await wait_for(lambda: dl.items["civitai:403"].status in ("done", "error"), 20)
            assert "не принял ключ" in dl.items["civitai:403"].error and "Unauthorized" in dl.items["civitai:403"].error
            cfg.set("civitai_token", "")
            dl.resume("civitai:403")
            assert await wait_for(lambda: dl.items["civitai:403"].status in ("done", "error") and dl.items["civitai:403"].error, 20)
            assert "Security & Apps" in dl.items["civitai:403"].error
            # повторно — файл уже есть
            assert dl.add_custom("civitai:101", "x", dest, "t", None, {}).get("exists")
        finally:
            await dl.stop()
            await srv.close()
    asyncio.run(main())


def test_custom_queue_survives_restart(env):
    async def main():
        cfg, mm = make_mm(env, "http://127.0.0.1:9")
        dl = Downloader(cfg, mm)
        dest = env / "models" / "loras" / "civitai" / "a.safetensors"
        dl.add_custom("civitai:7", "http://127.0.0.1:9/x", dest, "LoRA: A", 10, {"name": "A"}, paused=True)
        assert "civitai:7" in cfg.get("download_queue") and "civitai:7" in cfg.get("custom_downloads")
        dl2 = Downloader(cfg, mm)
        await dl2.start()
        try:
            assert "civitai:7" in dl2.items and dl2.items["civitai:7"].custom and dl2.items["civitai:7"].status == "paused"
        finally:
            await dl2.stop()
    asyncio.run(main())


def test_early_access_versions_sorted_last():
    it = {"id": 1, "name": "x", "modelVersions": [
        {"id": 2, "name": "new", "baseModel": "Krea 2", "availability": "EarlyAccess", "earlyAccessEndsAt": "2099-01-01T00:00:00.000Z",
         "files": [{"name": "a.safetensors", "type": "Model"}]},
        {"id": 3, "name": "old", "baseModel": "Krea 2", "availability": "Public", "files": [{"name": "b.safetensors", "type": "Model"}]}]}
    r = civitai.simplify(it, ["Krea 2"])
    assert [v["name"] for v in r["versions"]] == ["old", "new"] and r["versions"][1]["early_access"]
