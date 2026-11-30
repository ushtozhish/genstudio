"""Расположение файлов приложения, движка и пользовательских данных.

Раскладка установки (её создаёт установщик):
    <install>\\app\\genstudio\\            — этот пакет
    <install>\\engine\\python_embeded\\    — встроенный Python портативного ComfyUI
    <install>\\engine\\ComfyUI\\           — ComfyUI
    <install>\\engine\\update\\update_comfyui.bat
Переопределения (для тестов/разработки): GENSTUDIO_INSTALL_DIR, GENSTUDIO_ENGINE_DIR,
GENSTUDIO_APPDATA.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

IS_WINDOWS = os.name == "nt"
PKG_DIR = Path(__file__).resolve().parent
UI_DIR = PKG_DIR / "ui"


def install_dir() -> Path:
    env = os.environ.get("GENSTUDIO_INSTALL_DIR") or os.environ.get("GENSTUDIO_HOME")
    if env:
        return Path(env).resolve()
    # <install>/app/genstudio/paths.py -> parents[2] == <install>
    return PKG_DIR.parents[1]


def engine_info() -> dict:
    """%APPDATA%\\GenStudio\\engine.json (пишет установщик: flavor, engine_dir, extra_args, env, ...)."""
    import json
    try:
        d = json.loads((appdata_dir() / "engine.json").read_text("utf-8-sig"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def engine_dir() -> Path:
    env = os.environ.get("GENSTUDIO_ENGINE_DIR")
    if env:
        return Path(env).resolve()
    ed = engine_info().get("engine_dir")
    if ed and Path(ed).is_dir():
        return Path(ed)
    return install_dir() / "engine"


def engine_python() -> Path:
    base = engine_dir() / "python_embeded"
    for name in (("python.exe",) if IS_WINDOWS else ("python", "python3", "python.exe")):
        p = base / name
        if p.exists():
            return p
    return base / ("python.exe" if IS_WINDOWS else "python")


def comfy_dir() -> Path:
    return engine_dir() / "ComfyUI"


def update_bat() -> Path:
    return engine_dir() / "update" / "update_comfyui.bat"


def appdata_dir() -> Path:
    env = os.environ.get("GENSTUDIO_APPDATA")
    if env:
        p = Path(env)
    elif IS_WINDOWS:
        p = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "GenStudio"
    else:
        p = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "GenStudio"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return appdata_dir() / "config.json"


def extra_paths_yaml() -> Path:
    return appdata_dir() / "extra_model_paths.yaml"


def logs_dir() -> Path:
    p = appdata_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def inputs_dir() -> Path:
    p = appdata_dir() / "inputs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def history_path() -> Path:
    return appdata_dir() / "history.json"


def remote_catalog_cache() -> Path:
    return appdata_dir() / "catalog_remote.json"


def icon_path() -> Path:
    return UI_DIR / ("icon.ico" if IS_WINDOWS else "icon.png")


def default_output_dir() -> Path:
    home = Path.home()
    videos = home / "Videos"
    base = videos if videos.exists() else home
    return base / "GenStudio"


def frozen() -> bool:
    return getattr(sys, "frozen", False)


# ---------- входные файлы: загруженные (токен = имя в inputs) и результаты из «Задач» без копирования ----------
OUTPUT_TOKEN = "out:"


def output_token(path: Path | str, output_dir: Path | str) -> str | None:
    """Файл из папки результатов → токен «out:<путь относительно папки, через />» (или None, если файл вне её)."""
    try:
        rel = Path(path).resolve().relative_to(Path(output_dir).resolve())
    except (ValueError, OSError):
        return None
    return OUTPUT_TOKEN + rel.as_posix() if rel.parts else None


def output_rel(token: str) -> str | None:
    """«out:a/b.png» → «a/b.png» (без «..» и абсолютных путей), иначе None."""
    t = str(token or "")
    if not t.startswith(OUTPUT_TOKEN):
        return None
    rel = t[len(OUTPUT_TOKEN):].replace("\\", "/")
    if rel.startswith("/"):
        return None
    parts = [p for p in rel.split("/") if p]
    if not parts or any(p in (".", "..") or ":" in p for p in parts):
        return None
    return "/".join(parts)


def resolve_input(token: str, output_dir: Path | str) -> Path:
    """Токен входного файла → путь на диске: «out:…» — файл в папке результатов, иначе — в inputs."""
    rel = output_rel(token)
    if rel is not None:
        return Path(output_dir) / Path(*rel.split("/"))
    return inputs_dir() / Path(str(token)).name
