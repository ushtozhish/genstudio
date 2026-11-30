"""Перевод промпта в обе стороны (RU→EN и EN→RU) без порчи при «туда-обратно».

Текст режется на сегменты (предложения/строки, а у тегового промпта — теги через запятую); разделители не трогаются.
Каждый перевод возвращает пары (исходный сегмент, перевод). При обратном переводе сегмент, совпавший с прежним
переводом, возвращается ИСХОДНЫМ текстом дословно — переводятся только изменённые и новые сегменты, удалённые
просто исчезают. Так «перевёл на русский → поправил одно предложение → вернул на английский» меняет только его.

Не переводятся (заглушки ZQX<n>): текст в кавычках, веса «(word:1.2)», <lora:…>, @художник, теги Danbooru
с подчёркиванием (long_hair, score_9), 1girl/2boys, числа с единицами (35mm, f/2.8, 5600K, 24fps, 1.5s).
JSON: переводятся только строковые значения, ключи и структура остаются.
"""
from __future__ import annotations

import json
import re
from typing import Callable

from .translator import CYR, MAX_CHARS, chunk_for_model

Batch = Callable[[list[str]], list[str]]
LAT = re.compile(r"[A-Za-z]")
PH = "ZQX{}"
PH_RE = re.compile(r"ZQX\d+")

# что нельзя переводить (порядок важен: сначала крупные конструкции)
PROTECT = re.compile("|".join([
    r"«[^»]*»", r"\"[^\"\n]*\"", r"„[^“”\n]*[“”]", r"“[^”\n]*”",           # надписи в кавычках
    r"<[^<>\n]{1,200}>",                                                  # <lora:name:0.8>, <embedding>
    r"\([^()\n]{1,120}:\s*-?\d+(?:\.\d+)?\)",                             # (word:1.2)
    r"(?<![\w@])@[\w.\-]+",                                               # @artist
    r"\b[A-Za-z0-9]+(?:_[A-Za-z0-9()]+)+\b",                              # long_hair, score_9_up, by_artist
    r"\b\d+(?:girl|boy|other)s?\b",                                       # 1girl, 2boys
    r"\bf/\d+(?:\.\d+)?\b",                                               # f/2.8
    r"\b\d+(?:[.,]\d+)?\s?(?:mm|cm|km|m|K|k|fps|px|MP|Mp|%|ms|s|sec|°|x)\b(?!\w)",  # 35mm, 5600K, 24fps, 2x
    r"\bISO\s?\d+\b", r"\b\d{3,4}p\b", r"\b\d+:\d+\b",                    # ISO 400, 720p, 16:9
]))
SENT_END = re.compile(r"(?<=[.!?…;])\s+")


def letters(text: str) -> tuple[int, int]:
    """(кириллица, латиница) вне защищённых кусков."""
    t = PROTECT.sub(" ", text or "")
    return len(CYR.findall(t)), len(LAT.findall(t))


def detect(text: str) -> str:
    """ru | en | mixed | none — по буквам вне защищённых кусков (JSON — только значения)."""
    vals = _json_values(text)
    t = " ".join(vals) if vals is not None else text
    c, lat = letters(t)
    if c + lat == 0:
        return "none"
    if c >= 0.75 * (c + lat):
        return "ru"
    if lat >= 0.75 * (c + lat):
        return "en"
    return "mixed"


def _src_re(direction: str):
    return CYR if direction == "ru-en" else LAT


def needs(seg: str, direction: str) -> bool:
    """Переводить ли сегмент: букв исходного языка (вне защищённого) больше, чем языка перевода."""
    c, lat = letters(seg)
    src, dst = (c, lat) if direction == "ru-en" else (lat, c)
    return src > 0 and src >= dst


# ---------------------------------------------------------------- сегменты
def is_tag_line(line: str) -> bool:
    """Тег-промпт (Danbooru/SDXL): ≥3 запятых и короткие куски (в среднем ≤ 4 слов)."""
    parts = [p.strip() for p in line.split(",")]
    if len(parts) < 4:
        return False
    words = [len(p.split()) for p in parts if p]
    return bool(words) and sum(words) / len(words) <= 4 and max(words) <= 8


