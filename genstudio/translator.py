"""Офлайн-переводчик промптов RU→EN (Opus-MT, Marian) на процессоре.

Модель скачивается один раз (~300 МБ) в <папка моделей>/translator/opus-mt-ru-en.
Текст в кавычках («…», "…", „…“) не переводится — это надписи для картинки.
"""
from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("genstudio.translator")

REPO_ID = "Helsinki-NLP/opus-mt-ru-en"
CYR = re.compile(r"[А-Яа-яЁёІіЇїЄєҚқҒғҮүҰұӨөҺһӘә]")
# кавычки: «…», "…", „…“, “…”
QUOTED = re.compile(r"(«[^»]*»|\"[^\"]*\"|„[^“”]*[“”]|“[^”]*”)")
SENT_SPLIT = re.compile(r"(?<=[.!?…;])\s+")
MAX_CHARS = 400  # длина куска для модели (≈ до 512 токенов с запасом)


def has_cyrillic(text: str) -> bool:
    return bool(CYR.search(text or ""))


def split_segments(text: str) -> list[tuple[str, bool]]:
    """[(кусок, переводить?)] — кавычки и куски без кириллицы не переводятся."""
    out: list[tuple[str, bool]] = []
    pos = 0
    for m in QUOTED.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], True))
        out.append((m.group(0), False))
        pos = m.end()
    if pos < len(text):
        out.append((text[pos:], True))
    return [(s, t and has_cyrillic(s)) for s, t in out]


def chunk_for_model(text: str) -> list[str]:
    """Режет на предложения/строки, длинные куски — по MAX_CHARS по пробелам."""
    pieces: list[str] = []
    for sent in SENT_SPLIT.split(text):
        while len(sent) > MAX_CHARS:
            cut = sent.rfind(" ", 0, MAX_CHARS)
            cut = cut if cut > 50 else MAX_CHARS
            pieces.append(sent[:cut])
            sent = sent[cut:].lstrip()
        if sent:
            pieces.append(sent)
    return pieces


def translate_text(text: str, translate_batch: Callable[[list[str]], list[str]]) -> str:
    """Переводит текст, сохраняя кавычки, переводы строк и окружающие пробелы."""
    if not has_cyrillic(text):
        return text
    result: list[str] = []
    for line in text.split("\n"):
        parts: list[str] = []
        for seg, do in split_segments(line):
            if not do:
                parts.append(seg)
                continue
            lead = seg[: len(seg) - len(seg.lstrip())]
            trail = seg[len(seg.rstrip()):]
            core = seg.strip()
            if not core:
                parts.append(seg)
                continue
            chunks = chunk_for_model(core)
            tr = translate_batch(chunks) if chunks else []
            body = " ".join(t.strip() for t in tr if t.strip())
            # перевод часто добавляет точку в конце куска, которой не было в оригинале
            if body.endswith(".") and not core.rstrip().endswith((".", "!", "?", "…")):
                body = body[:-1]
            parts.append(lead + body + trail)
        result.append("".join(parts))
    return "\n".join(result)


class Translator:
    def __init__(self, base_dir_fn: Callable[[], Path | None], token_fn: Callable[[], str] | None = None):
        self._base_dir_fn = base_dir_fn
        self._token_fn = token_fn or (lambda: "")
        self._lock = threading.Lock()
        self._model = None
        self._tok = None
        self.state: dict[str, Any] = {"status": "idle", "message": ""}

    def model_dir(self) -> Path:
        base = self._base_dir_fn()
        if not base:
            from . import paths
            base = paths.appdata_dir()
        return Path(base) / "translator" / "opus-mt-ru-en"

    def installed(self) -> bool:
        d = self.model_dir()
        return (d / "config.json").exists() and (d / "source.spm").exists() and \
            any((d / f).exists() for f in ("model.safetensors", "pytorch_model.bin"))

    def _download(self) -> None:
        from huggingface_hub import HfApi, snapshot_download
        token = self._token_fn() or None
        self.state = {"status": "downloading", "message": "Скачиваю переводчик (≈300 МБ, один раз)…"}
        files = HfApi().list_repo_files(REPO_ID, token=token)
        weights = "model.safetensors" if "model.safetensors" in files else "pytorch_model.bin"
        allow = [f for f in files if f.endswith((".json", ".spm", ".txt"))] + [weights]
        d = self.model_dir()
        d.mkdir(parents=True, exist_ok=True)
        snapshot_download(REPO_ID, local_dir=str(d), allow_patterns=allow, token=token)

    def _load(self) -> None:
        if self._model is not None:
            return
        if not self.installed():
            self._download()
        self.state = {"status": "loading", "message": "Загружаю переводчик…"}
        import torch
        from transformers import MarianMTModel, MarianTokenizer
        d = str(self.model_dir())
        self._tok = MarianTokenizer.from_pretrained(d)
        self._model = MarianMTModel.from_pretrained(d, dtype=torch.float32).to("cpu").eval()
        torch.set_num_threads(max(1, min(8, (torch.get_num_threads() or 4))))
        self.state = {"status": "ready", "message": ""}

    def _batch(self, texts: list[str]) -> list[str]:
        import torch
        enc = self._tok(texts, return_tensors="pt", padding=True, truncation=True, max_length=512)
        with torch.inference_mode():
            out = self._model.generate(**enc, num_beams=4, max_new_tokens=512)
        return self._tok.batch_decode(out, skip_special_tokens=True)

    def translate(self, text: str) -> str:
        with self._lock:
            try:
                self._load()
                return translate_text(text, self._batch)
            except Exception as e:  # noqa: BLE001
                log.exception("перевод")
                self.state = {"status": "error", "message": f"Переводчик недоступен: {e}"}
                raise

    def unload(self) -> None:
        with self._lock:
            self._model = None
            self._tok = None
            self.state = {"status": "idle", "message": ""}
