"""Фейковый воркер голосового ввода (тот же протокол, что genstudio.voice_worker): без Whisper —
отвечает длительностью и громкостью записи, чтобы проверить путь страница → сервер → процесс → текст."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from genstudio.voice import read_wav  # noqa: E402

out = sys.stdout
for line in sys.stdin:
    req = json.loads(line)
    if req.get("op") == "quit":
        break
    if req.get("op") == "ping":
        out.write(json.dumps({"id": req["id"], "ok": True, "text": ""}) + "\n"); out.flush(); continue
    out.write(json.dumps({"status": "loading", "message": "fake"}) + "\n")
    a, sr = read_wav(Path(req["wav"]).read_bytes())
    time.sleep(float(os.environ.get("FAKE_VOICE_DELAY", "0")))
    lang = req.get("language") or "auto"
    text = f"привет мир {len(a) / sr:.1f} с" if lang in ("auto", "ru") else f"hello world {len(a) / sr:.1f} s"
    out.write(json.dumps({"status": "ready", "message": ""}) + "\n")
    out.write(json.dumps({"id": req["id"], "ok": True, "text": text, "language": "ru" if lang == "auto" else lang},
                         ensure_ascii=False) + "\n")
    out.flush()
