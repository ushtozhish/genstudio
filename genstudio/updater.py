"""Проверка обновлений: файлы моделей (HEAD на resolve-URL), движок ComfyUI (GitHub releases), каталог."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import aiohttp

from . import netutil, paths
from .config import Config
from .models import ModelManager

log = logging.getLogger("genstudio.updater")
GITHUB_LATEST = "https://api.github.com/repos/Comfy-Org/ComfyUI/releases/latest"
CHECK_INTERVAL = 24 * 3600
CREATE_NO_WINDOW = 0x08000000


def compare_file(stored: dict, remote: dict) -> tuple[bool, str]:
    """(есть обновление?, причина). stored — запись installed, remote — netutil.remote_meta."""
    se, re_ = stored.get("etag"), remote.get("etag")
    ss, rs = stored.get("size"), remote.get("size")
    if se and re_:
        if se != re_:
            return True, "изменился ETag файла"
        return False, ""
    if ss and rs and int(ss) != int(rs):
        return True, "изменился размер файла"
    sc, rc = stored.get("commit"), remote.get("commit")
    if not se and not ss and sc and rc and sc != rc:
        return True, "новый коммит репозитория"
    return False, ""


def parse_version(v: str | None) -> tuple[int, ...]:
    if not v:
        return ()
    nums = re.findall(r"\d+", v.split("-")[0])
    return tuple(int(n) for n in nums[:4])


def engine_installed_version(comfy_dir: Path | None = None) -> str | None:
    d = comfy_dir or paths.comfy_dir()
    f = d / "comfyui_version.py"
    try:
        m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)", f.read_text("utf-8"))
        return m.group(1) if m else None
    except OSError:
        return None


class Updater:
    def __init__(self, cfg: Config, mm: ModelManager, on_change=None):
        self.cfg = cfg
        self.mm = mm
        self.on_change = on_change or (lambda: None)
        self.checking = False
        self.engine_update: dict[str, Any] = {"running": False, "log": "", "rc": None, "kind": ""}
        self.github_url = GITHUB_LATEST
        self._task: asyncio.Task | None = None

    def state(self) -> dict:
        u = self.cfg.get("updates") or {}
        return {"files": u.get("files", {}), "engine": u.get("engine", {}), "last_check": u.get("last_check", 0),
                "catalog": u.get("catalog", {}), "checking": self.checking,
                "engine_update": {k: self.engine_update.get(k) for k in ("running", "rc", "kind")},
                "engine_version": engine_installed_version()}

    async def loop(self, session_factory) -> None:
        """Проверка при запуске и раз в 24 ч."""
        await asyncio.sleep(5)
        while True:
            last = (self.cfg.get("updates") or {}).get("last_check", 0)
            if time.time() - last >= CHECK_INTERVAL - 60:
                try:
                    await self.check_all(session_factory())
                except Exception:  # noqa: BLE001
                    log.exception("проверка обновлений")
            await asyncio.sleep(3600)

    async def check_all(self, session: aiohttp.ClientSession | None = None) -> dict:
        if self.checking:
            return self.state()
        self.checking = True
        self.on_change()
        own = session is None
        if own:
            session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60), trust_env=True)
        try:
            files = await self.check_files(session)
            engine = await self.check_engine(session)
            catalog = await self.check_catalog(session)
            def fn(d):
                u = d.setdefault("updates", {})
                u["files"] = files
                if engine:
                    u["engine"] = engine
                if catalog:
                    u["catalog"] = catalog
                u["last_check"] = time.time()
            self.cfg.mutate(fn)
        finally:
            self.checking = False
            if own:
                await session.close()
            self.on_change()
        return self.state()

    async def head_meta(self, session: aiohttp.ClientSession, url: str) -> dict:
        token = self.cfg.get("hf_token") or ""
        async with session.head(url, headers=netutil.headers_for(url, token), allow_redirects=False) as r:
            meta = netutil.remote_meta(r.headers, r.status)
            status = r.status
        if status in (301, 302, 303, 307, 308) and (meta.get("size") is None or meta.get("etag") is None):
            async with session.head(url, headers=netutil.headers_for(url, token), allow_redirects=True) as r2:
                m2 = netutil.remote_meta(r2.headers, r2.status)
                status = r2.status
                for k, v in m2.items():
                    if meta.get(k) is None:
                        meta[k] = v
        meta["status"] = status
        return meta

    async def check_files(self, session) -> dict:
        res: dict[str, dict] = {}
        files = self.mm.files()
        installed = self.cfg.get("installed") or {}
        sem = asyncio.Semaphore(4)

        async def one(fid, rec):
            url = (files.get(fid) or {}).get("url")
            if not url:
                return
            async with sem:
                try:
                    meta = await self.head_meta(session, url)
                except Exception as e:  # noqa: BLE001
                    log.info("HEAD %s: %s", url, e)
                    return
            if meta["status"] >= 400:
                return
            stored = dict(rec)
            if not stored.get("size"):
                try:
                    stored["size"] = Path(rec["path"]).stat().st_size
                except OSError:
                    pass
            upd, why = compare_file(stored, meta)
            if upd:
                res[fid] = {"reason": why, "remote": {k: meta.get(k) for k in ("etag", "commit", "size")}}
            elif not rec.get("etag") and meta.get("etag"):
                # импортированный файл того же размера — запоминаем базовую версию
                def fn(d, fid=fid, meta=meta):
                    r = d.get("installed", {}).get(fid)
                    if r is not None:
                        r["etag"] = meta.get("etag")
                        r["commit"] = meta.get("commit")
                self.cfg.mutate(fn)

        await asyncio.gather(*(one(f, r) for f, r in installed.items()))
        return res

    async def check_engine(self, session) -> dict | None:
        try:
            async with session.get(self.github_url, headers={"User-Agent": netutil.USER_AGENT,
                                                             "Accept": "application/vnd.github+json"}) as r:
                if r.status != 200:
                    return None
                data = await r.json(content_type=None)
        except Exception as e:  # noqa: BLE001
            log.info("GitHub: %s", e)
            return None
        tag = data.get("tag_name") or ""
        cur = engine_installed_version()
        available = bool(cur and parse_version(tag) > parse_version(cur))
        return {"latest": tag, "current": cur, "available": available, "url": data.get("html_url"),
                "published": data.get("published_at")}

    async def check_catalog(self, session) -> dict | None:
        url = self.cfg.get("catalog_url") or ""
        if not url:
            return None
        try:
            async with session.get(url, headers={"User-Agent": netutil.USER_AGENT}) as r:
                if r.status != 200:
                    return {"error": f"HTTP {r.status}"}
                data = json.loads(await r.text())
        except Exception as e:  # noqa: BLE001
            return {"error": str(e)}
        if not isinstance(data, dict) or not data.get("models"):
            return {"error": "неверный формат каталога"}
        cur = self.mm.catalog()
        newer = str(data.get("updated", "")) > str(cur.get("updated", ""))
        tmp = paths.remote_catalog_cache().with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        os.replace(tmp, paths.remote_catalog_cache())
        self.mm.catalog(reload=True)
        return {"updated": data.get("updated"), "applied": newer}

    # ---------- переустановка движка под другую видеокарту ----------
    def run_engine_reinstall(self, engine, flavor: str = "auto", on_done=None) -> dict:
        """Запускает <install>\\tools\\engine_setup.ps1 (своё окно с прогрессом), который ждёт выхода
        приложения (-WaitPid), ставит движок и перезапускает GenStudio (-Relaunch). Приложение после
        успешного запуска должно завершиться само."""
        script = paths.install_dir() / "tools" / "engine_setup.ps1"
        if not script.exists():
            return {"ok": False, "error": f"Не найден {script}"}
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
               "-Action", "Install", "-InstallDir", str(paths.install_dir()), "-Flavor", flavor or "auto",
               "-Gui", "-WaitPid", str(os.getpid()), "-Relaunch"]
        kw: dict[str, Any] = {"cwd": str(script.parent), "stdin": subprocess.DEVNULL,
                              "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
        if os.name == "nt":
            kw["creationflags"] = CREATE_NO_WINDOW | 0x00000200 | 0x01000000  # NEW_PROCESS_GROUP | BREAKAWAY_FROM_JOB
        try:
            subprocess.Popen(cmd, **kw)
        except OSError:
            if os.name == "nt":
                kw["creationflags"] = CREATE_NO_WINDOW | 0x00000200
                subprocess.Popen(cmd, **kw)
            else:
                raise
        return {"ok": True, "cmd": cmd}

    # ---------- обновление движка ----------
    def run_engine_update(self, engine, on_done=None) -> bool:
        """Останавливает движок, запускает update\\update_comfyui.bat скрыто, пишет лог, перезапускает."""
        if self.engine_update["running"]:
            return False
        bat = paths.update_bat()
        if not bat.exists():
            self.engine_update.update({"running": False, "rc": -1, "log": f"Не найден {bat}\n", "kind": "update"})
            return False
        cmd = ["cmd.exe", "/c", str(bat), "nopause"] if os.name == "nt" else ["sh", str(bat)]
        return self._run_hidden(engine, cmd, bat.parent, "engine_update.log", "update", on_done)

    def _run_hidden(self, engine, cmd, cwd, logname, kind, on_done) -> bool:
        self.engine_update.update({"running": True, "rc": None, "log": "", "kind": kind})
        self.on_change()

        def work():
            logf = paths.logs_dir() / logname
            try:
                engine.stop()
                kw: dict[str, Any] = {"cwd": str(cwd), "stdout": subprocess.PIPE,
                                      "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
                if os.name == "nt":
                    kw["creationflags"] = CREATE_NO_WINDOW
                p = subprocess.Popen(cmd, **kw)
                with open(logf, "wb") as lf:
                    assert p.stdout
                    for line in p.stdout:
                        lf.write(line)
                        txt = self.engine_update["log"] + line.decode("utf-8", "replace")
                        self.engine_update["log"] = txt[-200_000:]
                        self.on_change()
                self.engine_update["rc"] = p.wait()
            except Exception as e:  # noqa: BLE001
                self.engine_update["log"] += f"\nОшибка: {e}\n"
                self.engine_update["rc"] = -1
            finally:
                self.engine_update["running"] = False
                cur = engine_installed_version()
                def fn(d):
                    e = d.setdefault("updates", {}).setdefault("engine", {})
                    e["current"] = cur
                    e["available"] = bool(cur and parse_version(e.get("latest")) > parse_version(cur))
                self.cfg.mutate(fn)
                engine.start()
                self.on_change()
                if on_done:
                    on_done()

        threading.Thread(target=work, daemon=True).start()
        return True
