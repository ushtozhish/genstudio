"""Загрузчик: HEAD как у Hugging Face (302 + X-Linked-*), обрыв соединения и докачка через Range,
пауза/продолжение, проверка размера, общие файлы не качаются дважды; обновления через HEAD."""
import asyncio
import hashlib
import os

from aiohttp import web
from aiohttp.test_utils import TestServer

from genstudio.config import Config
from genstudio.downloader import Downloader
from genstudio.models import ModelManager
from genstudio.updater import Updater

DATA = os.urandom(3 * 1024 * 1024 + 12345)
ETAG = hashlib.sha256(DATA).hexdigest()


class RangeServer:
    def __init__(self):
        self.cut_first = True      # первый GET обрывается на середине
        self.slow = 0.0
        self.gets = []
        self.etag = ETAG
        self.data = DATA

    def app(self):
        app = web.Application()

        async def resolve_head(req):
            return web.Response(status=302, headers={
                "Location": "/cdn/file.bin", "X-Linked-Etag": f'"{self.etag}"', "X-Linked-Size": str(len(self.data)),
                "X-Repo-Commit": "c0ffee", "ETag": '"small-etag"'})

        async def resolve_get(req):
            raise web.HTTPFound("/cdn/file.bin")

        async def cdn(req):
            rng = req.headers.get("Range")
            self.gets.append(rng)
            start = 0
            if rng:
                start = int(rng.split("=")[1].split("-")[0])
                if start >= len(self.data):
                    return web.Response(status=416)
            body = self.data[start:]
            resp = web.StreamResponse(status=206 if rng else 200, headers={
                "Content-Length": str(len(body)), "Accept-Ranges": "bytes",
                **({"Content-Range": f"bytes {start}-{len(self.data) - 1}/{len(self.data)}"} if rng else {})})
            await resp.prepare(req)
            chunk = 256 * 1024
            sent = 0
            for i in range(0, len(body), chunk):
                if self.cut_first and len(self.gets) == 1 and sent > len(body) // 2:
                    req.transport.close()  # обрыв соединения
                    return resp
                await resp.write(body[i:i + chunk])
                sent += chunk
                if self.slow:
                    await asyncio.sleep(self.slow)
            await resp.write_eof()
            return resp

        async def cdn_head(req):
            return web.Response(headers={"Content-Length": str(len(self.data)), "ETag": f'"{self.etag}"'})

        app.router.add_route("HEAD", "/repo/resolve/main/file.bin", resolve_head)
        app.router.add_get("/repo/resolve/main/file.bin", resolve_get, allow_head=False)
        app.router.add_route("HEAD", "/cdn/file.bin", cdn_head)
        app.router.add_get("/cdn/file.bin", cdn, allow_head=False)
        return app


def make_mm(env, base):
    cfg = Config()
    cfg.set("models_dir", str(env / "models"))
    mm = ModelManager(cfg)
    url = f"{base}/repo/resolve/main/file.bin"
    mm._catalog = {"version": 1, "updated": "2026-11-28",
                   "files": {"f1": {"url": url, "dir": "vae", "filename": "file.bin", "size_gb": len(DATA) / 1024 ** 3},
                             "f2": {"url": None, "repo_url": "https://example.com", "dir": "loras", "filename": "manual.safetensors"}},
                   "models": [{"id": "m1", "name": "M1", "variants": [{"id": "v", "files": ["f1"]}]},
                              {"id": "m2", "name": "M2", "variants": [{"id": "v", "files": ["f1"]}]}]}
    mm.ensure_dirs()
    return cfg, mm


async def wait_for(pred, timeout=20):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if pred():
            return True
        await asyncio.sleep(0.05)
    return False


def test_download_resume_and_dedupe(env):
    async def main():
        rs = RangeServer()
        srv = TestServer(rs.app())
        await srv.start_server()
        base = str(srv.make_url("")).rstrip("/")
        cfg, mm = make_mm(env, base)
        dl = Downloader(cfg, mm)
        import genstudio.downloader as d
        d.MAX_RETRIES = 6
        await dl.start()
        try:
            r = dl.add(["f1", "f1", "f2"])
            assert r["added"] == ["f1"] and r["manual"] == ["f2"] and "f1" in r["skipped"]
            # общий файл второй модели уже в очереди — не добавляется
            assert dl.add(mm.variant_files("m2", "v"))["added"] == []
            ok = await wait_for(lambda: dl.items["f1"].status in ("done", "error"), 40)
            assert ok, dl.items["f1"].as_dict()
            it = dl.items["f1"]
            assert it.status == "done", it.error
            dest = env / "models" / "vae" / "file.bin"
            assert dest.read_bytes() == DATA
            assert not dest.with_name("file.bin.part").exists()
            assert len(rs.gets) >= 2 and rs.gets[0] is None and rs.gets[1].startswith("bytes=")  # докачка Range
            rec = cfg.get("installed")["f1"]
            assert rec["etag"] == ETAG and rec["commit"] == "c0ffee" and rec["size"] == len(DATA)
            assert mm.variant_installed("m1", "v") and mm.variant_installed("m2", "v")
            assert dl.add(["f1"])["added"] == []  # уже установлен
            assert (env / "models" / "genstudio_library.json").exists()
        finally:
            await dl.stop()
            await srv.close()
    asyncio.run(main())


