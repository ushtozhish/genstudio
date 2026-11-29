"""Поиск и скачивание LoRA с Civitai (публичный REST API v1).

- Список базовых моделей берётся живым из GET /api/v1/enums (BaseModel) и сопоставляется
  с моделями каталога по шаблонам — без жёстко зашитых названий.
- Поиск: GET /api/v1/models?types=LORA&baseModels=...&sort=...&query=...&cursor=...
- Скачивание: https://civitai.com/api/download/models/{versionId} (часть LoRA требует API-ключ).
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import aiohttp

from .netutil import USER_AGENT

log = logging.getLogger("genstudio.civitai")
API = "https://civitai.com/api/v1"
SITE = "https://civitai.com"

# Модель каталога → шаблоны названий базовых моделей Civitai (регистр не важен).
BASE_PATTERNS: dict[str, list[str]] = {
    "wan22_ti2v_5b": [r"wan.*2\.2.*(5b|ti2v)"],
    "wan22_14b": [r"wan.*2\.2.*(14b|a14b)", r"wan.*2\.2.*(t2v|i2v)(?!.*5b)"],
    "ltx23": [r"ltx.*2\.3", r"^ltxv ?2$", r"ltx-?2(?![.\d])"],
    "ltx25": [r"ltx.*2\.5"],
    "hunyuan15": [r"hunyuan.*video.*1\.5"],
    "minimax_h3": [r"minimax"],
    "krea2_turbo": [r"krea.*2"],
    "flux2_dev": [r"flux\.?\s?2(?!.*klein).*\b(d|dev)\b", r"^flux\.2$"],
    "flux2_klein_4b": [r"flux.*2.*klein.*4"],
    "flux2_klein_9b": [r"flux.*2.*klein.*9"],
    "flux1_dev": [r"flux\.?1\s*(d|dev)\b", r"flux\.?1.*krea"],
    "qwen_image": [r"^qwen(?!.*edit)"],
    "ideogram4": [r"ideogram"],
    "anima": [r"^anima$"],                                                 # Civitai: «Anima»
    "anima_turbo": [r"^anima$"],
    "z_image_turbo": [r"^z ?image ?turbo$", r"z-?image.*turbo"],          # Civitai: «ZImageTurbo»
    "z_image": [r"^z ?image ?base$", r"z-?image.*base", r"^z ?image$"],     # Civitai: «ZImageBase»
    "sdxl": [r"^sdxl 1\.0$", r"^pony$", r"^illustrious$", r"^noobai$"],
}

SORTS = {"popular": "Most Downloaded", "rated": "Highest Rated", "liked": "Most Liked", "new": "Newest"}


def _now_iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def match_bases(model_id: str, enum_values: list[str]) -> list[str]:
    pats = [re.compile(p, re.I) for p in BASE_PATTERNS.get(model_id, [])]
    return [v for v in enum_values if any(p.search(v) for p in pats)]


def _pick_file(files: list[dict]) -> dict | None:
    st = [f for f in files if str(f.get("name", "")).lower().endswith(".safetensors")
          and (f.get("type") in (None, "Model"))]
    st.sort(key=lambda f: (not f.get("primary"), f.get("sizeKB") or 0))
    return st[0] if st else None


def _image(img: dict) -> dict:
    return {"url": img.get("url"), "type": img.get("type") or "image",
            "nsfw": (img.get("nsfwLevel") or 1) > 1 or bool(img.get("nsfw") and img.get("nsfw") != "None"),
            "width": img.get("width"), "height": img.get("height")}


def simplify(item: dict, bases: list[str]) -> dict | None:
    bset = {b.lower() for b in bases}
    versions = []
    for v in item.get("modelVersions") or []:
        if bset and str(v.get("baseModel", "")).lower() not in bset:
            continue
        f = _pick_file(v.get("files") or [])
        if not f:
            continue
        ea_end = v.get("earlyAccessEndsAt") or v.get("earlyAccessDeadline") or ""
        early = str(v.get("availability") or "").lower() == "earlyaccess" or bool(ea_end and ea_end > _now_iso())
        versions.append({
            "early_access": early, "early_access_ends": ea_end if early else "",
            "version_id": v.get("id"), "name": v.get("name") or "", "base": v.get("baseModel") or "",
            "trained_words": [w.strip() for w in (v.get("trainedWords") or []) if str(w).strip()],
            "file": f.get("name"), "size_mb": round((f.get("sizeKB") or 0) / 1024, 1),
            "sha256": ((f.get("hashes") or {}).get("SHA256") or "").lower(),
            "download_url": f.get("downloadUrl") or v.get("downloadUrl") or f"{SITE}/api/download/models/{v.get('id')}",
            "images": [_image(i) for i in (v.get("images") or [])[:4] if i.get("url")],
        })
    if not versions:
        return None
    # бесплатные версии — первыми (версии в раннем доступе скачиваются только за Buzz)
    versions.sort(key=lambda x: x["early_access"])
    stats = item.get("stats") or {}
    return {"id": item.get("id"), "name": item.get("name") or "", "creator": (item.get("creator") or {}).get("username") or "",
            "nsfw": bool(item.get("nsfw")), "page": f"{SITE}/models/{item.get('id')}",
            "downloads": stats.get("downloadCount") or 0, "likes": stats.get("thumbsUpCount") or 0,
            "rating": stats.get("rating") or 0, "versions": versions}


class Civitai:
    def __init__(self, cfg):
        self.cfg = cfg
        self._enums: list[str] = []
        self._enums_t = 0.0

    def _headers(self) -> dict[str, str]:
        h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        tok = (self.cfg.get("civitai_token") or "").strip()
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        return h

    async def _get(self, path: str, params: list[tuple[str, str]] | None = None) -> Any:
        timeout = aiohttp.ClientTimeout(total=40)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as s:
            async with s.get(API + path, params=params or [], headers=self._headers()) as r:
                text = await r.text()
                if r.status >= 400:
                    raise RuntimeError(f"Civitai ответил {r.status}: {text[:200]}")
                return json.loads(text)

    async def check_key(self) -> dict:
        """Проверка ключа: GET /api/v1/me с ключом → имя аккаунта."""
        tok = (self.cfg.get("civitai_token") or "").strip()
        if not tok:
            return {"ok": False, "message": "Ключ не задан."}
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as s:
            async with s.get(API + "/me", headers=self._headers()) as r:
                text = await r.text()
                if r.status in (401, 403):
                    return {"ok": False, "message": f"Civitai не принял ключ (код {r.status}). Создайте новый ключ и вставьте его заново."}
                if r.status >= 400:
                    return {"ok": False, "message": f"Civitai ответил {r.status}: {text[:150]}"}
                try:
                    data = json.loads(text)
                except ValueError:
                    data = {}
                name = data.get("username") or data.get("name") or (data.get("user") or {}).get("username") or ""
                return {"ok": True, "username": name, "message": f"Ключ работает, аккаунт: {name}" if name else "Ключ работает."}

    async def base_models(self) -> list[str]:
        if self._enums and time.time() - self._enums_t < 24 * 3600:
            return self._enums
        data = await self._get("/enums")
        vals = data.get("BaseModel") or data.get("baseModel") or []
        if isinstance(vals, dict):
            vals = list(vals.values())
        self._enums = [str(v) for v in vals]
        self._enums_t = time.time()
        return self._enums

    async def bases_for(self, model_id: str) -> list[str]:
        return match_bases(model_id, await self.base_models())

    async def search(self, model_id: str, query: str = "", sort: str = "popular", period: str = "AllTime",
                     cursor: str = "", nsfw: bool = True, limit: int = 24) -> dict:
        bases = await self.bases_for(model_id)
        if not bases:
            return {"items": [], "bases": [], "next": None,
                    "note": "Для этой модели на Civitai пока нет отдельного раздела LoRA."}
        params: list[tuple[str, str]] = [("types", "LORA"), ("limit", str(limit)),
                                         ("sort", SORTS.get(sort, "Most Downloaded")), ("period", period),
                                         ("nsfw", "true" if nsfw else "false"), ("primaryFileOnly", "true")]
        params += [("baseModels", b) for b in bases]
        if query.strip():
            params.append(("query", query.strip()))
        if cursor:
            params.append(("cursor", cursor))
        data = await self._get("/models", params)
        items = [x for x in (simplify(i, bases) for i in data.get("items") or []) if x]
        meta = data.get("metadata") or {}
        return {"items": items, "bases": bases, "next": meta.get("nextCursor")}


def sidecar_path(lora_file: Path) -> Path:
    return lora_file.with_name(lora_file.name + ".civitai.json")


def write_sidecar(lora_file: Path, info: dict) -> None:
    try:
        sidecar_path(lora_file).write_text(json.dumps(info, ensure_ascii=False, indent=1), "utf-8")
    except OSError:
        log.warning("не удалось записать описание LoRA %s", lora_file)


def read_sidecar(lora_file: Path) -> dict:
    p = sidecar_path(lora_file)
    try:
        return json.loads(p.read_text("utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}
