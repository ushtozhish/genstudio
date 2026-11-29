"""Прогноз времени генерации и выбор варианта весов под железо.

Модель времени (SPEC п.7):
    t = загрузка + текст + шаги × проходы × (a·N + b·N²) / скорость_GPU + выгрузка + декод × кадры·пиксели
N — латентные токены (кадры латента × (H/ds/patch) × (W/ds/patch)), проходы = 2 при CFG > 1.
Априорные a, b, декод получены из замеров/прогнозов для DGX/RTX Spark (GB10, тёплый запуск) — см. ANCHORS,
и пересчитываются на другие видеокарты через таблицу относительной производительности GPU_TABLE.
Калибровка (update_calibration) уточняет a, b по реальным прогонам методом наименьших квадратов.

API:
    estimate(model_id, mode_id, width, height, frames, steps, hw, calib, **opt) ->
        {"seconds", "source": "estimate"|"calibrated", "fits": "ok"|"offload"|"no", "reason", "breakdown"}
    update_calibration(calib, model_id, width, height, frames, steps, measured) -> calib
    gpu_info(hw) -> dict(vendor, arch, tag, rel, ...)
    pick_variant(model, hw) -> (variant_id | None, reason)
    table_480p(model_id, mode_id, hw, calib) -> [{"label", "frames", "seconds", "fits", "reason"}]
hw — словарь hardware.summary_for_estimator(): gpu_name, vram_gb, arch ("sm_75"), vendor, unified, ram_gb,
     cpu_only, cpu_cores; необязательно: pcie_gbps, disk_gbps, warm (модель уже в памяти).
"""
from __future__ import annotations

import math
import re
from typing import Any

