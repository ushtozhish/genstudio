"""История генераций: %APPDATA%\\GenStudio\\history.json."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

from . import paths

MAX_ITEMS = 1000


class History:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else paths.history_path()
        self._lock = threading.Lock()
        try:
            self.items: list[dict] = json.loads(self.path.read_text("utf-8"))
            if not isinstance(self.items, list):
                self.items = []
        except (OSError, ValueError):
            self.items = []

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, self.path)

    def add(self, entry: dict) -> dict:
        with self._lock:
            entry.setdefault("id", uuid.uuid4().hex[:12])
            entry.setdefault("ts", time.time())
            self.items.insert(0, entry)
            del self.items[MAX_ITEMS:]
            self._save()
            return entry

    def get(self, hid: str) -> dict | None:
        for it in self.items:
            if it.get("id") == hid:
                return it
        return None

    def list(self, limit: int = 200, offset: int = 0) -> list[dict]:
        with self._lock:
            res = []
            for it in self.items[offset:offset + limit]:
                it = dict(it)
                it["exists"] = any(Path(o["path"]).exists() for o in it.get("outputs", []))
                res.append(it)
            return res

    def delete(self, hid: str, delete_files: bool = False) -> bool:
        with self._lock:
            for i, it in enumerate(self.items):
                if it.get("id") == hid:
                    if delete_files:
                        for o in it.get("outputs", []):
                            try:
                                Path(o["path"]).unlink()
                            except OSError:
                                pass
                    self.items.pop(i)
                    self._save()
                    return True
        return False

    def output_paths(self) -> set[str]:
        return {os.path.normcase(os.path.abspath(o["path"])) for it in self.items for o in it.get("outputs", [])}
