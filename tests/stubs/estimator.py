"""Заглушка estimator.py (агент WF) — только для тестов APP."""


def estimate(model_id, mode_id, width, height, frames, steps, hw, calib=None, **_kw):
    n = (width / 32) * (height / 32) * ((frames - 1) // 4 + 1)
    c = (calib or {}).get(model_id)
    vram = hw.get("vram_gb") or 0
    fits = "ok" if vram >= 12 else ("offload" if vram + (hw.get("ram_gb") or 0) > 20 else "no")
    if hw.get("cpu_only"):
        fits = "offload"
    if c:
        return {"seconds": c["load"] + steps * c["k"] * n + frames * 0.05, "source": "calibrated", "fits": fits}
    return {"seconds": 20 + steps * 0.0006 * n * (1 + n / 20000) + frames * 0.1, "source": "estimate", "fits": fits}


def update_calibration(calib, model_id, width, height, frames, steps, measured, **_kw):
    calib = dict(calib or {})
    n = (width / 32) * (height / 32) * ((frames - 1) // 4 + 1)
    per = measured.get("per_step") or (measured["total"] / max(1, steps))
    calib[model_id] = {"load": measured.get("load") or 1.0, "k": per / max(1, n), "n": calib.get(model_id, {}).get("n", 0) + 1}
    return calib