# ------------------------------------------------------------------ таблица GPU
# (регэксп по имени, вендор, арх, rel — относительная скорость FP16-вычислений к GB10 Spark = 1.0,
#  vram по умолчанию, laptop). Цифры — порядок величины (тензорные TFLOPS + практические замеры ComfyUI);
#  точность обеспечивает калибровка.
GPU_TABLE: list[tuple[str, str, str, float, float]] = [
    # --- NVIDIA Spark / GB10 (единая память)
    (r"GB10|DGX\s*Spark|RTX\s*Spark|N1X", "nvidia", "sm_121", 1.00, 128),
    # --- RTX PRO / рабочие станции
    (r"RTX\s*PRO\s*6000", "nvidia", "sm_120", 3.20, 96),
    (r"RTX\s*PRO\s*5000", "nvidia", "sm_120", 2.10, 48),
    (r"RTX\s*PRO\s*4500", "nvidia", "sm_120", 1.50, 32),
    (r"RTX\s*PRO\s*4000", "nvidia", "sm_120", 1.10, 24),
    (r"RTX\s*PRO\s*2000", "nvidia", "sm_120", 0.60, 16),
    (r"RTX\s*6000\s*Ada", "nvidia", "sm_89", 2.20, 48),
    (r"RTX\s*5000\s*Ada", "nvidia", "sm_89", 1.60, 32),
    (r"RTX\s*4500\s*Ada", "nvidia", "sm_89", 1.20, 24),
    (r"RTX\s*4000\s*Ada", "nvidia", "sm_89", 0.80, 20),
    (r"RTX\s*A6000", "nvidia", "sm_86", 1.10, 48),
    (r"RTX\s*A5000", "nvidia", "sm_86", 0.85, 24),
    (r"RTX\s*A4500", "nvidia", "sm_86", 0.70, 20),
    (r"RTX\s*A4000", "nvidia", "sm_86", 0.55, 16),
    (r"H200|H100", "nvidia", "sm_90", 4.50, 80),
    (r"A100", "nvidia", "sm_80", 2.20, 40),
    (r"L40S?", "nvidia", "sm_89", 2.00, 48),
    # --- RTX 50 (ноутбучные — раньше настольных)
    (r"RTX\s*5090.*(Laptop|Mobile)", "nvidia", "sm_120", 1.60, 24),
    (r"RTX\s*5080.*(Laptop|Mobile)", "nvidia", "sm_120", 1.30, 16),
    (r"RTX\s*5070\s*Ti.*(Laptop|Mobile)", "nvidia", "sm_120", 0.95, 12),
    (r"RTX\s*5070.*(Laptop|Mobile)", "nvidia", "sm_120", 0.70, 8),
    (r"RTX\s*5060.*(Laptop|Mobile)", "nvidia", "sm_120", 0.60, 8),
    (r"RTX\s*5050.*(Laptop|Mobile)", "nvidia", "sm_120", 0.42, 8),
    (r"RTX\s*5090", "nvidia", "sm_120", 3.00, 32),
    (r"RTX\s*5080", "nvidia", "sm_120", 1.90, 16),
    (r"RTX\s*5070\s*Ti", "nvidia", "sm_120", 1.50, 16),
    (r"RTX\s*5070", "nvidia", "sm_120", 1.10, 12),
    (r"RTX\s*5060\s*Ti", "nvidia", "sm_120", 0.80, 16),
    (r"RTX\s*5060", "nvidia", "sm_120", 0.65, 8),
    (r"RTX\s*5050", "nvidia", "sm_120", 0.45, 8),
    # --- RTX 40
    (r"RTX\s*4090.*(Laptop|Mobile)", "nvidia", "sm_89", 1.40, 16),
    (r"RTX\s*4080.*(Laptop|Mobile)", "nvidia", "sm_89", 1.10, 12),
    (r"RTX\s*4070.*(Laptop|Mobile)", "nvidia", "sm_89", 0.60, 8),
    (r"RTX\s*4060.*(Laptop|Mobile)", "nvidia", "sm_89", 0.55, 8),
    (r"RTX\s*4050.*(Laptop|Mobile)", "nvidia", "sm_89", 0.45, 6),
    (r"RTX\s*4090", "nvidia", "sm_89", 2.40, 24),
    (r"RTX\s*4080", "nvidia", "sm_89", 1.70, 16),
    (r"RTX\s*4070\s*Ti\s*S", "nvidia", "sm_89", 1.40, 16),
    (r"RTX\s*4070\s*Ti", "nvidia", "sm_89", 1.30, 12),
    (r"RTX\s*4070\s*S", "nvidia", "sm_89", 1.15, 12),
    (r"RTX\s*4070", "nvidia", "sm_89", 1.00, 12),
    (r"RTX\s*4060\s*Ti", "nvidia", "sm_89", 0.75, 8),
    (r"RTX\s*4060", "nvidia", "sm_89", 0.60, 8),
    # --- RTX 30
    (r"RTX\s*3080\s*Ti.*(Laptop|Mobile)", "nvidia", "sm_86", 0.65, 16),
    (r"RTX\s*3080.*(Laptop|Mobile)", "nvidia", "sm_86", 0.60, 8),
    (r"RTX\s*3070.*(Laptop|Mobile)", "nvidia", "sm_86", 0.50, 8),
    (r"RTX\s*3060.*(Laptop|Mobile)", "nvidia", "sm_86", 0.40, 6),
    (r"RTX\s*3050.*(Laptop|Mobile)", "nvidia", "sm_86", 0.25, 4),
    (r"RTX\s*3090\s*Ti", "nvidia", "sm_86", 1.30, 24),
    (r"RTX\s*3090", "nvidia", "sm_86", 1.15, 24),
    (r"RTX\s*3080\s*Ti", "nvidia", "sm_86", 1.10, 12),
    (r"RTX\s*3080", "nvidia", "sm_86", 1.00, 10),
    (r"RTX\s*3070\s*Ti", "nvidia", "sm_86", 0.75, 8),
    (r"RTX\s*3070", "nvidia", "sm_86", 0.70, 8),
    (r"RTX\s*3060\s*Ti", "nvidia", "sm_86", 0.60, 8),
    (r"RTX\s*3060", "nvidia", "sm_86", 0.50, 12),
    (r"RTX\s*3050", "nvidia", "sm_86", 0.30, 8),
    # --- RTX 20 / GTX 16 (Turing)
    (r"RTX\s*20[0-9]0.*(Laptop|Mobile|Max-Q)", "nvidia", "sm_75", 0.30, 8),
    (r"TITAN\s*RTX", "nvidia", "sm_75", 0.70, 24),
    (r"RTX\s*2080\s*Ti", "nvidia", "sm_75", 0.65, 11),
    (r"RTX\s*2080\s*S", "nvidia", "sm_75", 0.50, 8),
    (r"RTX\s*2080", "nvidia", "sm_75", 0.48, 8),
    (r"RTX\s*2070\s*S", "nvidia", "sm_75", 0.43, 8),
    (r"RTX\s*2070", "nvidia", "sm_75", 0.38, 8),
    (r"RTX\s*2060\s*S", "nvidia", "sm_75", 0.35, 8),
    (r"RTX\s*2060", "nvidia", "sm_75", 0.30, 6),
    (r"Quadro\s*RTX\s*[68]000", "nvidia", "sm_75", 0.65, 24),
    (r"Quadro\s*RTX", "nvidia", "sm_75", 0.40, 16),
    (r"GTX\s*16[56]0\s*(Ti|S)", "nvidia", "sm_75", 0.12, 6),
    (r"GTX\s*16[56]0", "nvidia", "sm_75", 0.08, 4),
    # --- Pascal (не поддерживается движком CUDA 13)
    (r"GTX\s*10[0-9]0|TITAN\s*X|Quadro\s*P", "nvidia", "sm_61", 0.06, 8),
    # --- AMD (ROCm на Windows; rel уже с поправкой на менее оптимизированный стек)
    (r"Radeon\s*AI\s*PRO\s*R9700|R9700", "amd", "rdna4", 0.75, 32),
    (r"RX\s*9070\s*XT", "amd", "rdna4", 0.60, 16),
    (r"RX\s*9070", "amd", "rdna4", 0.50, 16),
    (r"RX\s*9060", "amd", "rdna4", 0.30, 16),
    (r"8060S|8050S|Strix\s*Halo|Ryzen\s*AI\s*Max", "amd", "rdna3", 0.25, 96),
    (r"Radeon\s*PRO\s*W7900", "amd", "rdna3", 0.70, 48),
    (r"RX\s*7900\s*XTX", "amd", "rdna3", 0.70, 24),
    (r"RX\s*7900\s*XT", "amd", "rdna3", 0.60, 20),
    (r"RX\s*7900", "amd", "rdna3", 0.48, 16),
    (r"RX\s*7800", "amd", "rdna3", 0.40, 16),
    (r"RX\s*7700", "amd", "rdna3", 0.33, 12),
    (r"RX\s*7600", "amd", "rdna3", 0.22, 8),
    (r"RX\s*69[05]0", "amd", "rdna2", 0.25, 16),
    (r"RX\s*6800", "amd", "rdna2", 0.22, 16),
    (r"RX\s*67[05]0", "amd", "rdna2", 0.16, 12),
    (r"RX\s*66[05]0", "amd", "rdna2", 0.11, 8),
    (r"RX\s*6[0-9]{3}", "amd", "rdna2", 0.08, 8),
    (r"Radeon\s*8[0-9]{2}M|Radeon\s*7[0-9]{2}M", "amd", "rdna3", 0.06, 0),
    # --- Intel Arc (XPU)
    (r"Arc.*B580", "intel", "xe", 0.25, 12),
    (r"Arc.*B570", "intel", "xe", 0.21, 10),
    (r"Arc.*A770", "intel", "xe", 0.22, 16),
    (r"Arc.*A750", "intel", "xe", 0.19, 8),
    (r"Arc.*A580", "intel", "xe", 0.16, 8),
    (r"Arc.*A3[0-9]0", "intel", "xe", 0.06, 6),
    (r"Arc.*1[34]0V|Arc\s*Graphics", "intel", "xe", 0.05, 0),
]

PREC_RANK_QUALITY = {"fp32": 5, "bf16": 4, "fp16": 4, "mixed": 3, "fp8": 2, "int8": 2, "nvfp4": 1}


def _arch_from_cc(cc) -> str | None:
    try:
        s = str(cc).strip()
        if not s:
            return None
        if s.startswith("sm_"):
            return s
        major, minor = s.split(".")[:2]
        return f"sm_{int(major)}{int(minor)}"
    except Exception:  # noqa: BLE001
        return None


