"""Общие HTTP-утилиты: заголовки, разбор метаданных Hugging Face."""
from __future__ import annotations

from urllib.parse import urlparse

from . import __version__

USER_AGENT = f"GenStudio/{__version__}"


def headers_for(url: str, token: str = "") -> dict[str, str]:
    h = {"User-Agent": USER_AGENT}
    host = urlparse(url).hostname or ""
    if token and (host == "huggingface.co" or host.endswith(".huggingface.co") or host == "hf.co"):
        h["Authorization"] = f"Bearer {token}"
    return h


def _clean_etag(v: str | None) -> str | None:
    if not v:
        return None
    v = v.strip()
    if v.startswith("W/"):
        v = v[2:]
    return v.strip('"') or None


def remote_meta(resp_headers, status: int) -> dict:
    """Метаданные файла из ответа HEAD на resolve-URL (без перехода по редиректу или после него)."""
    h = {k.lower(): v for k, v in resp_headers.items()}
    etag = _clean_etag(h.get("x-linked-etag")) or _clean_etag(h.get("etag"))
    size = h.get("x-linked-size")
    if not size and 200 <= status < 300:
        size = h.get("content-length")
    try:
        size_i = int(size) if size else None
    except ValueError:
        size_i = None
    return {"etag": etag, "commit": h.get("x-repo-commit"), "size": size_i,
            "location": h.get("location")}
