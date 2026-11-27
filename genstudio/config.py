"""Конфиг приложения: %APPDATA%\\GenStudio\\config.json (атомарная запись, потокобезопасно)."""
from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from . import paths

DEFAULTS: dict[str, Any] = {
    "version": 1,
    "setup_done": False,
    "models_dir": "",            # основная папка моделей (структура ComfyUI)
    "output_dir": "",            # папка результатов
    "extra_model_dirs": [],      # [{"path": "...", "layout": "comfyui"|"forge"|"flat"}]
    "attached_dirs": {},         # {"<dir type>": ["<abs folder>", ...]} — папки файлов, подключённых на месте
    "installed": {},             # {file_id: {"path","source","etag","commit","size","installed_at"}}
    "manual_files": [],          # [{"path","dir","name"}] — нераспознанные файлы с ручным типом
    "custom_models": [],         # [{"id","name","path","base_model_id","dir","comfy_name"}] — свои веса (Civitai и т.п.)
    "selected_variants": {},     # {model_id: variant_id}
    "download_queue": [],        # [file_id, ...] — незавершённые загрузки (докачка при запуске)
    "paused": [],                # [file_id, ...]
    "calibration": {},           # данные estimator.update_calibration
    "catalog_url": "",
    "hf_token": "",
    "updates": {"files": {}, "engine": {}, "last_check": 0},
    "engine_port": 8188,
    "engine_args": [],
    "ui": {},                    # последние настройки экрана «Создать»
}


class Config:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else paths.config_path()
        self._lock = threading.RLock()
        self.exists = self.path.exists()
        self.data: dict[str, Any] = copy.deepcopy(DEFAULTS)
        if self.exists:
            try:
                loaded = json.loads(self.path.read_text("utf-8"))
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except (OSError, ValueError):
                # повреждённый файл — сохраняем копию и начинаем заново
                try:
                    self.path.replace(self.path.with_suffix(f".broken-{int(time.time())}.json"))
                except OSError:
                    pass
                self.exists = False
        for k, v in DEFAULTS.items():
            if k not in self.data:
                self.data[k] = copy.deepcopy(v)

    # --- доступ ---
    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return copy.deepcopy(self.data.get(key, default))

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def set(self, key: str, value: Any, save: bool = True) -> None:
        with self._lock:
            self.data[key] = value
            if save:
                self.save()

    def update(self, values: dict[str, Any], save: bool = True) -> None:
        with self._lock:
            self.data.update(values)
            if save:
                self.save()

    def mutate(self, fn) -> Any:
        """fn(data) меняет словарь на месте; затем сохранение."""
        with self._lock:
            res = fn(self.data)
            self.save()
            return res

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data)

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), "utf-8")
            os.replace(tmp, self.path)
            self.exists = True

    # --- удобные свойства ---
    @property
    def models_dir(self) -> Path | None:
        v = self.get("models_dir")
        return Path(v) if v else None

    @property
    def output_dir(self) -> Path:
        v = self.get("output_dir")
        return Path(v) if v else paths.default_output_dir()