def gpu_info(hw: dict) -> dict:
    """Нормализованные сведения о вычислителе: vendor, arch, tag ("nvidia:sm_75" / "amd:rdna3" / "intel:xe" / "cpu"),
    rel (скорость к Spark), vram_gb, unified, fp8/bf16/fp4/int8 — аппаратная поддержка, supported/reason."""
    hw = hw or {}
    name = str(hw.get("gpu_name") or hw.get("gpu") or "")
    vendor = (hw.get("vendor") or "").lower() or None
    ram = float(hw.get("ram_gb") or 16)
    cpu_cores = int(hw.get("cpu_cores") or 8)
    if hw.get("cpu_only") or not name or vendor == "cpu":
        rel = max(0.004, 0.0008 * cpu_cores)
        return {"vendor": "cpu", "arch": "cpu", "tag": "cpu", "rel": rel, "vram_gb": 0.0, "unified": True,
                "ram_gb": ram, "fp16": False, "bf16": False, "fp8": False, "fp4": False, "int8": False,
                "supported": True, "name": name or "CPU", "laptop": False}
    row = None
    for pat, v, arch, rel, vram in GPU_TABLE:
        if re.search(pat, name, re.I):
            row = (v, arch, rel, vram)
            break
    arch = hw.get("arch") or hw.get("sm") or _arch_from_cc(hw.get("compute_cap"))
    if row is None:
        v = vendor or ("nvidia" if re.search(r"nvidia|geforce|rtx|quadro|tesla", name, re.I) else
                       "amd" if re.search(r"amd|radeon", name, re.I) else
                       "intel" if re.search(r"intel|arc", name, re.I) else "nvidia")
        default_arch = {"nvidia": arch or "sm_86", "amd": "rdna3", "intel": "xe"}.get(v, "sm_86")
        row = (v, default_arch, {"nvidia": 0.5, "amd": 0.3, "intel": 0.15}.get(v, 0.3), 8)
    v, tarch, rel, vram_def = row
    if v == "nvidia" and arch:
        tarch = arch
    vram = float(hw.get("vram_gb") or 0) or vram_def
    unified = bool(hw.get("unified")) or tarch == "sm_121" or bool(re.search(r"Strix\s*Halo|8060S|8050S", name, re.I))
    if unified:
        vram = max(float(hw.get("vram_gb") or 0), ram)
    laptop = bool(re.search(r"Laptop|Mobile|Max-Q", name, re.I))
    sm = int(tarch[3:]) if v == "nvidia" and tarch.startswith("sm_") else 0
    info = {"vendor": v, "arch": tarch, "tag": f"{v}:{tarch}", "rel": rel, "vram_gb": vram, "unified": unified,
            "ram_gb": ram, "laptop": laptop, "name": name,
            "fp16": True,
            "tensor": not re.search(r"GTX", name, re.I),
            "bf16": (v == "nvidia" and sm >= 80) or (v == "amd" and tarch in ("rdna3", "rdna4")) or v == "intel",
            "fp8": v == "nvidia" and sm >= 89,
            "fp4": v == "nvidia" and sm >= 100,
            "int8": (v == "nvidia" and sm >= 75) or (v == "amd" and tarch in ("rdna3", "rdna4")),
            "supported": True, "reason": ""}
    if v == "nvidia" and 0 < sm < 75 and hw.get("engine_flavor") != "nvidia_cu126":
        info["supported"] = False
        info["reason"] = ("Видеокарты GTX 10xx и старше (Pascal) не поддерживаются движком ComfyUI с CUDA 13 — "
                          "нужна сборка движка cu126; иначе расчёт пойдёт на процессоре.")
    return info


# ------------------------------------------------------------------ параметры моделей
# ds — сжатие VAE по пространству, patch — патч трансформера, tc — сжатие по времени.
# anchor: замер/прогноз на Spark (тёплый запуск, без загрузки): w,h,frames,steps,passes, total_s, decode_s;
# f_attn — доля квадратичной (attention) части шага в точке якоря; act_kb — активации на латентный токен (КБ);
# text_s — кодирование промпта на Spark; stages — многопроходные схемы [(масштаб, шаги)].
ANCHORS: dict[str, dict[str, Any]] = {
    "wan22_ti2v_5b": dict(ds=16, patch=2, tc=4, w=1280, h=704, frames=121, steps=20, passes=2, total_s=650,
                          decode_s=25, f_attn=0.6, act_kb=60, text_s=2, prec="fp16", cdt=("fp16", "bf16")),
    "wan22_14b": dict(ds=8, patch=2, tc=4, w=640, h=640, frames=81, steps=20, passes=2, total_s=370, decode_s=15,
                      f_attn=0.5, act_kb=100, text_s=2, prec="fp16", cdt=("fp16", "bf16"), two_models=True),
    "ltx23": dict(ds=32, patch=1, tc=8, w=1280, h=704, frames=121, steps=11, passes=1, total_s=120, decode_s=20,
                  f_attn=0.5, act_kb=120, text_s=4, prec="fp8", cdt=("bf16",), stages=[(0.5, 8), (1.0, 3)]),
    "ltx25": dict(ds=32, patch=1, tc=8, w=1280, h=704, frames=121, steps=11, passes=1, total_s=100, decode_s=18,
                  f_attn=0.5, act_kb=120, text_s=4, prec="int8", cdt=("bf16",), stages=[(0.5, 8), (1.0, 3)]),
    "hunyuan15": dict(ds=16, patch=1, tc=4, w=1280, h=720, frames=25, steps=20, passes=2, total_s=70, decode_s=8,
                      f_attn=0.45, act_kb=70, text_s=3, prec="fp16", cdt=("fp16", "bf16")),
    "minimax_h3": dict(ds=16, patch=2, tc=4, w=832, h=480, frames=124, steps=20, passes=1, total_s=360, decode_s=20,
                       f_attn=0.55, act_kb=150, text_s=8, prec="int8", cdt=("bf16",)),
    "krea2_turbo": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=8, passes=1, total_s=14, decode_s=0.8,
                        f_attn=0.3, act_kb=40, text_s=1, prec="fp8", cdt=("bf16", "fp16")),
    "flux2_dev": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=28, passes=1, total_s=138, decode_s=1,
                      f_attn=0.3, act_kb=80, text_s=4, prec="bf16", cdt=("bf16", "fp16")),
    "flux2_klein_4b": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=4, passes=1, total_s=2.5,
                           decode_s=0.5, f_attn=0.3, act_kb=30, text_s=0.5, prec="bf16", cdt=("bf16", "fp16")),
    "flux2_klein_9b": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=4, passes=1, total_s=4.4,
                           decode_s=0.5, f_attn=0.3, act_kb=40, text_s=0.7, prec="fp8", cdt=("bf16", "fp16")),
    "flux1_dev": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=20, passes=1, total_s=33, decode_s=0.8,
                      f_attn=0.3, act_kb=40, text_s=1, prec="fp16", cdt=("bf16", "fp16")),
    "qwen_image": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=50, passes=2, total_s=61, decode_s=1,
                       f_attn=0.3, act_kb=60, text_s=2, prec="fp8", cdt=("bf16",)),
    "ideogram4": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=20, passes=2, total_s=30, decode_s=0.8,
                      f_attn=0.3, act_kb=40, text_s=2, prec="fp8", cdt=("bf16",)),
    # Z-Image 6B (S3-DiT, VAE FLUX.1 ds=8, patch 2): Turbo 8 шагов CFG 1; базовая 25 шагов CFG 4 (оценка по
    # соотношению параметров с FLUX.2 klein 4B/9B; уточняется калибровкой)
    "z_image_turbo": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=8, passes=1, total_s=8.0, decode_s=0.5,
                          f_attn=0.3, act_kb=40, text_s=0.7, prec="bf16", cdt=("bf16", "fp16")),
    "z_image": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=25, passes=2, total_s=47.0, decode_s=0.5,
                    f_attn=0.3, act_kb=40, text_s=0.7, prec="bf16", cdt=("bf16", "fp16")),
    # Anima 2B (Cosmos-Predict2-2B, Qwen-Image VAE ds=8, patch 2): 30 шагов CFG 4; Turbo 8 шагов CFG 1
    "anima": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=30, passes=2, total_s=18.0, decode_s=0.6,
                  f_attn=0.35, act_kb=30, text_s=0.3, prec="bf16", cdt=("bf16", "fp16")),
    "anima_turbo": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=8, passes=1, total_s=3.3, decode_s=0.6,
                        f_attn=0.35, act_kb=30, text_s=0.3, prec="bf16", cdt=("bf16", "fp16")),
    "sdxl": dict(ds=8, patch=2, tc=1, w=1024, h=1024, frames=1, steps=30, passes=2, total_s=11.3, decode_s=0.8,
                 f_attn=0.2, act_kb=30, text_s=0.2, prec="fp16", cdt=("fp16", "bf16")),
}

