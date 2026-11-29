"""Папки моделей для ComfyUI и генерация extra_model_paths.yaml."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

STANDARD_DIRS = ["diffusion_models", "text_encoders", "vae", "checkpoints", "loras", "clip_vision",
                 "latent_upscale_models", "model_patches", "controlnet", "upscale_models", "embeddings",
                 "geometry_estimation"]

# имена подпапок разных программ -> тип ComfyUI
SUBDIR_TYPES = {
    "checkpoints": "checkpoints", "diffusion_models": "diffusion_models", "unet": "diffusion_models",
    "text_encoders": "text_encoders", "clip": "text_encoders", "vae": "vae", "loras": "loras",
    "clip_vision": "clip_vision", "latent_upscale_models": "latent_upscale_models",
    "model_patches": "model_patches", "controlnet": "controlnet", "upscale_models": "upscale_models",
    "embeddings": "embeddings", "geometry_estimation": "geometry_estimation",
    # Forge / A1111
    "stable-diffusion": "checkpoints", "lora": "loras", "lycoris": "loras", "text_encoder": "text_encoders",
    "esrgan": "upscale_models", "realesrgan": "upscale_models",
}

MODEL_EXTS = (".safetensors", ".gguf", ".ckpt", ".pt", ".pth", ".bin", ".sft")

TYPE_TITLES = {
    "diffusion_models": "Основная модель (diffusion_models)",
    "checkpoints": "Чекпойнт целиком (checkpoints)",
    "text_encoders": "Текстовый энкодер (text_encoders)",
    "vae": "VAE",
    "loras": "LoRA",
    "clip_vision": "CLIP Vision",
    "latent_upscale_models": "Латентный апскейлер",
    "model_patches": "Патч модели (model_patches)",
    "controlnet": "ControlNet",
    "upscale_models": "Апскейлер",
    "embeddings": "Эмбеддинг",
    "geometry_estimation": "Оценка глубины/геометрии (geometry_estimation)",
}


def detect_layout(folder: Path) -> tuple[str, dict[str, list[str]]]:
    """Определяет раскладку папки моделей другой программы.
    Возвращает (layout, {type: [abs subfolders]}). layout: comfyui | forge | flat."""
    folder = Path(folder)
    candidates = [folder, folder / "models"]
    for base in candidates:
        if not base.is_dir():
            continue
        found: dict[str, list[str]] = {}
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for e in entries:
            if e.is_dir():
                t = SUBDIR_TYPES.get(e.name.lower())
                if t:
                    found.setdefault(t, []).append(str(e))
        if found:
            names = {Path(p).name.lower() for v in found.values() for p in v}
            layout = "forge" if names & {"stable-diffusion", "lora", "lycoris"} else "comfyui"
            return layout, found
    return "flat", {}


def _block(paths_: Iterable[str]) -> str:
    lines = [str(p) for p in paths_ if p]
    return "|\n" + "".join(f"    {l}\n" for l in lines)


def _q(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


FIXES_DIR = Path(__file__).resolve().parent / "comfy_nodes"


def build_yaml(models_dir: str | None, extra: list[dict], attached: dict[str, list[str]]) -> str:
    out = ["# Создано GenStudio автоматически. Не редактируйте вручную.\n"]
    if models_dir:
        out.append("genstudio:\n")
        out.append(f"  base_path: {_q(models_dir)}\n")
        out.append("  is_default: true\n")
        for d in STANDARD_DIRS:
            out.append(f"  {d}: {d}\n")
    for i, ex in enumerate(extra or []):
        types = ex.get("types") or {}
        if not types:
            continue
        out.append(f"genstudio_extra_{i + 1}:\n")
        for t, folders in sorted(types.items()):
            out.append(f"  {t}: {_block(folders)}")
    att = {t: sorted(set(v)) for t, v in (attached or {}).items() if v}
    if att:
        out.append("genstudio_attached:\n")
        for t, folders in sorted(att.items()):
            out.append(f"  {t}: {_block(folders)}")
    fixes = FIXES_DIR
    if fixes.is_dir():
        # свои исправления ComfyUI (см. genstudio/comfy_nodes/genstudio_fixes)
        out.append("genstudio_fixes:\n")
        out.append(f"  custom_nodes: {_q(str(fixes))}\n")
    if len(out) == 1:
        out.append("{}\n")  # пустой словарь: ComfyUI перебирает ключи и не переносит None
    return "".join(out)


def write_yaml(path: Path, text: str) -> bool:
    """Записывает файл; True — если содержимое изменилось."""
    path = Path(path)
    old = path.read_text("utf-8") if path.exists() else None
    if old == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, "utf-8")
    os.replace(tmp, path)
    return True