def split_line(line: str) -> list[tuple[str, str]]:
    """Строка → [(вид, текст)], вид: seg | sep. Склейка всех текстов = исходная строка."""
    out: list[tuple[str, str]] = []
    lead = line[: len(line) - len(line.lstrip())]
    if lead:
        out.append(("sep", lead))
    body = line[len(lead):]
    if not body:
        return out
    pat = re.compile(r"\s*,\s*") if is_tag_line(body) else SENT_END
    pos = 0
    for m in pat.finditer(body):
        if m.start() > pos:
            out.append(("seg", body[pos:m.start()]))
        out.append(("sep", m.group(0)))
        pos = m.end()
    if pos < len(body):
        tail = body[pos:]
        core = tail.rstrip()
        if core:
            out.append(("seg", core))
        if len(tail) > len(core):
            out.append(("sep", tail[len(core):]))
    return out


def split_text(text: str) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for i, line in enumerate(text.split("\n")):
        if i:
            items.append(("sep", "\n"))
        items.extend(split_line(line))
    return items


def split_known(text: str, known: list[str]) -> list[tuple[str, str]]:
    """Как split_text, но прежний перевод (known) берётся одним сегментом, даже если внутри есть «. » или запятые
    (модель могла вернуть два предложения вместо одного)."""
    items = split_text(text)
    ks = sorted({k for k in known or [] if k.strip()}, key=len, reverse=True)
    if not ks:
        return items
    out: list[tuple[str, str]] = []
    i = 0
    while i < len(items):
        kind, t = items[i]
        if kind == "seg":
            merged = None
            for k in ks:
                if not k.startswith(t) or len(k) <= len(t):
                    continue
                acc, j = t, i + 1
                while j < len(items) and len(acc) < len(k):
                    acc += items[j][1]
                    j += 1
                if acc == k and items[j - 1][0] == "seg":
                    merged = (k, j)
                    break
            if merged:
                out.append(("seg", merged[0]))
                i = merged[1]
                continue
        out.append((kind, t))
        i += 1
    return out


# ---------------------------------------------------------------- перевод одного сегмента
def _plain(core: str, batch: Batch) -> str:
    chunks = chunk_for_model(core)
    tr = batch(chunks) if chunks else []
    body = " ".join(t.strip() for t in tr if t.strip())
    if body.endswith(".") and not core.rstrip().endswith((".", "!", "?", "…")):
        body = body[:-1]
    if body.endswith("。"):
        body = body[:-1]
    # регистр первой буквы — как у исходного (тег «red hair» не должен стать «Рыжие волосы»)
    if core[:1].islower() and body[:1].isupper():
        body = body[:1].lower() + body[1:]
    return body


def translate_segment(seg: str, direction: str, batch: Batch) -> str:
    if not needs(seg, direction):
        # смешанный кусок «кошка, cinematic»: переводим части через запятую, где нужно
        if "," in seg and _src_re(direction).search(PROTECT.sub(" ", seg)):
            return "".join(p if p.strip() in ("", ",") or re.fullmatch(r"\s*,\s*", p) else translate_segment(p, direction, batch)
                           for p in re.split(r"(\s*,\s*)", seg))
        return seg
    lead = seg[: len(seg) - len(seg.lstrip())]
    trail = seg[len(seg.rstrip()):]
    core = seg.strip()
    prot = [m.group(0) for m in PROTECT.finditer(core)]
    if not prot:
        return lead + _plain(core, batch) + trail
    i = iter(range(len(prot)))
    masked = PROTECT.sub(lambda m: PH.format(next(i)), core)
    out = _plain(masked, batch)
    if all(out.count(PH.format(k)) == 1 for k in range(len(prot))) and len(PH_RE.findall(out)) == len(prot):
        for k in range(len(prot) - 1, -1, -1):          # с конца: ZQX1 не заденет ZQX10
            out = out.replace(PH.format(k), prot[k])
        return lead + out + trail
    # заглушки потерялись — переводим куски между защищёнными по отдельности
    parts, pos = [], 0
    for m in PROTECT.finditer(core):
        piece = core[pos:m.start()]
        parts.append(_piece(piece, direction, batch))
        parts.append(m.group(0))
        pos = m.end()
    parts.append(_piece(core[pos:], direction, batch))
    return lead + "".join(parts) + trail