SPARK = {"vendor": "nvidia", "arch": "sm_121", "fp8": True, "fp4": True, "int8": True, "bf16": True, "fp16": True,
         "tensor": True}


def tokens(model_id: str, width: int, height: int, frames: int, scale: float = 1.0) -> float:
    a = ANCHORS[model_id]
    lf = (max(1, int(frames)) - 1) // a["tc"] + 1 if a["tc"] > 1 else 1
    k = a["ds"] * a["patch"]
    return lf * max(1.0, width * scale / k) * max(1.0, height * scale / k)


def _prior_coeffs(model_id: str) -> tuple[float, float, float]:
    """a, b (сек на Spark за проход шага на N и N²), d (сек декода на мегапиксель-кадр)."""
    A = ANCHORS[model_id]
    sampling = max(0.1, A["total_s"] - A["decode_s"] - A["text_s"])
    lin = quad = 0.0
    for sc, st in A.get("stages") or [(1.0, A["steps"])]:
        n = tokens(model_id, A["w"], A["h"], A["frames"], sc)
        lin += st * A["passes"] * n
        quad += st * A["passes"] * n * n
    nref = tokens(model_id, A["w"], A["h"], A["frames"])
    # доля attention в точке якоря f_attn: a·N : b·N² = (1-f) : f при N = nref
    # sampling = a·lin + b·quad, b = a·(f/(1-f))/nref
    f = A["f_attn"]
    ratio = (f / (1 - f)) / nref
    a = sampling / (lin + ratio * quad)
    b = a * ratio
    mpx = A["w"] * A["h"] * max(1, A["frames"]) / 1e6
    d = A["decode_s"] / mpx
    return a, b, d


def _prec_factor(prec: str, g: dict) -> float:
    """Ускорение формата весов относительно FP16 на данном железе (>1 — быстрее)."""
    if prec == "fp8":
        return 1.25 if g.get("fp8") else 0.93
    if prec == "int8":
        return 1.25 if g.get("int8") else 0.9
    if prec == "nvfp4":
        return 1.6 if g.get("fp4") else 0.85
    return 1.0


def _dtype_penalty(model_id: str, g: dict) -> tuple[float, str]:
    """Модели только с BF16/FP32 на железе без BF16 считаются в FP32."""
    cdt = ANCHORS[model_id]["cdt"]
    if g["vendor"] == "cpu":
        return 1.0, ""
    if "fp16" in cdt:
        return 1.0, ""
    if g.get("bf16"):
        return 1.0, ""
    pen = 4.0 if g["vendor"] == "nvidia" and "GTX" not in g.get("name", "").upper() else 2.5
    return pen, "видеокарта без BF16: модель считается в FP32 — в несколько раз медленнее"


def _catalog_model(model_id: str) -> dict | None:
    try:
        from . import workflows
    except ImportError:  # запуск вне пакета
        import workflows  # type: ignore
    for m in workflows.load_catalog().get("models", []):
        if m["id"] == model_id:
            return m
    return None


def _files():
    try:
        from . import workflows
    except ImportError:
        import workflows  # type: ignore
    return workflows.load_catalog().get("files", {})


def _variant_sizes(model: dict, variant: dict | None) -> tuple[float, float, str]:
    """(главная модель ГБ — один файл одновременно в памяти, все файлы ГБ, точность)."""
    files = _files()
    if not variant:
        return 0.0, 0.0, "fp16"
    unknown_default = {"diffusion_models": 10.0, "checkpoints": 10.0, "text_encoders": 6.0, "vae": 0.5,
                       "loras": 0.6, "latent_upscale_models": 1.0, "clip_vision": 0.9}
    def sz(fid):
        f = files.get(fid) or {}
        s = f.get("size_gb")
        if s is None and f.get("size"):
            s = float(f["size"]) / 1024 ** 3
        if s is None:
            s = f.get("est_size_gb")
        if s is None:
            s = unknown_default.get(f.get("dir"), 2.0)
        return float(s)
    mains = variant.get("main_files") or variant.get("files", [])[:1]
    main = max([sz(f) for f in mains] or [0.0])
    if model.get("id") == "ideogram4":       # две модели работают одновременно
        main = sum(sz(f) for f in mains)
    if variant.get("weight_dtype", "default").startswith("fp8"):
        main *= 0.5
    total = sum(sz(f) for f in variant.get("files", []))
    if model.get("id") == "wan22_14b":       # t2v и i2v — разные пары, в работе одна пара
        total = total - 2 * main if total > 4 * main else total
    if model.get("id") == "hunyuan15":       # t2v и i2v — разные файлы, в работе один
        total -= main
    return main, total, variant.get("precision", "fp16")


def _choose_variant(model: dict, hw_g: dict, variant_id: str | None):
    vs = model.get("variants") or []
    if variant_id:
        for v in vs:
            if v["id"] == variant_id:
                return v
    if vs:
        vid, _ = pick_variant(model, None, _g=hw_g)
        for v in vs:
            if v["id"] == vid:
                return v
        return vs[0]
    return None


