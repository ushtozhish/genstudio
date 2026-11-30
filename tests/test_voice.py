"""«Голосовой ввод»: разбор WAV (форматы, каналы, частота), протокол воркера, эндпоинты, выбор модели."""
import asyncio
import io
import struct
import sys
import wave
from pathlib import Path

import numpy as np

from genstudio import voice as V
from test_e2e import Ctx

HERE = Path(__file__).resolve().parent


def _wav(samples, sr, ch=1, bits=16, float_=False):
    a = np.asarray(samples, dtype=np.float32)
    if ch > 1:
        a = np.repeat(a[:, None], ch, axis=1).reshape(-1)
    if float_:
        raw = a.astype("<f4").tobytes()
        fmt = struct.pack("<HHIIHH", 3, ch, sr, sr * ch * 4, ch * 4, 32)
        return (b"RIFF" + struct.pack("<I", 36 + len(raw)) + b"WAVE" + b"fmt " + struct.pack("<I", 16) + fmt
                + b"data" + struct.pack("<I", len(raw)) + raw)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(bits // 8)
        w.setframerate(sr)
        if bits == 16:
            w.writeframes((a * 32767).astype("<i2").tobytes())
        else:
            w.writeframes((a * 2147483647).astype("<i4").tobytes())
    return buf.getvalue()


def test_read_wav_formats():
    t = np.linspace(0, 1, 48000, endpoint=False)
    tone = 0.5 * np.sin(2 * np.pi * 440 * t)
    for kw in ({}, {"ch": 2}, {"bits": 32}, {"float_": True}):
        a, sr = V.read_wav(_wav(tone, 48000, **kw))
        assert sr == 16000 and abs(len(a) - 16000) <= 1, kw
        assert 0.45 < float(np.max(np.abs(a))) < 0.55, kw                  # громкость сохранена
    a, sr = V.read_wav(V.make_wav(tone[:16000], 16000))
    assert len(a) == 16000
    for bad in (b"", b"RIFF0000WAVEjunk", b"OggS" + b"\0" * 40):
        try:
            V.read_wav(bad)
            raise AssertionError("ожидалась ошибка")
        except ValueError:
            pass


def test_pick_model():
    assert V.pick_model({"ram_gb": 16, "cpu_info": {"cores": 6}}) == "turbo"   # ноутбук Ryzen 5 5625U, 16 ГБ
    assert V.pick_model({"ram_gb": 8, "cpu_info": {"cores": 4}}) == "small"
    assert V.MODELS["turbo"]["repo"] == "openai/whisper-large-v3-turbo"
    assert "model.safetensors" in V.MODEL_FILES and "tokenizer.json" in V.MODEL_FILES


def test_voice_endpoints(env, monkeypatch):
    monkeypatch.setenv("GENSTUDIO_VOICE_WORKER", f"{sys.executable} {HERE / 'fake_voice_worker.py'}")

    async def main():
        async with Ctx() as c:
            await c.start(env)
            st = await c.api("/api/voice/status")
            assert st["model"] == "turbo" and not st["installed"] and st["settings"]["auto_stop"] == 2.0
            st = await c.api("/api/voice/settings", {"model": "small", "language": "ru", "auto_stop": 3, "unload_min": 5})
            assert st["model"] == "small" and st["settings"]["language"] == "ru" and st["settings"]["auto_stop"] == 3
            wav = _wav(0.3 * np.sin(np.linspace(0, 2000, 24000 * 2)), 24000)
            async with c.http.post(c.base + "/api/voice/transcribe?lang=auto", data=wav,
                                   headers={"Content-Type": "audio/wav"}) as r:
                j = await r.json()
            assert j["ok"] and j["data"]["text"] == "привет мир 2.0 с" and j["data"]["language"] == "ru"
            async with c.http.post(c.base + "/api/voice/transcribe?lang=en", data=wav) as r:
                assert (await r.json())["data"]["text"] == "hello world 2.0 s"
            async with c.http.post(c.base + "/api/voice/transcribe", data=b"not a wav") as r:
                j = await r.json()
            assert not j["ok"] and "Не удалось прочитать запись" in j["error"]
            async with c.http.post(c.base + "/api/voice/transcribe", data=_wav(np.zeros(800), 16000)) as r:
                assert (await r.json())["data"]["text"] == ""                       # слишком короткая — пусто
            assert (await c.api("/api/voice/status"))["loaded"]
            await c.api("/api/voice/unload", {})
            assert not (await c.api("/api/voice/status"))["loaded"]
    asyncio.run(main())


def test_real_worker_protocol(tmp_path):
    """Настоящий genstudio.voice_worker стартует, отвечает на ping и сообщает понятную ошибку без модели (без сети)."""
    import json
    import os
    import subprocess
    env = dict(os.environ, PYTHONPATH=str(HERE.parent), HF_HUB_OFFLINE="1")
    p = subprocess.Popen([sys.executable, "-m", "genstudio.voice_worker"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(HERE.parent), env=env)
    wav = tmp_path / "a.wav"
    wav.write_bytes(V.make_wav(np.zeros(16000), 16000))
    reqs = [{"id": 1, "op": "ping"},
            {"id": 2, "op": "transcribe", "wav": str(wav), "language": "ru", "repo": "openai/whisper-small",
             "model_dir": str(tmp_path / "nomodel"), "total": 1}, {"op": "quit"}]
    out, _ = p.communicate("\n".join(json.dumps(r) for r in reqs).encode() + b"\n", timeout=120)
    msgs = [json.loads(x) for x in out.decode().splitlines() if x.strip()]
    assert msgs[0] == {"id": 1, "ok": True, "text": "", "loaded": False}
    assert any(m.get("status") == "downloading" for m in msgs)
    last = [m for m in msgs if m.get("id") == 2][0]
    assert last["ok"] is False and last["error"]                              # без сети — ошибка, не падение