def _piece(piece: str, direction: str, batch: Batch) -> str:
    if not piece.strip() or not needs(piece, direction):
        return piece
    lead = piece[: len(piece) - len(piece.lstrip())]
    trail = piece[len(piece.rstrip()):]
    return lead + _plain(piece.strip(), batch) + trail


# ---------------------------------------------------------------- текст целиком (с памятью пар)
def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


class _Memory:
    """Пары прошлого перевода в обратную сторону: перевод → исходник (по порядку, с повторами)."""

    def __init__(self, prev_pairs: list | None):
        self.by: dict[str, list[str]] = {}
        self.known: list[str] = []
        for p in prev_pairs or []:
            if isinstance(p, (list, tuple)) and len(p) == 2 and isinstance(p[0], str) and isinstance(p[1], str):
                self.by.setdefault(_norm(p[1]), []).append(p[0])
                self.known.append(p[1])

    def take(self, seg: str) -> str | None:
        q = self.by.get(_norm(seg))
        if q:
            return q.pop(0) if len(q) > 1 else q[0]
        return None


def _translate_string(text: str, direction: str, batch: Batch, mem: _Memory, pairs: list) -> str:
    out = []
    for kind, t in split_known(text, mem.known):
        if kind == "sep":
            out.append(t)
            continue
        orig = mem.take(t)
        if orig is not None:
            res = orig                                  # не менялся — исходный текст дословно
        else:
            res = translate_segment(t, direction, batch)
        pairs.append([t, res])
        out.append(res)
    return "".join(out)


def _json_values(text: str):
    s = (text or "").strip()
    if not s or s[0] not in "{[":
        return None
    try:
        data = json.loads(s)
    except ValueError:
        return None
    vals: list[str] = []

    def walk(x):
        if isinstance(x, str):
            vals.append(x)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
    walk(data)
    return vals


def _json_indent(text: str):
    m = re.search(r"\n([ \t]+)\S", text)
    if not m:
        return None if "\n" not in text.strip() else 2
    return m.group(1) if "\t" in m.group(1) else len(m.group(1))


def translate_doc(text: str, direction: str, batch: Batch, prev_pairs: list | None = None) -> dict:
    """→ {text, pairs, json, changed}. direction: ru-en | en-ru. prev_pairs — пары прошлого перевода
    в ОБРАТНУЮ сторону (из ответа на него): их сегменты возвращаются дословно."""
    if direction not in ("ru-en", "en-ru"):
        raise ValueError("direction: ru-en | en-ru")
    mem = _Memory(prev_pairs)
    pairs: list = []
    s = text or ""
    if _json_values(s) is not None:
        data = json.loads(s.strip())

        def walk(x):
            if isinstance(x, str):
                return _translate_string(x, direction, batch, mem, pairs)
            if isinstance(x, list):
                return [walk(v) for v in x]
            if isinstance(x, dict):
                return {k: walk(v) for k, v in x.items()}
            return x
        res = json.dumps(walk(data), ensure_ascii=False, indent=_json_indent(s))
        lead, trail = s[: len(s) - len(s.lstrip())], s[len(s.rstrip()):]
        out = lead + res + trail
        return {"text": out, "pairs": pairs, "json": True, "changed": out != s}
    out = _translate_string(s, direction, batch, mem, pairs)
    return {"text": out, "pairs": pairs, "json": False, "changed": out != s}


__all__ = ["detect", "translate_doc", "translate_segment", "split_text", "split_known", "PROTECT", "MAX_CHARS"]
