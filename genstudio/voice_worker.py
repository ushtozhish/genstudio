"""Отдельный процесс голосового ввода (Whisper на процессоре): JSON-строки через stdin/stdout.

Запрос:  {"id": 1, "op": "transcribe", "wav": "<путь к WAV 16 кГц моно>", "language": "auto|ru|en|kk",
          "repo": "openai/whisper-large-v3-turbo", "model_dir": "...", "token": ""}
Ответ:   {"id": 1, "ok": true, "text": "...", "language": "ru"} | {"id": 1, "ok": false, "error": "..."}
Статусы: {"status": "downloading"|"loading"|"ready", "message": "...", "total": байт}
"""
from __future__ import annotations

import faulthandler
import json
import os
import sys
import traceback
from pathlib import Path

faulthandler.enable(file=sys.stderr, all_threads=True)
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ["CUDA_VISIBLE_DEVICES"] = ""  # всегда процессор: видеокарта остаётся генерации

from genstudio.voice import MODEL_FILES, read_wav  # noqa: E402

_out = sys.stdout
sys.stdout = sys.stderr


def send(obj: dict) -> None:
    _out.write(json.dumps(obj, ensure_ascii=False) + "\n")
    _out.flush()


def installed(d: Path) -> bool:
    return all((d / f).exists() for f in ("config.json", "model.safetensors", "tokenizer.json",
                                          "preprocessor_config.json"))


class Engine:
    def __init__(self):
        self.model = None
        self.proc = None
        self.dir: Path | None = None

    def ensure(self, repo: str, model_dir: str, token: str | None, total: int | None) -> None:
        d = Path(model_dir)
        if self.model is not None and self.dir == d:
            return
        if not installed(d):
            send({"status": "downloading", "message": "Скачиваю модель распознавания речи (один раз)…", "total": total})
            from huggingface_hub import snapshot_download
            d.mkdir(parents=True, exist_ok=True)
            snapshot_download(repo, local_dir=str(d), allow_patterns=list(MODEL_FILES), token=token or None)
        send({"status": "loading", "message": "Загружаю модель распознавания речи…"})
        import torch
        if not torch.cuda.is_available():
            torch.cuda.is_current_stream_capturing = lambda: False
        from transformers import WhisperForConditionalGeneration, WhisperProcessor
        torch.set_num_threads(max(1, min(8, os.cpu_count() or 4)))
        self.proc = WhisperProcessor.from_pretrained(str(d))
        self.model = WhisperForConditionalGeneration.from_pretrained(
            str(d), dtype=torch.float32, attn_implementation="sdpa").to("cpu").eval()
        self.dir = d
        send({"status": "ready", "message": ""})

    def transcribe(self, wav: str, language: str) -> tuple[str, str]:
        import numpy as np
        import torch
        audio, sr = read_wav(Path(wav).read_bytes())
        if not len(audio) or float(np.max(np.abs(audio))) < 1e-4:
            return "", language
        texts = []
        chunk = 28 * sr                     # окно Whisper — 30 с; режем с запасом
        lang = None if language in ("", "auto") else language
        detected = language
        for i in range(0, len(audio), chunk):
            part = audio[i:i + chunk]
            if len(part) < sr // 4:
                continue
            feats = self.proc(part, sampling_rate=sr, return_tensors="pt")
            kw = {"task": "transcribe", "max_new_tokens": 440}
            if lang:
                kw["language"] = lang
            with torch.inference_mode():
                ids = self.model.generate(feats.input_features, **kw)
            if lang is None:
                tok = self.proc.tokenizer.convert_ids_to_tokens(ids[0][:4].tolist())
                code = next((t.strip("<|>") for t in tok if len(t) in (6, 7) and t.startswith("<|") and t.strip("<|>").isalpha()), None)
                if code:
                    detected = code
            texts.append(self.proc.batch_decode(ids, skip_special_tokens=True)[0].strip())
        return " ".join(t for t in texts if t).strip(), detected


def main() -> int:
    eng = Engine()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        rid = req.get("id")
        if req.get("op") == "quit":
            break
        try:
            if req.get("op") == "ping":
                send({"id": rid, "ok": True, "text": "", "loaded": eng.model is not None})
                continue
            eng.ensure(req["repo"], req["model_dir"], req.get("token"), req.get("total"))
            text, lang = eng.transcribe(req["wav"], req.get("language") or "auto")
            send({"id": rid, "ok": True, "text": text, "language": lang})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            send({"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
