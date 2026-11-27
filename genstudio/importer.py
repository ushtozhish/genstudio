"""Импорт уже скачанных моделей: сканирование папок, сопоставление с каталогом,
подключение на месте / перемещение / копирование, ручное назначение типа, LoRA и свои веса."""
from __future__ import annotations

import json
import os
import shutil
import struct
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .config import Config
from .modelpaths import MODEL_EXTS, SUBDIR_TYPES, detect_layout
from .models import GB, ModelManager, size_matches

SKIP_DIRS = {"$recycle.bin", "system volume information", "windows", "program files", "program files (x86)",
             "programdata", "appdata", ".git", "__pycache__", "node_modules", "site-packages", "python_embeded"}
MAX_FILES = 20000


def read_safetensors_header(path: Path, limit: int = 64 * 1024 * 1024) -> dict | None:
    try:
        with open(path, "rb") as fh:
            raw = fh.read(8)
            if len(raw) < 8:
                return None
            n = struct.unpack("<Q", raw)[0]
            if n <= 0 or n > limit:
                return None
            return json.loads(fh.read(n).decode("utf-8", "replace"))
    except (OSError, ValueError, struct.error):
        return None


def guess_type(path: Path, size: int) -> tuple[str | None, str]:
    """(тип папки ComfyUI или None, пояснение)."""
    for parent in list(path.parents)[:4]:
        t = SUBDIR_TYPES.get(parent.name.lower())
        if t:
            return t, f"по папке «{parent.name}»"
    name = path.name.lower()
    if path.suffix.lower() == ".safetensors":
        h = read_safetensors_header(path)
        if h:
            meta = h.get("__metadata__") or {}
            keys = [k for k in h if k != "__metadata__"]
            if meta.get("ss_network_module") or any(("lora_" in k or ".lora_a" in k.lower() or "lora_down" in k
                                                     or ".lokr_" in k or ".hada_" in k) for k in keys[:4000]):
                return "loras", "LoRA (по содержимому)"
            ks = keys
            if any(k.startswith("model.diffusion_model.") for k in ks) and any(
                    k.startswith(("first_stage_model.", "vae.")) for k in ks):
                return "checkpoints", "чекпойнт целиком (по содержимому)"
            if any(k.startswith(("decoder.", "encoder.")) and "conv" in k for k in ks) and size < 3 * GB \
                    and not any("blocks." in k and "attn" in k and k.startswith("blocks.") for k in ks):
                return "vae", "VAE (по содержимому)"
            if any(k.startswith(("encoder.block.", "shared.weight", "text_model.", "model.layers.",
                                 "model.embed_tokens", "encoder.embed_tokens")) for k in ks):
                return "text_encoders", "текстовый энкодер (по содержимому)"
            if any(k.startswith(("vision_model.", "visual.")) for k in ks):
                return "clip_vision", "CLIP Vision (по содержимому)"
            if any(k.startswith(("blocks.", "double_blocks.", "single_blocks.", "transformer_blocks.",
                                 "joint_blocks.", "model.diffusion_model.", "layers.", "transformer.")) for k in ks):
                return "diffusion_models", "основная модель (по содержимому)"
    if path.suffix.lower() == ".gguf":
        if any(t in name for t in ("umt5", "t5xxl", "qwen", "llama", "clip", "gemma", "mistral")):
            return "text_encoders", "по имени файла"
        return "diffusion_models", "по имени файла"
    if "lora" in name:
        return "loras", "по имени файла"
    if "vae" in name:
        return "vae", "по имени файла"
    return None, ""


class FileJob:
    def __init__(self, src: Path, dest: Path, action: str, title: str):
        self.id = uuid.uuid4().hex[:10]
        self.src, self.dest, self.action, self.title = src, dest, action, title
        self.total = src.stat().st_size if src.exists() else 0
        self.done = 0
        self.status = "running"
        self.error = ""

    def as_dict(self):
        return {"id": self.id, "src": str(self.src), "dest": str(self.dest), "action": self.action,
                "title": self.title, "total": self.total, "done": self.done, "status": self.status,
                "error": self.error}


