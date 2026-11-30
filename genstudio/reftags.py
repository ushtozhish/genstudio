"""Метки референсов в промпте: «@image1», «@image2»… — номер слота входной картинки текущего режима.

В поле промпта метки остаются как есть (и в истории — `prompt_user`/`prompt_raw`); при отправке сервер заменяет их
на то, как понимает модель (`catalog.models[].ref_tag[mode]`): FLUX.2 — «image 1», кадр → видео — «the first frame»,
карта управления — «the reference image»; если формата нет или слот пуст — метка убирается.
"""
from __future__ import annotations

import re

TAG_RE = re.compile(r"@image(\d{1,2})\b", re.I)


def slots(mode: dict | None) -> list[list[str]]:
    """Слоты меток режима: для примеров-картинок — каждый ref_image_N; иначе — входы-файлы по порядку
    (варианты «control_video|control_image» — один слот)."""
    if not mode:
        return []
    ref = mode.get("reference") or {}
    if ref.get("kind") == "images":
        return [[r] for r in ref.get("roles") or []]
    out = []
    for i in mode.get("inputs") or []:
        iid = i.get("id") if isinstance(i, dict) else str(i)
        iid = iid.rstrip("?")
        if iid in ("prompt", "negative"):
            continue
        out.append([a.rstrip("?") for a in iid.split("|")])
    return out


def phrase(fmt, n: int) -> str:
    """Формат из каталога → фраза для метки номер n (с 1)."""
    if isinstance(fmt, list):
        return str(fmt[n - 1]) if 0 < n <= len(fmt) else ""
    if isinstance(fmt, str):
        return fmt.replace("{n}", str(n))
    return ""


_GONE = "\x00"


def _tidy(text: str) -> str:
    """Убрать следы удалённых меток (только вокруг них — остальной текст не трогаем)."""
    if _GONE not in text:
        return text
    text = re.sub(r"[ \t]*\(\s*\x00\s*\)", "", text)
    text = re.sub(r"(^|\n)[ \t]*\x00[ \t]*(?:[,;][ \t]*)?", r"\1", text)
    text = re.sub(r"[ \t]*\x00[ \t]*(?=[,.;:!?)]|$|\n)", "", text)
    text = re.sub(r"(^|\n|\()[ \t]*\x00[ \t]*", r"\1", text)
    return re.sub(r"[ \t]*\x00[ \t]*", " ", text)


def rewrite(prompt: str, model: dict | None, mode: dict | None, files: dict | None = None) -> str:
    """«@imageN» → формат модели. files (роль → токен), если задан: метка пустого слота убирается."""
    text = prompt or ""
    if not TAG_RE.search(text):
        return text
    mid = (mode or {}).get("id")
    fmt = ((model or {}).get("ref_tag") or {}).get(mid)
    sl = slots(mode)

    def sub(m):
        n = int(m.group(1))
        if fmt is None or not (0 < n <= len(sl)):
            return _GONE
        if files is not None and not any(files.get(r) for r in sl[n - 1]):
            return _GONE
        return phrase(fmt, n) or _GONE
    return _tidy(TAG_RE.sub(sub, text))


def renumber(prompt: str, mapping: dict[int, int | None]) -> str:
    """Перенумеровать метки: {старый: новый | None (удалить)}; отсутствующие в mapping не трогаются."""
    def sub(m):
        n = int(m.group(1))
        if n not in mapping:
            return m.group(0)
        new = mapping[n]
        return _GONE if new is None else f"@image{new}"
    return _tidy(TAG_RE.sub(sub, prompt or ""))
