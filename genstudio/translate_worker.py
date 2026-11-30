"""Отдельный процесс переводчика: JSON-строки через stdin/stdout.

Запрос:  {"id": 1, "op": "translate", "text": "...", "model_dir": "...", "token": ""}            (RU→EN целиком)
         {"id": 2, "op": "batch", "texts": [...], "repo": "Helsinki-NLP/opus-mt-en-ru", "model_dir": "..."}
Ответ:   {"id": 1, "ok": true, "text": "..."} | {"id": 2, "ok": true, "texts": [...]} | {"id": 1, "ok": false, "error": "..."}
Обе модели (ru-en и en-ru) могут быть загружены одновременно (≈300 МБ каждая).
Статусы: {"status": "downloading"|"loading"|"ready", "message": "..."}
"""
from __future__ import annotations

import faulthandler
import json
import os
import sys
import traceback

faulthandler.enable(file=sys.stderr, all_threads=True)
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")          # обычная HTTPS-загрузка без нативного xet
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ["CUDA_VISIBLE_DEVICES"] = ""  # переводчик всегда на процессоре, видеокарта остаётся движку

from genstudio.translator import REPO_ID, translate_text  # noqa: E402

_out = sys.stdout
sys.stdout = sys.stderr  # всё лишнее (print из библиотек) — в лог, а не в протокол


def send(obj: dict) -> None:
    _out.write(json.dumps(obj, ensure_ascii=False) + "\n")
    _out.flush()


def installed(d: Path) -> bool:
    return (d / "config.json").exists() and (d / "source.spm").exists() and \
        any((d / f).exists() for f in ("model.safetensors", "pytorch_model.bin"))


class Engine:
    def __init__(self):
        self.model = None
        self.tok = None
        self.dir: Path | None = None
        self.loaded: dict[str, tuple] = {}   # model_dir → (tok, model)

    def ensure(self, model_dir: str, token: str | None, repo: str = REPO_ID) -> None:
        d = Path(model_dir)
        if self.model is not None and self.dir == d:
            return
        if str(d) in self.loaded:
            self.tok, self.model = self.loaded[str(d)]
            self.dir = d
            return
        if not installed(d):
            what = "русский → английский" if repo == REPO_ID else "английский → русский"
            send({"status": "downloading", "message": f"Скачиваю переводчик {what} (≈300 МБ, один раз)…"})
            from huggingface_hub import HfApi, snapshot_download
            files = HfApi().list_repo_files(repo, token=token or None)
            weights = "model.safetensors" if "model.safetensors" in files else "pytorch_model.bin"
            allow = [f for f in files if f.endswith((".json", ".spm", ".txt"))] + [weights]
            d.mkdir(parents=True, exist_ok=True)
            snapshot_download(repo, local_dir=str(d), allow_patterns=allow, token=token or None)
        send({"status": "loading", "message": "Загружаю переводчик…"})
        print("worker: загрузка модели", flush=True)
        import torch
        # transformers на каждом шаге спрашивает torch.cuda.is_current_stream_capturing();
        # на машинах без драйвера NVIDIA CUDA-сборка torch падает на этом вызове (access violation).
        if not torch.cuda.is_available():
            torch.cuda.is_current_stream_capturing = lambda: False
        from transformers import MarianMTModel, MarianTokenizer
        torch.set_num_threads(max(1, min(8, os.cpu_count() or 4)))
        self.tok = MarianTokenizer.from_pretrained(str(d))
        self.model = MarianMTModel.from_pretrained(str(d), dtype=torch.float32, attn_implementation="eager").to("cpu").eval()
        self.dir = d
        self.loaded[str(d)] = (self.tok, self.model)
        send({"status": "ready", "message": ""})

    def batch(self, texts: list[str]) -> list[str]:
        import torch
        print(f"worker: перевод {len(texts)} кусков, torch {torch.__version__}, threads {torch.get_num_threads()}", flush=True)
        enc = self.tok(texts, return_tensors="pt", padding=True, truncation=True, max_length=512)
        with torch.inference_mode():
            out = self.model.generate(**enc, num_beams=4, max_new_tokens=512)
        return self.tok.batch_decode(out, skip_special_tokens=True)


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
            eng.ensure(req["model_dir"], req.get("token"), req.get("repo") or REPO_ID)
            if req.get("op") == "batch":
                texts = [str(t) for t in req.get("texts") or []]
                send({"id": rid, "ok": True, "texts": eng.batch(texts) if texts else []})
            else:
                send({"id": rid, "ok": True, "text": translate_text(req.get("text") or "", eng.batch)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            send({"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
