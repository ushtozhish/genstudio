"""Клиент API ComfyUI: /prompt, /upload/image, /ws, /history, /view, /interrupt, /free, /system_stats."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

import aiohttp

log = logging.getLogger("genstudio.comfy")


class ComfyError(Exception):
    def __init__(self, msg: str, details: Any = None):
        super().__init__(msg)
        self.details = details


class ComfyClient:
    def __init__(self, base_url: str, session: aiohttp.ClientSession | None = None):
        self.base = base_url.rstrip("/")
        self.client_id = uuid.uuid4().hex
        self._session = session
        self._own = session is None

    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=10))
            self._own = True
        return self._session

    async def close(self):
        if self._own and self._session and not self._session.closed:
            await self._session.close()

    async def system_stats(self) -> dict | None:
        try:
            async with self.session.get(f"{self.base}/system_stats", timeout=aiohttp.ClientTimeout(total=5)) as r:
                if r.status == 200:
                    return await r.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            return None
        return None

    async def wait_ready(self, timeout: float = 300, proc_alive=None) -> dict:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            st = await self.system_stats()
            if st is not None:
                return st
            if proc_alive is not None and not proc_alive():
                raise ComfyError("Движок завершился при запуске")
            await asyncio.sleep(1.0)
        raise ComfyError("Движок не ответил за отведённое время")

    async def object_info(self, node: str | None = None) -> dict:
        url = f"{self.base}/object_info" + (f"/{node}" if node else "")
        async with self.session.get(url) as r:
            r.raise_for_status()
            return await r.json()

    async def upload(self, path: Path, name: str | None = None, overwrite: bool = True) -> str:
        """Загрузка картинки/видео во входную папку ComfyUI. Возвращает имя для узлов LoadImage/LoadVideo."""
        path = Path(path)
        data = aiohttp.FormData()
        data.add_field("image", open(path, "rb"), filename=name or path.name)
        data.add_field("overwrite", "true" if overwrite else "false")
        data.add_field("type", "input")
        async with self.session.post(f"{self.base}/upload/image", data=data) as r:
            if r.status != 200:
                raise ComfyError(f"Не удалось передать файл движку ({r.status}): {await r.text()}")
            res = await r.json()
        sub = res.get("subfolder") or ""
        return f"{sub}/{res['name']}" if sub else res["name"]

    async def queue_prompt(self, prompt: dict) -> str:
        body = {"prompt": prompt, "client_id": self.client_id}
        async with self.session.post(f"{self.base}/prompt", json=body) as r:
            txt = await r.text()
            try:
                res = json.loads(txt)
            except ValueError:
                res = {"error": txt}
            if r.status != 200 or "prompt_id" not in res:
                raise ComfyError(_format_prompt_error(res), res)
            return res["prompt_id"]

    async def history(self, prompt_id: str) -> dict | None:
        async with self.session.get(f"{self.base}/history/{prompt_id}") as r:
            if r.status != 200:
                return None
            h = await r.json()
        return h.get(prompt_id)

    async def view(self, filename: str, subfolder: str = "", type_: str = "output") -> bytes:
        params = {"filename": filename, "subfolder": subfolder, "type": type_}
        async with self.session.get(f"{self.base}/view", params=params) as r:
            r.raise_for_status()
            return await r.read()

    async def interrupt(self, prompt_id: str | None = None) -> None:
        body = {"prompt_id": prompt_id} if prompt_id else {}
        try:
            async with self.session.post(f"{self.base}/interrupt", json=body) as r:
                await r.read()
        except aiohttp.ClientError:
            pass

    async def delete_from_queue(self, prompt_id: str) -> None:
        try:
            async with self.session.post(f"{self.base}/queue", json={"delete": [prompt_id]}) as r:
                await r.read()
        except aiohttp.ClientError:
            pass

    async def free(self, unload_models: bool = True, free_memory: bool = True) -> None:
        try:
            async with self.session.post(f"{self.base}/free", json={"unload_models": unload_models,
                                                                    "free_memory": free_memory}) as r:
                await r.read()
        except aiohttp.ClientError:
            pass

    async def events(self) -> AsyncIterator[dict]:
        """Поток JSON-событий websocket (бинарные превью пропускаются)."""
        ws_url = self.base.replace("http://", "ws://").replace("https://", "wss://") + f"/ws?clientId={self.client_id}"
        async with self.session.ws_connect(ws_url, heartbeat=20, max_msg_size=0) as ws:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    try:
                        yield json.loads(msg.data)
                    except ValueError:
                        continue
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    ev = parse_binary_text(msg.data)
                    if ev is not None:
                        yield ev
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    break


BINARY_TEXT = 3   # protocol.BinaryEventTypes.TEXT: >I тип, >I длина id узла, id узла, текст UTF-8


def parse_binary_text(data: bytes) -> dict | None:
    """Потоковый текст узла (TextGenerate шлёт send_progress_text по мере генерации) → {"type": "_text", ...}."""
    try:
        if len(data) < 8 or int.from_bytes(data[:4], "big") != BINARY_TEXT:
            return None
        n = int.from_bytes(data[4:8], "big")
        node = data[8:8 + n].decode("utf-8", "replace")
        return {"type": "_text", "data": {"node": node, "text": data[8 + n:].decode("utf-8", "replace")}}
    except Exception:  # noqa: BLE001
        return None


def outputs_from_history(h: dict) -> list[dict]:
    """Все файлы-результаты из записи /history: [{filename, subfolder, type, node, animated}]."""
    res = []
    for node, out in (h.get("outputs") or {}).items():
        animated = bool((out.get("animated") or [False])[0]) if isinstance(out.get("animated"), (list, tuple)) else False
        for key, val in out.items():
            if not isinstance(val, list):
                continue
            for item in val:
                if isinstance(item, dict) and item.get("filename"):
                    if item.get("type", "output") != "output":
                        continue
                    res.append({"filename": item["filename"], "subfolder": item.get("subfolder", ""),
                                "type": item.get("type", "output"), "node": node, "key": key,
                                "animated": animated})
    return res


NODE_ERR = {
    "value_not_in_list": "Файл модели не найден движком",
    "required_input_missing": "Не хватает входных данных",
}


def _format_prompt_error(res: dict) -> str:
    err = res.get("error")
    parts = []
    if isinstance(err, dict):
        parts.append(err.get("message") or "Ошибка задания")
        if err.get("details"):
            parts.append(str(err["details"]))
    elif err:
        parts.append(str(err))
    for nid, ne in (res.get("node_errors") or {}).items():
        for e in ne.get("errors", [])[:3]:
            t = NODE_ERR.get(e.get("type"), e.get("message", ""))
            parts.append(f"{ne.get('class_type', nid)}: {t} — {e.get('details', '')}")
    return "; ".join(p for p in parts if p) or "Движок отклонил задание"