def test_pause_resume(env):
    async def main():
        rs = RangeServer()
        rs.cut_first = False
        rs.slow = 0.05
        srv = TestServer(rs.app())
        await srv.start_server()
        base = str(srv.make_url("")).rstrip("/")
        cfg, mm = make_mm(env, base)
        dl = Downloader(cfg, mm)
        await dl.start()
        try:
            dl.add(["f1"])
            assert await wait_for(lambda: dl.items["f1"].done > 512 * 1024)
            dl.pause("f1")
            await asyncio.sleep(0.3)
            it = dl.items["f1"]
            assert it.status == "paused"
            part = env / "models" / "vae" / "file.bin.part"
            assert part.exists() and 0 < part.stat().st_size < len(DATA)
            assert cfg.get("paused") == ["f1"] and cfg.get("download_queue") == ["f1"]
            st = dl.status()
            assert st["items"][0]["status"] == "paused"
            rs.slow = 0
            dl.resume("f1")
            assert await wait_for(lambda: it.status == "done", 30), it.as_dict()
            assert (env / "models" / "vae" / "file.bin").read_bytes() == DATA
            assert any(g and g.startswith("bytes=") for g in rs.gets)
            assert cfg.get("download_queue") == []
        finally:
            await dl.stop()
            await srv.close()
    asyncio.run(main())


def test_size_mismatch_redownloads(env):
    async def main():
        rs = RangeServer()
        rs.cut_first = False
        srv = TestServer(rs.app())
        await srv.start_server()
        base = str(srv.make_url("")).rstrip("/")
        cfg, mm = make_mm(env, base)
        part = env / "models" / "vae" / "file.bin.part"
        part.write_bytes(os.urandom(len(DATA) + 100))  # битый .part больше ожидаемого
        dl = Downloader(cfg, mm)
        await dl.start()
        try:
            dl.add(["f1"])
            assert await wait_for(lambda: dl.items["f1"].status in ("done", "error"))
            assert dl.items["f1"].status == "done"
            assert (env / "models" / "vae" / "file.bin").read_bytes() == DATA
        finally:
            await dl.stop()
            await srv.close()
    asyncio.run(main())


def test_update_check(env):
    async def main():
        rs = RangeServer()
        srv = TestServer(rs.app())
        await srv.start_server()
        base = str(srv.make_url("")).rstrip("/")
        cfg, mm = make_mm(env, base)
        dest = env / "models" / "vae" / "file.bin"
        dest.write_bytes(DATA)
        mm.mark_installed("f1", dest, "download", {"etag": ETAG, "size": len(DATA)})
        # GitHub latest + версия движка
        gh = web.Application()
        gh.router.add_get("/latest", lambda r: web.json_response({"tag_name": "v0.47.0", "html_url": "https://x"}))
        ghs = TestServer(gh)
        await ghs.start_server()
        comfy = env / "install" / "engine" / "ComfyUI"
        comfy.mkdir(parents=True)
        (comfy / "comfyui_version.py").write_text('__version__ = "0.46.0"\n')
        up = Updater(cfg, mm)
        up.github_url = str(ghs.make_url("/latest"))
        try:
            st = await up.check_all()
            assert st["files"] == {}
            assert st["engine"]["available"] is True and st["engine"]["latest"] == "v0.47.0"
            rs.etag = "new-etag-123"
            st = await up.check_all()
            assert "f1" in st["files"] and "ETag" in st["files"]["f1"]["reason"]
            # импортированный файл без etag того же размера — запоминаем базовую версию, обновления нет
            cfg.mutate(lambda d: d["installed"]["f1"].pop("etag"))
            st = await up.check_all()
            assert st["files"] == {} and cfg.get("installed")["f1"]["etag"] == "new-etag-123"
        finally:
            await srv.close()
            await ghs.close()
    asyncio.run(main())