class Importer:
    def __init__(self, cfg: Config, mm: ModelManager, on_change=None, on_paths_changed=None):
        self.cfg = cfg
        self.mm = mm
        self.on_change = on_change or (lambda: None)
        self.on_paths_changed = on_paths_changed or (lambda: None)
        self.jobs: dict[str, FileJob] = {}
        self._lock = threading.Lock()

    # ---------- сканирование ----------
    def scan(self, folders: list[str]) -> dict[str, Any]:
        files = self.mm.files()
        by_name: dict[str, list[str]] = {}
        for fid, f in files.items():
            by_name.setdefault(Path(f["filename"]).name.lower(), []).append(fid)
        installed = self.cfg.get("installed") or {}
        inst_paths = {os.path.normcase(str(Path(r["path"]).resolve())) for r in installed.values() if r.get("path")}
        custom_paths = {os.path.normcase(str(Path(c["path"]).resolve())) for c in self.cfg.get("custom_models") or []}
        lora_paths = {os.path.normcase(str(Path(l["path"]).resolve())) for l in self.mm.list_loras()}
        matched, unknown, loras, errors = [], [], [], []
        seen = set()
        count = 0
        for folder in folders:
            root = Path(folder)
            if not root.is_dir():
                errors.append(f"Папка не найдена: {folder}")
                continue
            for dirpath, dirnames, fnames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
                for fn in fnames:
                    if not fn.lower().endswith(MODEL_EXTS) or fn.endswith(".part"):
                        continue
                    p = Path(dirpath) / fn
                    key = os.path.normcase(str(p.resolve()))
                    if key in seen:
                        continue
                    seen.add(key)
                    count += 1
                    if count > MAX_FILES:
                        errors.append("Слишком много файлов — показаны первые 20000")
                        break
                    try:
                        size = p.stat().st_size
                    except OSError:
                        continue
                    if size < 1024 * 1024 and not fn.lower().endswith(".gguf"):
                        continue  # не веса
                    entry = {"path": str(p), "name": fn, "size": size, "size_gb": round(size / GB, 2),
                             "already": key in inst_paths or key in custom_paths}
                    cands = by_name.get(fn.lower(), [])
                    hit = None
                    for fid in cands:
                        ok = size_matches(files[fid], size)
                        if ok is not False:
                            hit = (fid, ok)
                            break
                    if hit:
                        fid, ok = hit
                        f = files[fid]
                        entry.update({"file_id": fid, "dir": f.get("dir"), "size_ok": ok,
                                      "models": self._models_using(fid),
                                      "installed": self.mm.is_installed(fid)})
                        matched.append(entry)
                        continue
                    if cands:
                        entry["note"] = "Имя совпало с каталогом, но размер другой (другая версия или повреждён)"
                        entry["file_id_hint"] = cands[0]
                    t, why = guess_type(p, size)
                    entry["guess"] = t
                    entry["guess_reason"] = why
                    if t == "loras":
                        entry["already"] = entry["already"] or key in lora_paths
                        loras.append(entry)
                    else:
                        unknown.append(entry)
        return {"matched": matched, "unknown": unknown, "loras": loras, "errors": errors,
                "scanned": count}

    def _models_using(self, fid: str) -> list[str]:
        res = []
        for m in self.mm.catalog().get("models", []):
            for v in m.get("variants") or []:
                if fid in (v.get("files") or []):
                    res.append(m.get("name", m["id"]))
                    break
        return res

    # ---------- применение ----------
    def apply(self, items: list[dict]) -> dict:
        """items: [{path, kind: catalog|manual|lora|custom, file_id?, dir?, base_model_id?, name?,
                    action: attach|move|copy}]"""
        res = {"attached": 0, "jobs": [], "errors": []}
        md = self.cfg.models_dir
        paths_changed = False
        for it in items:
            try:
                p = Path(it["path"])
                if not p.is_file():
                    raise FileNotFoundError(f"Нет файла: {p}")
                kind = it.get("kind", "catalog")
                action = it.get("action", "attach")
                if kind == "catalog":
                    f = self.mm.files().get(it["file_id"])
                    if not f:
                        raise KeyError(f"Неизвестный файл каталога: {it['file_id']}")
                    dir_type = f.get("dir", "diffusion_models")
                    dest_name = Path(f["filename"]).name
                elif kind == "lora":
                    dir_type, dest_name = "loras", p.name
                else:
                    dir_type, dest_name = it.get("dir") or "diffusion_models", p.name
                if action in ("move", "copy") and not md:
                    raise RuntimeError("Сначала выберите основную папку моделей")
                if action == "attach":
                    if self.mm.comfy_name(p, dir_type) is None:
                        if self.mm.attach_folder(dir_type, str(p.parent)):
                            paths_changed = True
                    self._register(it, kind, p, dir_type, "import")
                    res["attached"] += 1
                else:
                    dest = md / dir_type / dest_name
                    if dest.resolve() == p.resolve():
                        self._register(it, kind, p, dir_type, "import")
                        res["attached"] += 1
                        continue
                    if dest.exists():
                        raise FileExistsError(f"В папке моделей уже есть {dest.name}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    job = FileJob(p, dest, action, dest_name)
                    with self._lock:
                        self.jobs[job.id] = job
                    threading.Thread(target=self._run_job, args=(job, it, kind, dir_type), daemon=True).start()
                    res["jobs"].append(job.id)
            except Exception as e:  # noqa: BLE001
                res["errors"].append(f"{Path(it.get('path', '?')).name}: {e}")
        if paths_changed:
            self.mm.write_extra_paths()
            self.on_paths_changed()
        self.on_change()
        return res

    def _register(self, it: dict, kind: str, path: Path, dir_type: str, source: str) -> None:
        if kind == "catalog":
            self.mm.mark_installed(it["file_id"], path, source)
        elif kind == "custom":
            self.mm.add_custom_model(str(path), it["base_model_id"], it.get("name", ""), dir_type)
        elif kind == "manual":
            rec = {"path": str(path), "dir": dir_type, "name": path.name}
            self.cfg.mutate(lambda d: d.setdefault("manual_files", []).append(rec))
        # LoRA: достаточно, чтобы файл лежал в зарегистрированной папке loras

    def _run_job(self, job: FileJob, it: dict, kind: str, dir_type: str) -> None:
        try:
            same_drive = False
            if job.action == "move":
                try:
                    os.replace(job.src, job.dest)
                    same_drive = True
                except OSError:
                    same_drive = False
            if not same_drive:
                tmp = job.dest.with_name(job.dest.name + ".part")
                with open(job.src, "rb") as fi, open(tmp, "wb") as fo:
                    while True:
                        buf = fi.read(8 * 1024 * 1024)
                        if not buf:
                            break
                        fo.write(buf)
                        job.done += len(buf)
                        self._tick()
                shutil.copystat(job.src, tmp)
                os.replace(tmp, job.dest)
                if job.action == "move":
                    job.src.unlink()
            job.done = job.total
            self._register(it, kind, job.dest, dir_type, "import")
            job.status = "done"
        except Exception as e:  # noqa: BLE001
            job.status = "error"
            job.error = str(e)
        self.on_change()

    _last_tick = 0.0

    def _tick(self):
        now = time.monotonic()
        if now - self._last_tick > 0.5:
            self._last_tick = now
            self.on_change()

    def status(self) -> list[dict]:
        with self._lock:
            return [j.as_dict() for j in self.jobs.values()]

    # ---------- папки моделей других программ ----------
    def add_extra_folder(self, folder: str) -> dict:
        p = Path(folder).resolve()
        if not p.is_dir():
            raise FileNotFoundError(f"Папка не найдена: {folder}")
        layout, types = detect_layout(p)
        if layout == "flat":
            # обычная папка — сканируем и подключаем то, что узнали
            scan = self.scan([str(p)])
            items = [{"path": m["path"], "kind": "catalog", "file_id": m["file_id"], "action": "attach"}
                     for m in scan["matched"] if not m["installed"]]
            items += [{"path": l["path"], "kind": "lora", "action": "attach"} for l in scan["loras"]]
            r = self.apply(items)
            return {"layout": "flat", "attached": r["attached"], "matched": len(scan["matched"]),
                    "unknown": scan["unknown"]}
        rec = {"path": str(p), "layout": layout, "types": types}
        def fn(d):
            lst = [e for e in d.setdefault("extra_model_dirs", []) if e.get("path") != str(p)]
            lst.append(rec)
            d["extra_model_dirs"] = lst
        self.cfg.mutate(fn)
        self.mm.write_extra_paths()
        scan = self.scan([str(p)])
        n = 0
        for m in scan["matched"]:
            if not m["installed"]:
                self.mm.mark_installed(m["file_id"], m["path"], "extra")
                n += 1
        self.on_paths_changed()
        self.on_change()
        return {"layout": layout, "types": {k: len(v) for k, v in types.items()}, "attached": n,
                "matched": len(scan["matched"]), "unknown": scan["unknown"]}

    def remove_extra_folder(self, folder: str) -> None:
        p = str(Path(folder).resolve())
        def fn(d):
            d["extra_model_dirs"] = [e for e in d.get("extra_model_dirs", []) if e.get("path") != p]
            inst = d.get("installed", {})
            for fid in list(inst):
                if inst[fid].get("source") == "extra" and os.path.normcase(inst[fid]["path"]).startswith(os.path.normcase(p)):
                    inst.pop(fid)
        self.cfg.mutate(fn)
        self.mm.write_extra_paths()
        self.on_paths_changed()
        self.on_change()