def _fit(main_gb: float, total_gb: float, act_gb: float, g: dict, two_models: bool = False):
    """Возвращает (fits, reason, offload_gb, reload_from_disk)."""
    ram = g["ram_gb"]
    if g["vendor"] == "cpu":
        need = main_gb + act_gb + 4
        if need > ram * 0.92:
            return "no", f"не хватает ОЗУ: нужно ≈{need:.0f} ГБ, есть {ram:g} ГБ", 0.0, False
        return "offload", "", 0.0, total_gb > ram * 0.85
    if g["unified"]:
        pool = max(g["vram_gb"], ram) * 0.88 - 6
        if main_gb + act_gb > pool:
            return "no", f"не хватает общей памяти: нужно ≈{main_gb + act_gb + 6:.0f} ГБ, есть {max(g['vram_gb'], ram):g} ГБ", 0.0, False
        return "ok", "", 0.0, total_gb > pool
    usable = g["vram_gb"] - 0.8 - act_gb
    ram_free = ram - 5.0
    if main_gb <= usable:
        reload = total_gb > usable + ram_free
        return "ok", ("модели целиком не помещаются в ОЗУ — файлы будут перечитываться с диска" if reload else ""), 0.0, reload
    off = main_gb - max(0.0, usable)
    if usable < 0.5:
        return "no", (f"видеопамяти ({g['vram_gb']:g} ГБ) не хватает даже на промежуточные данные при таком "
                      f"разрешении/длине — уменьшите разрешение или длительность"), off, False
    if off > ram_free:
        return "no", (f"модель ≈{main_gb:.0f} ГБ не помещается в видеопамять ({g['vram_gb']:g} ГБ) + свободную ОЗУ "
                      f"(≈{ram_free:.0f} ГБ) — будет очень медленно или упадёт"), off, False
    reload = total_gb - (main_gb if not two_models else 0) > ram_free - off + max(0.0, usable)
    return "offload", (f"модель ≈{main_gb:.0f} ГБ больше видеопамяти ({g['vram_gb']:g} ГБ): ≈{off:.0f} ГБ "
                       f"будут подкачиваться из ОЗУ на каждом шаге"), off, reload


def _calib_entry(calib: dict | None, model_id: str) -> dict | None:
    if not calib:
        return None
    return (calib.get("models") or {}).get(model_id)


