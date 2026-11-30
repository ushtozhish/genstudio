"""«Голосовой ввод»: запись в странице (getUserMedia → WAV 16 кГц моно) → Whisper на процессоре в отдельном процессе
(genstudio.voice_worker, как переводчик) → текст вставляется в поле у курсора.

Модели (официальные OpenAI, Hugging Face):
  openai/whisper-large-v3-turbo — 809M, model.safetensors 1,62 ГБ (FP16, в памяти FP32 ≈ 3,2 ГБ), MIT — точнее;
  openai/whisper-small — 244M, model.safetensors 0,97 ГБ, Apache 2.0 — для слабых машин.
Выбор «авто»: turbo при ОЗУ ≥ 12 ГБ и ≥ 6 ядрах, иначе small. Web Speech API не используется (в WebView2 его нет).
"""
from __future__ import annotations

import io
import json
import logging
import os
import struct
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("genstudio.voice")

MODELS = {
    "turbo": {"repo": "openai/whisper-large-v3-turbo", "title": "Whisper large-v3-turbo (точнее, 1,6 ГБ)",
              "bytes": 1617824864 + 4_700_000, "ram_gb": 5},
    "small": {"repo": "openai/whisper-small", "title": "Whisper small (быстрее, 1 ГБ)",
              "bytes": 966995080 + 4_000_000, "ram_gb": 2.5},
}
MODEL_FILES = ("config.json", "generation_config.json", "preprocessor_config.json", "tokenizer.json",
               "tokenizer_config.json", "vocab.json", "merges.txt", "added_tokens.json", "special_tokens_map.json",
               "normalizer.json", "model.safetensors")
LANGS = {"auto": "Автоопределение", "ru": "Русский", "en": "English", "kk": "Қазақша"}
DEFAULTS = {"model": "auto", "language": "auto", "auto_stop": 2.0, "unload_min": 15}


