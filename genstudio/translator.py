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
# EN→RU: та же семья Marian (Apache 2.0, ≈300 МБ, быстро на CPU). Качественнее, но в 1,6 раза больше и медленнее —
# Helsinki-NLP/opus-mt-tc-big-en-zle (transformer-big, 479 МБ, CC-BY 4.0, нужен префикс >>rus<<) — не выбрана.
REPOS = {"ru-en": REPO_ID, "en-ru": "Helsinki-NLP/opus-mt-en-ru"}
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


PH = "ZQX{}"  # заглушка для текста в кавычках: латинский «токен», который модель переносит как есть


def _translate_plain(core: str, translate_batch: Callable[[list[str]], list[str]]) -> str:
    chunks = chunk_for_model(core)
    tr = translate_batch(chunks) if chunks else []
    body = " ".join(t.strip() for t in tr if t.strip())
    # перевод часто добавляет точку в конце, которой не было в оригинале
    if body.endswith(".") and not core.rstrip().endswith((".", "!", "?", "…")):
        body = body[:-1]
    return body


def _translate_segments(line: str, translate_batch: Callable[[list[str]], list[str]]) -> str:
    parts: list[str] = []
    for seg, do in split_segments(line):
        if not do:
            parts.append(seg)
            continue
        lead = seg[: len(seg) - len(seg.lstrip())]
        trail = seg[len(seg.rstrip()):]
        core = seg.strip()
        parts.append(lead + _translate_plain(core, translate_batch) + trail if core else seg)
    return "".join(parts)


def _translate_line(line: str, translate_batch: Callable[[list[str]], list[str]]) -> str:
    if not has_cyrillic(line):
        return line
    quotes = [m.group(0) for m in QUOTED.finditer(line)]
    if not quotes:
        lead = line[: len(line) - len(line.lstrip())]
        trail = line[len(line.rstrip()):]
        return lead + _translate_plain(line.strip(), translate_batch) + trail
    # 1) целиком, с заглушками вместо кавычек — фраза переводится связно
    i = iter(range(len(quotes)))
    masked = QUOTED.sub(lambda m: PH.format(next(i)), line)
    lead = masked[: len(masked) - len(masked.lstrip())]
    trail = masked[len(masked.rstrip()):]
    out = _translate_plain(masked.strip(), translate_batch)
    if all(out.count(PH.format(k)) == 1 for k in range(len(quotes))) and not re.search(r"ZQX\d", re.sub(r"ZQX\d+", "", out)):
        for k, q in enumerate(quotes):
            out = out.replace(PH.format(k), q)
        return lead + out + trail
    # 2) запасной путь: куски вокруг кавычек по отдельности
    return _translate_segments(line, translate_batch)


def translate_text(text: str, translate_batch: Callable[[list[str]], list[str]]) -> str:
    """Переводит текст, сохраняя текст в кавычках, переводы строк и окружающие пробелы."""
    if not has_cyrillic(text):
        return text
    return "\n".join(_translate_line(line, translate_batch) for line in text.split("\n"))


