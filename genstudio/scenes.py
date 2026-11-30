"""«Сцена» (порт «Превиз Omni»): проекты на диске вместо базы артефакта claude.ai.

Раскладка (по умолчанию <appdata>/scenes, меняется в настройках — `cfg.scenes_dir`):
    <root>/<project>/project.json         — meta: title, activeClip, activeStamp, assets[...]  (как project/meta)
    <root>/<project>/clips/<id>.json      — блок: order, title, summary, text, textAt, scene (JSON-строка),
                                            prompt, from, updatedAt (ISO-строка), thread, note, noteAt, shots{...}
    <root>/<project>/log.jsonl            — журнал (collection 'log')
    <root>/<project>/export/              — рабочая папка экспорта по умолчанию (папки «Блок N …»)
Схема та же, что у ArtifactData превиза (`clips/<id>`, `project/meta`), поэтому данные переносятся как есть.
Запись атомарная (tmp → replace); проект целиком — портативная папка (её можно копировать/архивировать).
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import paths

_ID = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")
_lock = threading.RLock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def safe_id(s: str) -> str:
    s = str(s or "")
    if not _ID.match(s):
        raise ValueError(f"недопустимое имя: {s!r}")
    return s


_TR = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяәғқңөұүһі",
               ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u",
                "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya", "a", "g", "q", "n", "o", "u", "u", "h", "i"]))


def slug(title: str) -> str:
    """Имя папки проекта: латиница (транслит), цифры, _ и -."""
    t = "".join(_TR.get(ch, ch) for ch in str(title or "").lower())
    t = re.sub(r"[^a-z0-9\-]+", "_", t).strip("_")[:40]
    return t or "project"


def _write_json(p: Path, data: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, p)


def _read_json(p: Path, default=None):
    try:
        return json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return default


class Scenes:
    def __init__(self, cfg):
        self.cfg = cfg

    # ---------- папки
    def root(self) -> Path:
        v = self.cfg.get("scenes_dir") if self.cfg else None
        p = Path(v) if v else paths.appdata_dir() / "scenes"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def pdir(self, project: str) -> Path:
        return self.root() / safe_id(project)

    def export_dir(self, project: str) -> Path:
        meta = self.meta(project) or {}
        p = Path(meta["exportDir"]) if meta.get("exportDir") else self.pdir(project) / "export"
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ---------- проекты
    def projects(self) -> list[dict]:
        out = []
        for d in sorted(self.root().iterdir()) if self.root().exists() else []:
            if d.is_dir() and (d / "project.json").exists() and _ID.match(d.name):
                m = _read_json(d / "project.json", {}) or {}
                n = len(list((d / "clips").glob("*.json"))) if (d / "clips").exists() else 0
                out.append({"id": d.name, "title": m.get("title") or d.name, "clips": n,
                            "updatedAt": m.get("updatedAt") or ""})
        out.sort(key=lambda x: x["updatedAt"], reverse=True)
        return out

    def create(self, title: str, clips: dict | None = None, meta: dict | None = None) -> str:
        with _lock:
            base = slug(title)
            pid, i = base, 1
            while (self.root() / pid).exists():
                i += 1
                pid = f"{base}_{i}"
            m = {"title": title or "Новый проект", "activeClip": "", "activeStamp": "", "assets": [],
                 **(meta or {}), "updatedAt": now_iso()}
            _write_json(self.root() / pid / "project.json", m)
            for cid, c in (clips or {}).items():
                self.set_doc(pid, f"clips/{cid}", c)
            return pid

    def meta(self, project: str) -> dict | None:
        return _read_json(self.pdir(project) / "project.json")

    def clips(self, project: str) -> dict[str, dict]:
        d = self.pdir(project) / "clips"
        out = {}
        if d.exists():
            for f in d.glob("*.json"):
                c = _read_json(f)
                if isinstance(c, dict):
                    out[f.stem] = c
        return out

    def snapshot(self, project: str) -> dict:
        if not (self.pdir(project) / "project.json").exists():
            raise FileNotFoundError("Проект не найден")
        return {"meta": self.meta(project) or {}, "clips": self.clips(project),
                "export_dir": str(self.export_dir(project))}

    # ---------- документы (как ArtifactData: doc(path).set / update)
    def _doc_path(self, project: str, path: str) -> Path:
        parts = str(path).strip("/").split("/")
        if parts == ["project", "meta"]:
            return self.pdir(project) / "project.json"
        if len(parts) == 2 and parts[0] == "clips":
            return self.pdir(project) / "clips" / (safe_id(parts[1]) + ".json")
        raise ValueError(f"неизвестный документ: {path}")

    def get_doc(self, project: str, path: str) -> dict | None:
        return _read_json(self._doc_path(project, path))

    def set_doc(self, project: str, path: str, data: dict, merge: bool = False) -> dict:
        if not isinstance(data, dict):
            raise ValueError("документ должен быть объектом")
        with _lock:
            p = self._doc_path(project, path)
            cur = (_read_json(p, {}) or {}) if merge else {}
            new = {**cur, **data}
            if isinstance(new.get("updatedAt"), (int, float)):   # урок превиза: только ISO-строка
                new["updatedAt"] = datetime.fromtimestamp(new["updatedAt"] / 1000, timezone.utc).isoformat()
            _write_json(p, new)
            if not str(path).startswith("project/"):
                mp = self.pdir(project) / "project.json"
                m = _read_json(mp, {}) or {}
                m["updatedAt"] = now_iso()
                _write_json(mp, m)
            return new

    def delete_doc(self, project: str, path: str) -> None:
        p = self._doc_path(project, path)
        if p.exists() and p.name != "project.json":
            p.unlink()

    def log(self, project: str, data: dict) -> None:
        p = self.pdir(project) / "log.jsonl"
        with _lock, open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({**data, "at": data.get("at") or now_iso()}, ensure_ascii=False) + "\n")

    # ---------- файлы экспорта (замена помощника host:previz-files)
    def write_files(self, project: str, files: list[dict], root: str | None = None) -> list[str]:
        """[{path: 'Блок 1 …/имя.png', base64, append}] → в рабочую папку проекта. Пути только внутри неё."""
        base = Path(root) if root else self.export_dir(project)
        base.mkdir(parents=True, exist_ok=True)
        rb = base.resolve()
        written = []
        for f in files or []:
            rel = str(f.get("path") or "").replace("\\", "/")
            if rel.startswith("/"):
                raise ValueError(f"недопустимый путь: {rel!r}")
            rel = rel.strip("/")
            if not rel or any(x in ("..", "") for x in rel.split("/")) or ":" in rel:
                raise ValueError(f"недопустимый путь: {rel!r}")
            dest = (base / rel).resolve()
            if rb not in dest.parents:
                raise ValueError(f"путь вне рабочей папки: {rel!r}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = base64.b64decode(f.get("base64") or "")
            with open(dest, "ab" if f.get("append") else "wb") as fh:
                fh.write(data)
            written.append(str(dest))
        return written

    # ---------- экспорт / импорт проекта zip
    def export_zip(self, project: str) -> bytes:
        import io
        import zipfile
        buf = io.BytesIO()
        d = self.pdir(project)
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(d.rglob("*")):
                if f.is_file() and "export" not in f.relative_to(d).parts[:1]:
                    z.write(f, f"{project}/{f.relative_to(d).as_posix()}")
        return buf.getvalue()

    def import_data(self, data: dict, title: str | None = None) -> str:
        """Перенос из превиза-артефакта: {meta: {...}, clips: {id: {...}}} (или {"project/meta":…, "clips/<id>":…})."""
        meta, clips = dict(data.get("meta") or {}), dict(data.get("clips") or {})
        for k, v in data.items():
            if k == "project/meta" and isinstance(v, dict):
                meta = v
            elif k.startswith("clips/") and isinstance(v, dict):
                clips[k.split("/", 1)[1]] = v
        for cid in list(clips):
            safe_id(cid)
        return self.create(title or meta.get("title") or "Импорт", clips, meta)


def stamp() -> float:
    return time.time()