def read_wav(data: bytes) -> tuple[Any, int]:
    """WAV (PCM 16/24/32 бит или float32, любое число каналов) → (float32 моно 16 кГц, 16000)."""
    import numpy as np
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("нужен WAV")
    fmt, raw, pos = None, b"", 12
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            raw = body
        pos += 8 + size + (size & 1)
    if not fmt:
        raise ValueError("в WAV нет описания формата")
    tag, ch, sr, _br, _ba, bits = fmt
    if tag == 3 and bits == 32:
        a = np.frombuffer(raw[: len(raw) // 4 * 4], dtype="<f4").astype(np.float32)
    elif bits == 16:
        a = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
    elif bits == 32:
        a = np.frombuffer(raw[: len(raw) // 4 * 4], dtype="<i4").astype(np.float32) / 2147483648.0
    elif bits == 24:
        b = np.frombuffer(raw[: len(raw) // 3 * 3], dtype=np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v & 0x800000, v - 0x1000000, v)
        a = v.astype(np.float32) / 8388608.0
    else:
        raise ValueError(f"неподдерживаемый WAV: {bits} бит")
    if ch > 1:
        a = a[: len(a) // ch * ch].reshape(-1, ch).mean(axis=1)
    if sr != 16000 and len(a):
        n = int(round(len(a) * 16000 / sr))
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    return a, 16000


def make_wav(samples, sr: int = 16000) -> bytes:
    """float32 моно → WAV PCM16 (для тестов и CI)."""
    import numpy as np
    a = np.clip(np.asarray(samples, dtype=np.float32), -1, 1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((a * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def pick_model(hw: dict) -> str:
    ram = float(hw.get("ram_gb") or 8)
    cores = int((hw.get("cpu_info") or {}).get("cores") or hw.get("cpu_cores") or os.cpu_count() or 4)
    return "turbo" if ram >= 12 and cores >= 6 else "small"


class Voice:
    """Whisper в отдельном процессе: падение torch не роняет приложение; выгружается после простоя."""

    def __init__(self, base_dir_fn: Callable[[], Path | None], cfg, hw_fn: Callable[[], dict],
                 token_fn: Callable[[], str] | None = None):
        self._base_dir_fn = base_dir_fn
        self.cfg = cfg
        self._hw_fn = hw_fn
        self._token_fn = token_fn or (lambda: "")
        self._lock = threading.Lock()
        self._proc = None
        self._log = None
        self._seq = 0
        self._last_use = 0.0
        self.state: dict[str, Any] = {"status": "idle", "message": ""}
        threading.Thread(target=self._idle_loop, daemon=True).start()

    def settings(self) -> dict:
        s = {**DEFAULTS, **(self.cfg.get("voice") or {})}
        if s["model"] not in ("auto", *MODELS):
            s["model"] = "auto"
        if s["language"] not in LANGS:
            s["language"] = "auto"
        return s

    def model_key(self) -> str:
        m = self.settings()["model"]
        return pick_model(self._hw_fn() or {}) if m == "auto" else m

    def model_dir(self, key: str | None = None) -> Path:
        base = self._base_dir_fn()
        if not base:
            from . import paths
            base = paths.appdata_dir()
        return Path(base) / "voice" / MODELS[key or self.model_key()]["repo"].split("/")[-1]

    def installed(self, key: str | None = None) -> bool:
        d = self.model_dir(key)
        return all((d / f).exists() for f in ("config.json", "model.safetensors", "tokenizer.json",
                                              "preprocessor_config.json"))

    def status(self) -> dict:
        key = self.model_key()
        st = dict(self.state)
        if st.get("status") == "downloading":
            d = self.model_dir(key)
            done = sum(p.stat().st_size for p in d.rglob("*") if p.is_file()) if d.exists() else 0
            st["done"] = done
            st["total"] = MODELS[key]["bytes"]
        return {**st, "model": key, "model_title": MODELS[key]["title"], "installed": self.installed(key),
                "size_mb": round(MODELS[key]["bytes"] / 1e6), "settings": self.settings(), "langs": LANGS,
                "models": {k: v["title"] for k, v in MODELS.items()},
                "loaded": bool(self._proc and self._proc.poll() is None and st.get("status") == "ready")}

    def _python(self) -> str:
        import sys
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
            return str(exe.parent / "python.exe")
        return str(exe)

    def _start(self):
        import subprocess
        if self._proc and self._proc.poll() is None:
            return self._proc
        from . import paths
        logdir = paths.logs_dir()
        logdir.mkdir(parents=True, exist_ok=True)
        self._log = open(logdir / "voice.log", "ab")
        env = dict(os.environ)
        pkg_parent = str(Path(__file__).resolve().parent.parent)
        env["PYTHONPATH"] = pkg_parent + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["PYTHONIOENCODING"] = "utf-8"
        kw: dict[str, Any] = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000 | 0x00004000  # CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS
        cmd = os.environ.get("GENSTUDIO_VOICE_WORKER")      # тесты: фейковый воркер
        argv = cmd.split() if cmd else [self._python(), "-s", "-X", "utf8", "-m", "genstudio.voice_worker"]
        self._proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._log,
                                      cwd=pkg_parent, env=env, **kw)
        return self._proc

    def _request(self, req: dict, timeout: float = 1800) -> dict:
        with self._lock:
            p = self._start()
            self._seq += 1
            req = {**req, "id": self._seq}
            try:
                p.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
                p.stdin.flush()
                while True:
                    line = p.stdout.readline()
                    if not line:
                        code = p.poll()
                        raise RuntimeError(f"процесс распознавания речи завершился (код {code}); "
                                           "подробности в logs\\voice.log")
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except ValueError:
                        continue
                    if "status" in msg:
                        self.state = {"status": msg["status"], "message": msg.get("message", "")}
                        continue
                    if msg.get("id") != req["id"]:
                        continue
                    if msg.get("ok"):
                        self.state = {"status": "ready", "message": ""}
                        return msg
                    raise RuntimeError(msg.get("error") or "ошибка распознавания")
            except Exception as e:  # noqa: BLE001
                log.error("голосовой ввод: %s", e)
                self.state = {"status": "error", "message": f"Голосовой ввод недоступен: {e}"}
                if p.poll() is not None:
                    self._proc = None
                raise
            finally:
                self._last_use = time.time()

    def transcribe(self, wav: bytes, language: str | None = None) -> dict:
        """WAV-байты → {"text", "language", "seconds"}. Блокирующий вызов (в пуле потоков сервера)."""
        audio, sr = read_wav(wav)        # проверка и приведение к 16 кГц моно ещё здесь
        if len(audio) < sr // 4:
            return {"text": "", "language": language or "auto", "seconds": 0.0}
        key = self.model_key()
        lang = language if language in LANGS else self.settings()["language"]
        fd, tmp = tempfile.mkstemp(suffix=".wav", prefix="gs_voice_")
        os.close(fd)
        try:
            Path(tmp).write_bytes(make_wav(audio, sr))
            t0 = time.time()
            msg = self._request({"op": "transcribe", "wav": tmp, "language": lang, "repo": MODELS[key]["repo"],
                                 "model_dir": str(self.model_dir(key)), "token": self._token_fn() or "",
                                 "total": MODELS[key]["bytes"]})
            return {"text": msg.get("text", ""), "language": msg.get("language") or lang,
                    "seconds": round(time.time() - t0, 2)}
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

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

    def _idle_loop(self) -> None:
        while True:
            time.sleep(30)
            mins = float(self.settings().get("unload_min") or 0)
            if mins > 0 and self._proc and self._last_use and time.time() - self._last_use > mins * 60 \
                    and not self._lock.locked():
                log.info("голосовой ввод: выгрузка после простоя")
                self.unload()
