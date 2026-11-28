"""Загрузчик моделей: очередь, докачка (Range), .part, пауза/продолжить, скорость/ETA, проверка размера."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import aiohttp

from . import hardware, netutil
from .config import Config
from .models import ModelManager, file_size_bytes

log = logging.getLogger("genstudio.downloader")
CHUNK = 1024 * 1024
MAX_RETRIES = 6


class Item:
    def __init__(self, file_id: str, url: str, dest: Path, expected: int | None, title: str):
        self.file_id = file_id
        self.url = url
        self.dest = dest
        self.part = dest.with_name(dest.name + ".part")
        self.expected = expected
        self.title = title
        self.total = expected
        self.done = self.part.stat().st_size if self.part.exists() else 0
        self.status = "queued"   # queued|downloading|paused|done|error
        self.error = ""
        self.speed = 0.0
        self.eta: float | None = None
        self.meta: dict[str, Any] = {}
        self.custom = False
        self.info: dict[str, Any] = {}
        self.task: asyncio.Task | None = None
        self.retries = 0

    def as_dict(self) -> dict:
        return {"file_id": self.file_id, "title": self.title, "status": self.status, "done": self.done,
                "total": self.total, "speed": round(self.speed), "eta": self.eta, "error": self.error,
                "dest": str(self.dest),
                "percent": round(100 * self.done / self.total, 1) if self.total else None}


class Downloader:
    def __init__(self, cfg: Config, mm: ModelManager, on_change: Callable[[], None] | None = None,
                 concurrency: int = 1):
        self.cfg = cfg
        self.mm = mm
        self.on_change = on_change or (lambda: None)
        self.items: dict[str, Item] = {}
        self.order: list[str] = []
        self.concurrency = concurrency
        self.session: aiohttp.ClientSession | None = None
        self._wake = asyncio.Event()
        self._runner: asyncio.Task | None = None
        self.on_installed: Callable[[str], None] | None = None
        self.on_custom_done: Callable[[Item], None] | None = None

    # ---------- жизненный цикл ----------
    async def start(self) -> None:
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=120)
        self.session = aiohttp.ClientSession(timeout=timeout, trust_env=True)
        self._runner = asyncio.create_task(self._run())
        paused = set(self.cfg.get("paused") or [])
        queue = [f for f in (self.cfg.get("download_queue") or []) if not self.mm.is_installed(f)]
        custom = self.cfg.get("custom_downloads") or {}
        cat_q = [f for f in queue if f not in custom]
        if cat_q:
            self.add(cat_q, paused=paused)
        for fid, c in custom.items():
            if fid in queue:
                self.add_custom(fid, c["url"], Path(c["dest"]), c.get("title") or fid, c.get("approx"),
                                c.get("info") or {}, paused=fid in paused)

    async def stop(self) -> None:
        for it in self.items.values():
            if it.task and not it.task.done():
                it.task.cancel()
        if self._runner:
            self._runner.cancel()
        await asyncio.sleep(0)
        if self.session:
            await self.session.close()

    def _persist(self) -> None:
        q = [f for f in self.order if self.items[f].status in ("queued", "downloading", "paused", "error")]
        p = [f for f in q if self.items[f].status == "paused"]
        custom = {f: {"url": self.items[f].url, "dest": str(self.items[f].dest), "title": self.items[f].title,
                      "approx": self.items[f].total, "info": self.items[f].info}
                  for f in q if self.items[f].custom}
        self.cfg.update({"download_queue": q, "paused": p, "custom_downloads": custom})

    def add_custom(self, fid: str, url: str, dest: Path, title: str, approx_size: int | None,
                   info: dict | None = None, paused: bool = False) -> dict:
        """Загрузка не из каталога (LoRA с Civitai): точный размер берётся из ответа сервера."""
        if dest.exists():
            return {"added": [], "skipped": [fid], "exists": True}
        if fid in self.items and self.items[fid].status in ("queued", "downloading"):
            return {"added": [], "skipped": [fid]}
        dest.parent.mkdir(parents=True, exist_ok=True)
        it = Item(fid, url, dest, None, title)
        it.total = approx_size
        it.custom = True
        it.info = info or {}
        it.status = "paused" if paused else "queued"
        self.items[fid] = it
        if fid not in self.order:
            self.order.append(fid)
        self._persist()
        self._wake.set()
        self._changed()
        return {"added": [fid], "skipped": []}

    def _token_for(self, url: str) -> str:
        host = (urlparse(url).hostname or "").lower()
        if host == "civitai.com" or host.endswith(".civitai.com"):
            return ""
        return self.cfg.get("hf_token") or ""

    def _headers_for(self, url: str) -> dict:
        return netutil.headers_for(url, self._token_for(url))

    def _auth_url(self, url: str) -> str:
        """Ключ Civitai — параметром ?token= (так рекомендует Civitai): заголовок Authorization
        мог бы уйти при перенаправлении на хранилище файлов и сломать подписанную ссылку."""
        host = (urlparse(url).hostname or "").lower()
        tok = (self.cfg.get("civitai_token") or "").strip()
        if tok and (host == "civitai.com" or host.endswith(".civitai.com")) and "token=" not in url:
            return url + ("&" if "?" in url else "?") + "token=" + tok
        return url

    def _changed(self) -> None:
        try:
            self.on_change()
        except Exception:  # noqa: BLE001
            pass

    # ---------- API ----------
    def add(self, file_ids: list[str], paused: set[str] | None = None, force: bool = False) -> dict:
        added, skipped, manual = [], [], []
        files = self.mm.files()
        for fid in file_ids:
            f = files.get(fid)
            if not f:
                skipped.append(fid)
                continue
            if self.mm.is_installed(fid) and not force:
                skipped.append(fid)
                continue
            if fid in self.items and self.items[fid].status in ("queued", "downloading"):
                skipped.append(fid)  # общий файл уже в очереди — не качаем повторно
                continue
            url = f.get("url")
            if not url:
                manual.append(fid)
                continue
            dest = self.mm.target_path(fid)
            if dest is None:
                skipped.append(fid)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            it = Item(fid, url, dest, file_size_bytes(f) if f.get("size") else None,
                      f.get("title") or Path(f["filename"]).name)
            if it.total is None:
                it.total = file_size_bytes(f)
            it.status = "paused" if paused and fid in paused else "queued"
            self.items[fid] = it
            if fid not in self.order:
                self.order.append(fid)
            added.append(fid)
        self._persist()
        self._wake.set()
        self._changed()
        return {"added": added, "skipped": skipped, "manual": manual}

    def pause(self, fid: str | None = None) -> None:
        for it in self._sel(fid):
            if it.status in ("queued", "downloading", "error"):
                if it.task and not it.task.done():
                    it.task.cancel()
                it.status = "paused"
                it.speed, it.eta = 0, None
        self._persist()
        self._changed()

    def resume(self, fid: str | None = None) -> None:
        for it in self._sel(fid):
            if it.status in ("paused", "error"):
                it.status = "queued"
                it.error = ""
                it.retries = 0
        self._persist()
        self._wake.set()
        self._changed()

    def cancel(self, fid: str, delete_part: bool = True) -> None:
        it = self.items.pop(fid, None)
        if fid in self.order:
            self.order.remove(fid)
        if it:
            if it.task and not it.task.done():
                it.task.cancel()
            if delete_part:
                asyncio.get_running_loop().call_later(0.5, lambda: it.part.unlink(missing_ok=True))
        self._persist()
        self._changed()

    def clear_done(self) -> None:
        for fid in [f for f in self.order if self.items[f].status == "done"]:
            self.order.remove(fid)
            self.items.pop(fid)
        self._changed()

    def _sel(self, fid: str | None) -> list[Item]:
        if fid:
            return [self.items[fid]] if fid in self.items else []
        return list(self.items.values())

    def status(self) -> dict:
        items = [self.items[f].as_dict() for f in self.order if f in self.items]
        active = [i for i in items if i["status"] in ("queued", "downloading", "paused")]
        tot = sum(i["total"] or 0 for i in active)
        done = sum(i["done"] for i in active)
        speed = sum(i["speed"] for i in items if i["status"] == "downloading")
        return {"items": items, "total": tot, "done": done, "speed": speed,
                "eta": (tot - done) / speed if speed > 0 and tot else None,
                "active": any(i["status"] in ("queued", "downloading") for i in items)}

    # ---------- работа ----------
    async def _run(self) -> None:
        while True:
            running = [i for i in self.items.values() if i.status == "downloading"]
            free = self.concurrency - len(running)
            for fid in list(self.order):
                if free <= 0:
                    break
                it = self.items.get(fid)
                if it and it.status == "queued":
                    it.status = "downloading"
                    it.task = asyncio.create_task(self._download(it))
                    free -= 1
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass

    async def head(self, url: str) -> dict:
        """HEAD без редиректа (заголовки HF), затем при необходимости — с редиректом."""
        assert self.session
        token = self.cfg.get("hf_token") or ""
        async with self.session.head(url, headers=self._headers_for(url), allow_redirects=False) as r:
            meta = netutil.remote_meta(r.headers, r.status)
            status = r.status
        if status in (301, 302, 303, 307, 308) and meta.get("size") is None:
            async with self.session.head(url, headers=self._headers_for(url), allow_redirects=True) as r2:
                m2 = netutil.remote_meta(r2.headers, r2.status)
                status = r2.status
                for k, v in m2.items():
                    if meta.get(k) is None:
                        meta[k] = v
        if status in (401, 403):
            raise PermissionError("Доступ к файлу закрыт: нужно принять лицензию на странице модели и указать токен Hugging Face в настройках")
        if status == 404:
            raise FileNotFoundError("Файл не найден на сервере (404)")
        if status >= 400:
            raise RuntimeError(f"Сервер ответил {status}")
        return meta

    async def _download(self, it: Item) -> None:
        assert self.session
        token = self.cfg.get("hf_token") or ""
        try:
            while True:
                try:
                    await self._attempt(it, token)
                    return
                except asyncio.CancelledError:
                    raise
                except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError, IncompleteError) as e:
                    it.retries += 1
                    if it.retries > MAX_RETRIES:
                        raise
                    log.warning("сбой загрузки %s: %s — повтор %d", it.file_id, e, it.retries)
                    it.speed = 0
                    self._changed()
                    await asyncio.sleep(min(30, 2 ** it.retries))
        except asyncio.CancelledError:
            if it.status == "downloading":
                it.status = "paused"
            it.speed, it.eta = 0, None
            self._changed()
        except Exception as e:  # noqa: BLE001
            log.exception("ошибка загрузки %s", it.file_id)
            it.status = "error"
            it.error = str(e) or e.__class__.__name__
            it.speed, it.eta = 0, None
            self._persist()
            self._changed()
        finally:
            self._wake.set()

    async def _attempt(self, it: Item, token: str) -> None:
        if not it.meta and it.custom:
            it.meta = {"custom": True}  # Civitai не отвечает на HEAD — размер узнаём из ответа на GET
        if not it.meta:
            it.meta = await self.head(it.url)
            if it.meta.get("size"):
                it.total = it.expected = it.meta["size"]
            # места хватит?
            need = (it.total or 0) - (it.part.stat().st_size if it.part.exists() else 0)
            free = hardware.free_space_gb(it.dest.parent)
            if free is not None and need > 0 and free * 1024**3 < need + 256 * 1024**2:
                raise OSError(f"Недостаточно места на диске: нужно {need / 1024**3:.1f} ГБ, свободно {free:.1f} ГБ")
        start = it.part.stat().st_size if it.part.exists() else 0
        if it.expected and start > it.expected:
            it.part.unlink()
            start = 0
        if it.expected and start == it.expected:
            self._finalize(it)
            return
        headers = self._headers_for(it.url)
        if start:
            headers["Range"] = f"bytes={start}-"
        async with self.session.get(self._auth_url(it.url), headers=headers, allow_redirects=True) as r:
            if r.status == 416:
                if it.expected and start == it.expected:
                    self._finalize(it)
                    return
                it.part.unlink(missing_ok=True)
                raise IncompleteError("сервер отклонил докачку, начинаем заново")
            if r.status in (401, 403):
                if it.custom:
                    body = ""
                    try:
                        body = (await r.text())[:300].replace("\n", " ").strip()
                    except Exception:  # noqa: BLE001
                        pass
                    if "early access" in body.lower():
                        raise PermissionError("Эта версия LoRA в раннем доступе (Early Access): автор откроет её бесплатно позже, "
                                              "а сейчас Civitai отдаёт её только за Buzz. Выберите в карточке другую версию "
                                              "(бесплатные — без пометки «ранний доступ») или подождите окончания срока.")
                    has_key = bool((self.cfg.get("civitai_token") or "").strip())
                    if not has_key:
                        raise PermissionError("Эту LoRA Civitai отдаёт только с ключом. Создайте бесплатный ключ: civitai.com → аватар → "
                                              "шестерёнка → Security & Apps → API Keys, и вставьте его в GenStudio: «Настройки» → «Ключ Civitai». "
                                              "Для LoRA 18+ включите также показ взрослого контента: шестерёнка → Content & Browsing.")
                    raise PermissionError(f"Civitai не принял ключ (код {r.status}" + (f", ответ: {body}" if body else "") + "). "
                                          "Проверьте ключ кнопкой «Проверить ключ» в «Настройках»; для LoRA 18+ включите на Civitai "
                                          "показ взрослого контента: шестерёнка → Content & Browsing. Затем нажмите «Продолжить».")
                raise PermissionError("Доступ к файлу закрыт: примите лицензию на странице модели и укажите токен Hugging Face")
            ctype = r.headers.get("Content-Type", "")
            if it.custom and ("text/html" in ctype or "application/json" in ctype):
                body = (await r.text())[:300]
                raise PermissionError("Civitai не отдал файл (нужен вход или ключ): " + body.replace("\n", " "))
            if r.status >= 400:
                raise RuntimeError(f"Сервер ответил {r.status}")
            mode = "ab"
            if r.status == 200:
                start = 0
                mode = "wb"
                cl = r.headers.get("Content-Length")
                if cl and not it.expected:
                    it.total = it.expected = int(cl)
            it.done = start
            last_t, last_b = time.monotonic(), start
            with open(it.part, mode) as fh:
                async for chunk in r.content.iter_chunked(CHUNK):
                    fh.write(chunk)
                    it.done += len(chunk)
                    now = time.monotonic()
                    if now - last_t >= 0.5:
                        inst = (it.done - last_b) / (now - last_t)
                        it.speed = inst if not it.speed else it.speed * 0.7 + inst * 0.3
                        last_t, last_b = now, it.done
                        if it.total and it.speed > 0:
                            it.eta = (it.total - it.done) / it.speed
                        it.retries = 0
                        self._changed()
        size = it.part.stat().st_size
        if it.expected and size < it.expected:
            raise IncompleteError(f"получено {size} из {it.expected} байт")
        if it.expected and size > it.expected:
            it.part.unlink()
            raise IncompleteError("размер больше ожидаемого — загружаем заново")
        self._finalize(it)

    def _finalize(self, it: Item) -> None:
        os.replace(it.part, it.dest)
        it.done = it.total = it.dest.stat().st_size
        it.status = "done"
        it.speed, it.eta = 0, 0
        if it.custom:
            if self.on_custom_done:
                try:
                    self.on_custom_done(it)
                except Exception:  # noqa: BLE001
                    log.exception("после загрузки %s", it.file_id)
        else:
            self.mm.mark_installed(it.file_id, it.dest, "download",
                                   {"etag": it.meta.get("etag"), "commit": it.meta.get("commit"),
                                    "size": it.done, "url": it.url})
        self._persist()
        if self.on_installed:
            try:
                self.on_installed(it.file_id)
            except Exception:  # noqa: BLE001
                pass
        self._changed()


class IncompleteError(Exception):
    pass