class Translator:
    """Переводчик в отдельном процессе (genstudio.translate_worker): падение torch/загрузки
    не роняет приложение; процесс живёт, пока открыта программа, — повторные переводы мгновенные."""

    def __init__(self, base_dir_fn: Callable[[], Path | None], token_fn: Callable[[], str] | None = None):
        self._base_dir_fn = base_dir_fn
        self._token_fn = token_fn or (lambda: "")
        self._lock = threading.Lock()
        self._proc = None
        self._log = None
        self._seq = 0
        self.state: dict[str, Any] = {"status": "idle", "message": ""}

    def model_dir(self, direction: str = "ru-en") -> Path:
        base = self._base_dir_fn()
        if not base:
            from . import paths
            base = paths.appdata_dir()
        return Path(base) / "translator" / REPOS[direction].split("/")[-1]

    def installed(self, direction: str = "ru-en") -> bool:
        d = self.model_dir(direction)
        return (d / "config.json").exists() and (d / "source.spm").exists() and \
            any((d / f).exists() for f in ("model.safetensors", "pytorch_model.bin"))

    def _python(self) -> str:
        import sys
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
            return str(exe.parent / "python.exe")
        return str(exe)

    def _start(self):
        import os
        import subprocess
        import sys
        if self._proc and self._proc.poll() is None:
            return self._proc
        from . import paths
        logdir = paths.logs_dir()
        logdir.mkdir(parents=True, exist_ok=True)
        self._log = open(logdir / "translator.log", "ab")
        env = dict(os.environ)
        pkg_parent = str(Path(__file__).resolve().parent.parent)
        env["PYTHONPATH"] = pkg_parent + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONIOENCODING"] = "utf-8"
        kw: dict[str, Any] = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        cmd = os.environ.get("GENSTUDIO_TRANSLATE_WORKER")  # тесты/скриншоты: фейковый воркер
        argv = cmd.split() if cmd else [self._python(), "-s", "-X", "utf8", "-m", "genstudio.translate_worker"]
        self._proc = subprocess.Popen(argv,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log,
                                      cwd=pkg_parent, env=env, **kw)
        return self._proc

    def translate(self, text: str) -> str:
        return self._request({"op": "translate", "text": text, "model_dir": str(self.model_dir())})["text"]

    def batch(self, texts: list[str], direction: str = "ru-en") -> list[str]:
        """Сырой перевод списка кусков моделью нужного направления (без разбора на сегменты)."""
        if not texts:
            return []
        res = self._request({"op": "batch", "texts": list(texts), "repo": REPOS[direction],
                             "model_dir": str(self.model_dir(direction))})["texts"]
        if len(res) != len(texts):
            raise RuntimeError("переводчик вернул не столько кусков, сколько отправлено")
        return res

    def translate_doc(self, text: str, direction: str, prev_pairs: list | None = None) -> dict:
        """Перевод с памятью сегментов (см. prompt_tr): неизменённое при «туда-обратно» возвращается дословно."""
        from .prompt_tr import translate_doc
        return translate_doc(text, direction, lambda ts: self.batch(ts, direction), prev_pairs)

    def _request(self, body: dict) -> dict:
        import json
        with self._lock:
            p = self._start()
            self._seq += 1
            rid = self._seq
            req = {"id": rid, **body, "token": self._token_fn() or ""}
            try:
                p.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
                p.stdin.flush()
                while True:
                    line = p.stdout.readline()
                    if not line:
                        try:
                            code = p.wait(timeout=10)
                        except Exception:  # noqa: BLE001
                            code = p.poll()
                        if isinstance(code, int) and code < 0:
                            code = code & 0xFFFFFFFF
                        code = hex(code) if isinstance(code, int) and code > 0xFFFF else code
                        raise RuntimeError(f"процесс переводчика завершился (код {code}); подробности в logs\\translator.log")
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except ValueError:
                        continue
                    if "status" in msg:
                        self.state = {"status": msg["status"], "message": msg.get("message", "")}
                        continue
                    if msg.get("id") != rid:
                        continue
                    if msg.get("ok"):
                        self.state = {"status": "ready", "message": ""}
                        return msg
                    raise RuntimeError(msg.get("error") or "ошибка перевода")
            except Exception as e:  # noqa: BLE001
                log.error("перевод: %s", e)
                self.state = {"status": "error", "message": f"Переводчик недоступен: {e}"}
                if p.poll() is not None:
                    self._proc = None
                raise

    def unload(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                try:
                    self._proc.stdin.write(b'{"op":"quit"}\n')
                    self._proc.stdin.flush()
                    self._proc.wait(timeout=5)
                except Exception:  # noqa: BLE001
                    self._proc.kill()
            self._proc = None
            self.state = {"status": "idle", "message": ""}