def _machine_factor(calib: dict | None) -> float | None:
    """Медиана (замер/априорная оценка) по уже откалиброванным моделям — переносим на остальные."""
    if not calib:
        return None
    ks = [e.get("k") for e in (calib.get("models") or {}).values() if e.get("k")]
    if not ks:
        return None
    ks.sort()
    return ks[len(ks) // 2]


def _stage_list(model_id: str, steps: int, mode_id: str | None = None):
    A = ANCHORS[model_id]
    if mode_id == "control" and model_id.startswith("ltx"):   # IC-LoRA: один проход в полном разрешении
        return [(1.0, max(1, int(steps)))]
    if A.get("stages"):
        return A["stages"]
    return [(1.0, max(1, int(steps)))]


def _passes(model_id: str, cfg) -> int:
    A = ANCHORS[model_id]
    if A["passes"] == 1 and model_id in ("ltx23", "ltx25", "minimax_h3", "flux2_dev", "krea2_turbo"):
        return 1
    if cfg is None:
        return A["passes"]
    try:
        return 2 if float(cfg) > 1.0 else 1
    except (TypeError, ValueError):
        return A["passes"]


# Обработка примера (секунд на кадр на Spark-классе, rel=1) и размер модели-инструмента (ГБ)
PREPROC_COST = {"pose": (0.15, 1.79), "depth": (0.08, 1.24), "canny": (0.004, 0.0)}


def ref_tokens(model_id: str, mode_id: str, width: int, height: int, frames: int, n_refs: int = 0) -> float:
    """Сколько латентных токенов добавляют примеры (они участвуют в attention на каждом шаге).
    ref (FLUX.2 / klein / Krea 2): каждый пример ≈ 1 Мп; control у Qwen-Image — карта того же размера
    (ReferenceLatent); LTX-2.3 IC-LoRA — направляющая в половинном разрешении на всю длину; Wan Fun Control —
    карта идёт каналами, токенов не добавляет."""
    if mode_id == "ref":
        return max(1, int(n_refs or 1)) * tokens(model_id, 1024, 1024, 1)
    if mode_id == "control" and model_id == "qwen_image":
        return tokens(model_id, width, height, 1)
    if mode_id == "control" and model_id.startswith("ltx"):
        return 0.25 * tokens(model_id, width, height, frames)
    if mode_id == "control" and model_id == "z_image_turbo":   # Fun ControlNet Union (~1/4 трансформера) на каждом шаге
        return 0.25 * tokens(model_id, width, height, 1)
    return 0.0


def preprocess_seconds(kind: str, frames: int, g: dict, disk_gbps: float = 1.0, warm: bool = False) -> float:
    if kind not in PREPROC_COST:
        return 0.0
    per, size = PREPROC_COST[kind]
    rel = max(float(g.get("rel") or 0.05), 0.02)
    load = 0.0 if warm else size / max(disk_gbps, 0.1)
    return load + max(1, int(frames)) * per / rel + (2.0 if kind != "canny" else 0.0)


def estimate(model_id: str, mode_id: str, width: int, height: int, frames: int, steps: int, hw: dict,
             calib: dict | None = None, variant_id: str | None = None, cfg: float | None = None,
             n_refs: int = 0, preprocess: str | None = None, control_is_image: bool = False,
             **_ignored) -> dict:
    if model_id not in ANCHORS:
        return {"seconds": None, "source": "estimate", "fits": "no",
                "reason": "модель не поддерживается для генерации в приложении", "breakdown": {}}
    g = gpu_info(hw)
    model = _catalog_model(model_id) or {"id": model_id, "variants": []}
    A = ANCHORS[model_id]
    frames = max(1, int(frames or 1))
    steps = max(1, int(steps or 1))
    reasons: list[str] = []
    if not g["supported"]:
        g = gpu_info({"cpu_only": True, "ram_gb": hw.get("ram_gb"), "cpu_cores": hw.get("cpu_cores")})
        reasons.append(gpu_info(hw)["reason"])
    variant = _choose_variant(model, g, variant_id)
    main_gb, total_gb, prec = _variant_sizes(model, variant)
    n_full = tokens(model_id, width, height, frames)
    n_ref = ref_tokens(model_id, mode_id, width, height, frames, n_refs)
    act_gb = (n_full + n_ref) * A["act_kb"] / 1e6 * (1.0 if frames > 1 else 0.6)
    fits, fit_reason, off_gb, reload = _fit(main_gb, total_gb, act_gb, g, A.get("two_models", False))
    if fit_reason:
        reasons.append(fit_reason)

    passes = _passes(model_id, cfg)
    a, b, d = _prior_coeffs(model_id)
    ce = _calib_entry(calib, model_id)
    source = "estimate"
    k = 1.0
    if ce and ce.get("a") is not None and ce.get("n", 0) >= 1 and ce.get("tag") in (None, g["tag"]):
        a_eff, b_eff = float(ce["a"]), float(ce["b"])
        d_eff = float(ce.get("d") or d / g["rel"])
        speed = 1.0
        source = "calibrated"
    else:
        speed = g["rel"] * _prec_factor(prec, g) / _prec_factor(A["prec"], SPARK)
        pen, why = _dtype_penalty(model_id, g)
        if why:
            reasons.append(why)
        speed /= pen
        if g["vendor"] == "cpu":
            speed = g["rel"]
            reasons.append("расчёт на процессоре — очень медленно")
        mf = _machine_factor(calib)
        if mf:
            k = mf
        a_eff, b_eff, d_eff = a / speed * k, b / speed * k, d / max(speed, 1e-6) * k
    sampling = 0.0
    for sc, st in _stage_list(model_id, steps, mode_id):
        n = tokens(model_id, width, height, frames, sc) + n_ref
        sampling += st * passes * (a_eff * n + b_eff * n * n)
    if mode_id == "depth" and model_id == "wan22_ti2v_5b":
        sampling *= 1.05                     # карта управления — лишние входные каналы
    # подкачка весов из ОЗУ: каждый шаг (оба прохода CFG идут одним батчем)
    pcie = float(hw.get("pcie_gbps") or (8.0 if g.get("laptop") else 12.0))
    n_steps_total = sum(st for _sc, st in _stage_list(model_id, steps, mode_id))
    offload_s = 0.0 if source == "calibrated" else n_steps_total * off_gb / pcie * (1.0 if passes == 1 else 1.15)
    # две модели Wan 14B (high/low): смена модели на середине
    swap_s = 0.0
    if A.get("two_models") and g["vendor"] != "cpu" and not g["unified"] and main_gb * 2 > g["vram_gb"] - 1:
        swap_s = min(main_gb, g["vram_gb"]) / pcie * 2
    decode = d_eff * width * height * frames / 1e6
    text = A["text_s"] / max(g["rel"], 0.02) ** 0.5
    disk = float(hw.get("disk_gbps") or 1.0)
    load = 0.0 if hw.get("warm") else total_gb / disk
    if reload and hw.get("warm"):
        load = total_gb / disk
    pre_s = 0.0
    if preprocess and preprocess != "none":
        pre_frames = 1 if (control_is_image or frames <= 1) else frames
        pre_s = preprocess_seconds(preprocess, pre_frames, g, float(hw.get("disk_gbps") or 1.0), bool(hw.get("warm")))
    if mode_id == "ref":
        decode += 0.15 * max(1, int(n_refs or 1)) / max(g["rel"], 0.05)   # VAEEncode примеров
    total = load + text + sampling + offload_s + swap_s + decode + pre_s
    if g["vendor"] == "cpu" and frames > 1 and total > 2 * 3600:
        fits = "no"
        reasons.append(f"на процессоре это видео займёт ≈{total / 3600:.0f} ч")
    elif fits != "no" and total > 6 * 3600:
        reasons.append(f"очень долго: ≈{total / 3600:.1f} ч")
    reason = "; ".join(dict.fromkeys(r for r in reasons if r))
    if fits == "ok" and reason and g["vendor"] == "cpu":
        fits = "offload"
    return {"seconds": round(total, 1), "source": source, "fits": fits, "reason": reason,
            "variant": (variant or {}).get("id"),
            "breakdown": {"load_s": round(load, 1), "text_s": round(text, 1), "sampling_s": round(sampling, 1),
                          "offload_s": round(offload_s + swap_s, 1), "decode_s": round(decode, 1),
                          "tokens": int(n_full), "ref_tokens": int(n_ref), "preprocess_s": round(pre_s, 1),
                          "weights_gb": round(main_gb, 1), "act_gb": round(act_gb, 2),
                          "gpu": g["tag"], "rel": g["rel"]}}


def table_480p(model_id: str, mode_id: str, hw: dict, calib: dict | None = None, steps: int | None = None,
               variant_id: str | None = None, cfg: float | None = None) -> list[dict]:
    """Табличка для 480p: фото, 1, 2, 3, 5 с."""
    try:
        from . import workflows
    except ImportError:
        import workflows  # type: ignore
    modes = {m["id"]: m for m in workflows.list_modes(model_id)}
    md = modes.get(mode_id) or next(iter(modes.values()), None)
    if md is None:
        return []
    w, h = md["presets"].get("480p", (md["defaults"]["width"], md["defaults"]["height"]))
    st = steps or md["defaults"]["steps"]
    rows = []
    items = [("Фото", 0)] + ([("1 с", 1), ("2 с", 2), ("3 с", 3), ("5 с", 5)] if md["is_video"] else [])
    for label, sec in items:
        fr = 1 if sec == 0 else workflows.frames_for(model_id, sec)
        r = estimate(model_id, mode_id, w, h, fr, st, hw, calib, variant_id=variant_id, cfg=cfg)
        rows.append({"label": label, "frames": fr, "seconds": r["seconds"], "fits": r["fits"], "reason": r["reason"],
                     "source": r["source"]})
    return rows


# ------------------------------------------------------------------ калибровка
def update_calibration(calib: dict | None, model_id: str, width: int, height: int, frames: int, steps: int,
                       measured: dict, hw: dict | None = None, cfg: float | None = None) -> dict:
    """Добавляет замер и пересчитывает a, b (на проход шага) методом наименьших квадратов.
    measured: {"sampling_s": время сэмплинга (от первого до последнего шага),
               или "step_s": среднее время шага, или "total_s" (тогда вычитаем оценку загрузки/декода),
               "decode_s"?: время декода, "load_s"?: загрузка, "cfg"?: CFG прогона}.
    Хранит последние 24 точки на модель. calib["models"][model_id] = {a, b, d, k, n, tag, points}."""
    calib = dict(calib or {})
    calib.setdefault("version", 1)
    models = dict(calib.get("models") or {})
    if model_id not in ANCHORS:
        calib["models"] = models
        return calib
    e = dict(models.get(model_id) or {})
    tag = gpu_info(hw)["tag"] if hw else e.get("tag")
    if e.get("tag") and tag and e["tag"] != tag:   # другая видеокарта — начинаем заново
        e = {}
    passes = _passes(model_id, measured.get("cfg", cfg))
    stages = _stage_list(model_id, steps)
    steps_total = sum(st for _s, st in stages)
    samp = measured.get("sampling_s")
    if samp is None and measured.get("step_s") is not None:
        samp = float(measured["step_s"]) * steps_total
    if samp is None and measured.get("total_s") is not None:
        samp = float(measured["total_s"]) - float(measured.get("decode_s") or 0) - float(measured.get("load_s") or 0)
        if measured.get("decode_s") is None:
            prior = estimate(model_id, "", width, height, frames, steps, dict(hw or {}, warm=True), None, cfg=cfg)
            samp -= prior["breakdown"]["decode_s"] + prior["breakdown"]["text_s"]
    if samp is None or samp <= 0:
        calib["models"] = models
        return calib
    # строка регрессии: samp = a·Σ st·p·n + b·Σ st·p·n²
    x1 = sum(st * passes * tokens(model_id, width, height, frames, sc) for sc, st in stages)
    x2 = sum(st * passes * tokens(model_id, width, height, frames, sc) ** 2 for sc, st in stages)
    pts = list(e.get("points") or [])
    pts.append([x1, x2, float(samp)])
    pts = pts[-24:]
    a0, b0, d0 = _prior_coeffs(model_id)
    a, b = _lstsq_ab(pts, a0, b0)
    if measured.get("decode_s") is not None and frames >= 1:
        dnew = float(measured["decode_s"]) / max(1e-6, width * height * frames / 1e6)
        d = dnew if e.get("d") is None else 0.5 * e["d"] + 0.5 * dnew
    else:
        d = e.get("d")
    # k — во сколько раз реальность медленнее априорной оценки для Spark-коэффициентов без поправки на GPU
    g = gpu_info(hw) if hw else None
    prior_samp = (a0 * x1 + b0 * x2) / (g["rel"] if g else 1.0)
    k = float(samp) / prior_samp if prior_samp > 0 else None
    e.update({"a": a, "b": b, "d": d, "n": len(pts), "points": pts, "tag": tag,
              "k": round(k, 4) if k else e.get("k")})
    models[model_id] = e
    calib["models"] = models
    return calib


def _lstsq_ab(pts, a0, b0):
    """Неотрицательные a, b по точкам [x1, x2, y]. Если точек мало или они вырождены —
    масштабируем априорную пару (a0, b0) одним множителем."""
    if not pts:
        return a0, b0
    s11 = sum(p[0] * p[0] for p in pts)
    s22 = sum(p[1] * p[1] for p in pts)
    s12 = sum(p[0] * p[1] for p in pts)
    s1y = sum(p[0] * p[2] for p in pts)
    s2y = sum(p[1] * p[2] for p in pts)
    det = s11 * s22 - s12 * s12
    distinct = len({round(p[1] / p[0], 6) if p[0] else 0 for p in pts}) >= 2
    if distinct and det > 1e-12 * max(s11 * s22, 1e-30):
        a = (s1y * s22 - s2y * s12) / det
        b = (s2y * s11 - s1y * s12) / det
        if a >= 0 and b >= 0:
            return a, b
        # граница: одна из компонент = 0
        a_only = s1y / s11 if s11 else 0
        b_only = s2y / s22 if s22 else 0
        err_a = sum((p[2] - a_only * p[0]) ** 2 for p in pts)
        err_b = sum((p[2] - b_only * p[1]) ** 2 for p in pts)
        return (max(a_only, 0), 0.0) if err_a <= err_b else (0.0, max(b_only, 0))
    # один масштаб к априорной форме
    num = sum(p[2] * (a0 * p[0] + b0 * p[1]) for p in pts)
    den = sum((a0 * p[0] + b0 * p[1]) ** 2 for p in pts)
    k = num / den if den else 1.0
    return a0 * k, b0 * k


# ------------------------------------------------------------------ выбор варианта
def pick_variant(model: dict, hw: dict | None, _g: dict | None = None):
    """Лучший вариант весов модели для железа: (variant_id | None, причина по-русски).
    Правило: полная точность (FP16/BF16), если целиком помещается в видеопамять с запасом;
    иначе сжатый вариант (на Ada/Blackwell — FP8, на картах с быстрым INT8 — INT8, на остальных — FP8:
    вычисляется через повышение точности, зато вдвое меньше скачивать и держать в памяти).
    Варианты, которые нужно импортировать вручную (url = null), выбираются только если других нет."""
    g = _g or gpu_info(hw or {})
    if not g.get("supported", True):
        g = gpu_info({"cpu_only": True, "ram_gb": g.get("ram_gb"), "cpu_cores": (hw or {}).get("cpu_cores")})
    vs = model.get("variants") or []
    if not vs:
        return None, model.get("unsupported_reason") or "нет вариантов для скачивания"
    files = _files()
    ok_list = []
    for v in vs:
        vendors = v.get("vendors") or ["nvidia", "amd", "intel", "cpu"]
        if g["vendor"] not in vendors:
            continue
        if g["vendor"] == "nvidia" and v.get("arch_ok") and g["arch"] not in v["arch_ok"]:
            continue
        manual = any((files.get(f) or {}).get("url") is None for f in v.get("files", []))
        main, total, prec = _variant_sizes(model, v)
        A = ANCHORS.get(model.get("id"), {"act_kb": 50})
        fits, _r, off, _rel = _fit(main, total, 1.0, g, A.get("two_models", False))
        headroom = (g["vram_gb"] - 1.5 - main) if not g["unified"] else 99
        full = prec in ("fp16", "bf16", "fp32")
        if full:
            score = 0 if headroom >= main * 0.15 and fits == "ok" else 3
        elif prec == "fp8":
            score = 1 if g.get("fp8") else 2
        elif prec == "int8":
            score = 1 if g.get("int8") and g["vendor"] == "nvidia" else 2
        else:
            score = 2
        rank = {"ok": 0, "offload": 10, "no": 100}[fits] + score + (50 if manual else 0)
        ok_list.append((rank, total, v, fits, manual, prec))
    if not ok_list:
        return None, "ни один вариант весов не подходит для этой видеокарты"
    ok_list.sort(key=lambda t: (t[0], t[1]))
    rank, _t, v, fits, manual, prec = ok_list[0]
    if fits == "no":
        return v["id"], "не хватает памяти даже для самого компактного варианта"
    parts = []
    if prec in ("fp16", "bf16"):
        parts.append("полная точность помещается в память")
    elif prec == "fp8":
        parts.append("FP8 исполняется аппаратно" if g.get("fp8") else
                     "FP8 — вдвое меньше памяти; на этой видеокарте считается через повышение точности")
    elif prec == "int8":
        parts.append("INT8 — компактный вариант" + (" с аппаратным ускорением" if g.get("int8") else ""))
    if fits == "offload":
        parts.append("часть весов будет в ОЗУ (медленнее)")
    if manual:
        parts.append("файл нужно скачать со страницы и импортировать вручную")
    return v["id"], "; ".join(parts)


# ------------------------------------------------------------------ «Промпт с референса» (Qwen3.5 VL)
# Генерация текста упирается в пропускную способность памяти: на каждый токен читаются все веса.
# t ≈ загрузка + (энкодер картинки + чтение промпта) + токены × (веса / пропускная способность [+ подкачка по PCIe]).
DESCRIBE_PROMPT_TOKENS = 1800     # системный промпт со схемой + запрос
DESCRIBE_OUT_FRACTION = 0.7       # обычно модель заканчивает раньше max_length


def describe_estimate(variant: dict, hw: dict, max_tokens: int = 1500, prompt_tokens: int | None = None,
                      out_tokens: int | None = None, image: bool = True) -> dict:
    """{seconds, fits: ok|offload|no, reason, megapixels, source: "estimate"} для варианта Qwen3.5 VL."""
    g = gpu_info(hw or {})
    if not g.get("supported", True):
        g = gpu_info({"cpu_only": True, "ram_gb": g.get("ram_gb"), "cpu_cores": (hw or {}).get("cpu_cores")})
    files = _files()
    size = sum(float((files.get(f) or {}).get("size_gb") or 4.0) for f in variant.get("files") or [])
    params_b = size / 2.0                                          # BF16: 2 байта на параметр
    out_tok = int(out_tokens) if out_tokens else max(64, int(max_tokens * DESCRIBE_OUT_FRACTION))
    ptok = int(prompt_tokens) if prompt_tokens else DESCRIBE_PROMPT_TOKENS   # текст без картинки — «Правка словами»
    disk = float((hw or {}).get("disk_gbps") or 1.2)
    load = 0.0 if (hw or {}).get("warm") else size / disk + 3
    ram = g["ram_gb"]
    if g["vendor"] == "cpu":
        need = size + 3.5
        mp = 0.5
        if need > ram * 0.85:
            return {"seconds": None, "fits": "no", "megapixels": mp, "source": "estimate",
                    "reason": f"не хватает ОЗУ: нужно ≈{need:.0f} ГБ, есть {ram:g} ГБ"}
        cores = int((hw or {}).get("cpu_cores") or 8)
        gflops = 12.0 * cores                                       # практическая скорость BF16→FP32 на ядро
        prefill_tok = ptok + (500 * mp / 0.5 if image else 0)
        prefill = 2 * params_b * 1e9 * prefill_tok / (gflops * 1e9)
        per_tok = size / 25.0                                       # ≈25 ГБ/с двухканальной DDR4/DDR5 на практике
        sec = load + prefill + out_tok * per_tok
        return {"seconds": round(sec, 1), "fits": "offload", "megapixels": mp, "source": "estimate",
                "reason": "нет подходящей видеокарты — модель работает на процессоре, это несколько минут"}
    mp = 1.0
    bw = 273.0 if g["unified"] else max(120.0, 420.0 * g["rel"])  # ГБ/с (2080 Super ≈ 210, 4090 ≈ 1000)
    eff = 0.55
    act = 0.8 + 0.4 * params_b / 4                                  # кеш внимания + активации, ГБ
    usable = (g["vram_gb"] - 0.8 - act) if not g["unified"] else max(g["vram_gb"], ram) * 0.85 - 6
    rel = max(0.05, g["rel"])
    prefill = (2 * params_b * 1e9 * (ptok + (1100 * mp if image else 0))) / (rel * 60e12) + 0.5
    if size <= usable:
        per_tok = size / (bw * eff)
        fits, reason = "ok", ""
    else:
        off = size - max(0.0, usable)
        if usable < 0.5 or off > ram - 5:
            return {"seconds": None, "fits": "no", "megapixels": mp, "source": "estimate",
                    "reason": f"модель ≈{size:.0f} ГБ не помещается в видеопамять ({g['vram_gb']:g} ГБ) и свободную ОЗУ"}
        pcie = float((hw or {}).get("pcie_gbps") or 11.0)
        per_tok = max(0.0, usable) / (bw * eff) + off / pcie
        fits = "offload"
        reason = (f"модель ≈{size:.1f} ГБ больше видеопамяти ({g['vram_gb']:g} ГБ): ≈{off:.1f} ГБ подкачиваются из ОЗУ "
                  f"на каждом слове — медленно; вариант поменьше будет в разы быстрее")
    sec = load + prefill + out_tok * per_tok
    return {"seconds": round(sec, 1), "fits": fits, "reason": reason, "megapixels": mp, "source": "estimate"}


def pick_describe_variant(model: dict, hw: dict | None) -> tuple[str | None, str]:
    """Самый крупный вариант, который целиком помещается в видеопамять (без видеокарты — самый лёгкий, если влезает
    в ОЗУ). При равном размере — вариант «без цензуры» (uncensored: true)."""
    vs = model.get("variants") or []
    files = _files()
    if not vs:
        return None, "нет вариантов"

    def size(v):
        return round(sum(float((files.get(f) or {}).get("size_gb") or 4.0) for f in v.get("files") or []), 0)
    pref = lambda v: 0 if v.get("uncensored") else 1  # noqa: E731
    res = [(v, describe_estimate(v, hw or {})) for v in vs]
    g = gpu_info(hw or {})
    cpu = g["vendor"] == "cpu" or not g.get("supported", True)
    fit = [v for v, r in res if r["fits"] == "ok"] if not cpu else []
    if fit:
        return min(fit, key=lambda v: (-size(v), pref(v)))["id"], "целиком помещается в видеопамять"
    ok = [v for v, r in res if r["fits"] != "no"]
    if ok:
        why = "на процессоре — самый лёгкий вариант" if cpu else "часть весов будет в ОЗУ (медленнее)"
        return min(ok, key=lambda v: (size(v), pref(v)))["id"], why
    return min(vs, key=lambda v: (size(v), pref(v)))["id"], "не хватает памяти даже для самого лёгкого варианта"
