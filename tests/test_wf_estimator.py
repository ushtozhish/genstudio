"""Юнит-тесты frames_for / snap / list_modes / estimator / pick_variant / калибровки.
Запуск: python -m pytest tests/test_wf_estimator.py   (или просто python tests/test_wf_estimator.py)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from genstudio import estimator as E  # noqa: E402
from genstudio import workflows as W  # noqa: E402

HW_2080S = {"gpu_name": "NVIDIA GeForce RTX 2080 SUPER", "vram_gb": 8, "arch": "sm_75", "vendor": "nvidia",
            "ram_gb": 32, "cpu_cores": 8}
HW_SPARK = {"gpu_name": "NVIDIA GB10", "vram_gb": 0, "arch": "sm_121", "vendor": "nvidia", "ram_gb": 128,
            "unified": True}
HW_4090 = {"gpu_name": "NVIDIA GeForce RTX 4090", "vram_gb": 24, "arch": "sm_89", "vendor": "nvidia", "ram_gb": 64}
HW_CPU = {"cpu_only": True, "ram_gb": 32, "cpu_cores": 8}
HW_AMD = {"gpu_name": "AMD Radeon RX 7900 XTX", "vram_gb": 24, "vendor": "amd", "ram_gb": 32}
HW_ARC = {"gpu_name": "Intel(R) Arc(TM) B580 Graphics", "vram_gb": 12, "vendor": "intel", "ram_gb": 32}
HW_PASCAL = {"gpu_name": "NVIDIA GeForce GTX 1080 Ti", "vram_gb": 11, "arch": "sm_61", "vendor": "nvidia",
             "ram_gb": 32}


def test_frames_for():
    assert W.frames_for("wan22_ti2v_5b", 0) == 1
    assert W.frames_for("wan22_ti2v_5b", 5) == 121          # 24 fps, 4n+1
    assert W.frames_for("wan22_ti2v_5b", 1) == 25
    assert W.frames_for("wan22_14b", 5) == 81               # 16 fps
    assert W.frames_for("wan22_14b", 1) == 17
    for s in (0.5, 1, 2, 3, 5, 7.3):
        n = W.frames_for("wan22_ti2v_5b", s)
        assert (n - 1) % 4 == 0 and n >= 5
        n = W.frames_for("ltx23", s)
        assert (n - 1) % 8 == 0 and n >= 9
        n = W.frames_for("minimax_h3", s)
        assert (n - 5) % 17 == 0 and n >= 22
        n = W.frames_for("hunyuan15", s)
        assert (n - 1) % 4 == 0
    assert W.frames_for("ltx23", 5) == 129                  # 25 fps → 125 → 8n+1 = 129
    assert W.frames_for("ltx25", 5) == 121                  # 24 fps
    assert W.frames_for("minimax_h3", 5) == 124             # 5 + 17·7
    assert W.frames_for("wan22_ti2v_5b", 1000) <= 241       # ограничение длины
    assert W.frames_for("sdxl", 5) == 1


def test_snap_resolution():
    assert W.snap_resolution("wan22_ti2v_5b", 848, 480) == (832, 480) or W.snap_resolution("wan22_ti2v_5b", 848, 480) == (864, 480)
    w, h = W.snap_resolution("wan22_ti2v_5b", 1280, 720)
    assert w % 32 == 0 and h % 32 == 0
    w, h = W.snap_resolution("ltx23", 1280, 720)
    assert w % 64 == 0 and h % 64 == 0
    assert W.snap_resolution("ideogram4", 100, 100) == (256, 256)


def test_list_modes():
    ids = [m["id"] for m in W.list_modes("wan22_ti2v_5b")]
    assert ids == ["t2v", "t2i", "i2v", "depth", "flf"]
    for m in W.load_catalog()["models"]:
        modes = W.list_modes(m["id"])
        if not m.get("supported", True):
            assert modes == []
            continue
        assert [x["id"] for x in modes] == m["modes"], m["id"]
        for md in modes:
            assert "480p" in md["presets"] and "720p" in md["presets"]
            w, h = md["presets"]["480p"]
            assert W.snap_resolution(m["id"], w, h) == (w, h), (m["id"], w, h)


def test_catalog_integrity():
    cat = W.load_catalog()
    files = cat["files"]
    for m in cat["models"]:
        assert "censorship" in m and m["censorship"]["filter"] in ("none", "builtin")
        assert m["pros"] and m["cons"] and m["license"]
        for v in m["variants"]:
            for f in v["files"]:
                assert f in files, (m["id"], f)
            for f in v.get("main_files", []):
                assert f in v["files"]
        for ex in m.get("extras", []):
            for f in ex["files"]:
                assert f in files
    for fid, f in files.items():
        assert f["dir"] in ("diffusion_models", "text_encoders", "vae", "checkpoints", "loras", "clip_vision",
                            "latent_upscale_models", "model_patches", "geometry_estimation"), fid
        assert f["filename"].endswith(".safetensors")
        assert f["url"] is None and f.get("repo_url") or f["url"].startswith("https://huggingface.co/")
    assert [m["id"] for m in cat["models"] if m.get("default_selected")] == ["wan22_ti2v_5b"]


def test_gpu_info():
    g = E.gpu_info(HW_2080S)
    assert g["tag"] == "nvidia:sm_75" and not g["bf16"] and not g["fp8"] and g["int8"]
    assert E.gpu_info(HW_SPARK)["unified"] and E.gpu_info(HW_SPARK)["fp4"]
    assert E.gpu_info(HW_AMD)["tag"] == "amd:rdna3"
    assert E.gpu_info(HW_ARC)["tag"] == "intel:xe"
    assert E.gpu_info(HW_CPU)["tag"] == "cpu"
    assert not E.gpu_info(HW_PASCAL)["supported"]
    assert E.gpu_info({"gpu_name": "NVIDIA GeForce RTX 4070 Laptop GPU", "vram_gb": 8})["laptop"]


def _est(mid, hw, seconds=5, res="480p", mode=None, calib=None, **kw):
    md = W.list_modes(mid)[0] if mode is None else [m for m in W.list_modes(mid) if m["id"] == mode][0]
    w, h = md["presets"][res]
    fr = W.frames_for(mid, seconds) if md["is_video"] else 1
    return E.estimate(mid, md["id"], w, h, fr, md["defaults"]["steps"], dict(hw, warm=True), calib,
                      cfg=md["defaults"]["cfg"], **kw)


def test_estimate_basic():
    r = _est("wan22_ti2v_5b", HW_2080S)
    assert r["source"] == "estimate" and r["fits"] in ("ok", "offload") and r["seconds"] > 0
    # больше кадров → дольше, быстрее GPU → быстрее
    assert _est("wan22_ti2v_5b", HW_2080S, 1)["seconds"] < _est("wan22_ti2v_5b", HW_2080S, 5)["seconds"]
    assert _est("wan22_ti2v_5b", HW_4090)["seconds"] < _est("wan22_ti2v_5b", HW_2080S)["seconds"]
    assert _est("wan22_ti2v_5b", HW_2080S, res="720p")["seconds"] > r["seconds"]
    # FLUX.2 dev (≈36 ГБ) на 8 ГБ + 32 ГБ ОЗУ — не пойдёт
    r = _est("flux2_dev", HW_2080S)
    assert r["fits"] == "no" and r["reason"]
    # LTX на Turing: FP32-пенальти отражено в причине
    r = _est("ltx23", HW_2080S)
    assert "BF16" in r["reason"] and r["fits"] == "offload"
    # CPU: видео — «не пойдёт» с причиной; фото — медленно
    r = _est("wan22_ti2v_5b", HW_CPU)
    assert r["fits"] == "no" and "процессоре" in r["reason"]
    r = _est("sdxl", HW_CPU)
    assert r["fits"] == "offload" and r["seconds"] > 60
    # Pascal — неподдерживаемая видеокарта, причина
    r = _est("sdxl", HW_PASCAL)
    assert "Pascal" in r["reason"]
    # неподдерживаемая модель
    assert E.estimate("hunyuan_image3", "t2i", 1024, 1024, 1, 20, HW_4090, None)["fits"] == "no"


def test_spark_anchors():
    """Якоря DGX/RTX Spark из исследования (тёплый запуск, ±35%)."""
    def near(x, y, tol=0.35):
        return abs(x - y) / y <= tol
    sp = dict(HW_SPARK, warm=True)
    r = E.estimate("wan22_14b", "t2v", 640, 640, 81, 20, sp, None, variant_id="fp16", cfg=3.5)
    assert near(r["seconds"], 370), r
    assert near(E.estimate("sdxl", "t2i", 1024, 1024, 1, 30, sp, None, cfg=7)["seconds"], 11.3)
    assert near(E.estimate("flux2_klein_9b", "t2i", 1024, 1024, 1, 4, sp, None, cfg=1)["seconds"], 4.4)
    assert near(E.estimate("qwen_image", "t2i", 1024, 1024, 1, 50, sp, None, variant_id="fp8", cfg=4)["seconds"], 61)
    assert near(E.estimate("krea2_turbo", "t2i", 1024, 1024, 1, 8, sp, None, cfg=1)["seconds"], 14)
    assert near(E.estimate("flux2_dev", "t2i", 1024, 1024, 1, 28, sp, None, variant_id="fp8")["seconds"], 138 / 1.25,
                0.5)
    assert near(E.estimate("minimax_h3", "t2v", 832, 480, 124, 20, sp, None, variant_id="int8")["seconds"], 360)


def test_offload_penalty():
    small = dict(HW_2080S, vram_gb=24, gpu_name="NVIDIA TITAN RTX")
    a = E.estimate("qwen_image", "t2i", 1024, 1024, 1, 20, dict(HW_2080S, warm=True), None, variant_id="fp8", cfg=4)
    b = E.estimate("qwen_image", "t2i", 1024, 1024, 1, 20, dict(small, warm=True), None, variant_id="fp8", cfg=4)
    assert a["fits"] == "offload" and b["fits"] == "ok"
    assert a["breakdown"]["offload_s"] > 0 and b["breakdown"]["offload_s"] == 0


def test_calibration_recovers_coefficients():
    mid = "wan22_ti2v_5b"
    a_true, b_true = 3e-4, 2e-8
    calib = {}
    for frames in (25, 49, 81):
        n = E.tokens(mid, 832, 480, frames)
        steps, passes = 2, 2
        samp = steps * passes * (a_true * n + b_true * n * n)
        calib = E.update_calibration(calib, mid, 832, 480, frames, steps, {"sampling_s": samp, "decode_s": 3.0,
                                                                           "cfg": 5}, hw=HW_2080S)
    e = calib["models"][mid]
    assert abs(e["a"] - a_true) / a_true < 1e-6 and abs(e["b"] - b_true) / b_true < 1e-6
    r = E.estimate(mid, "t2v", 832, 480, 121, 20, dict(HW_2080S, warm=True), calib, cfg=5)
    assert r["source"] == "calibrated"
    n = E.tokens(mid, 832, 480, 121)
    assert abs(r["breakdown"]["sampling_s"] - 20 * 2 * (a_true * n + b_true * n * n)) < 0.2
    # другие модели получают машинный коэффициент k, но остаются «оценкой»
    r2 = E.estimate("hunyuan15", "t2v", 848, 480, 49, 20, dict(HW_2080S, warm=True), calib, cfg=6)
    assert r2["source"] == "estimate"
    # одна точка: масштабирование априорной формы
    c1 = E.update_calibration({}, "sdxl", 1024, 1024, 1, 30, {"total_s": 40.0}, hw=HW_2080S)
    assert c1["models"]["sdxl"]["n"] == 1
    r3 = E.estimate("sdxl", "t2i", 1024, 1024, 1, 30, dict(HW_2080S, warm=True), c1, cfg=7)
    assert r3["source"] == "calibrated" and 25 < r3["seconds"] < 55


def test_pick_variant():
    cat = {m["id"]: m for m in W.load_catalog()["models"]}
    vid, why = E.pick_variant(cat["wan22_ti2v_5b"], HW_2080S)
    assert vid == "fp16_as_fp8" and why                     # 10 ГБ FP16 не помещается в 8 ГБ
    assert E.pick_variant(cat["wan22_ti2v_5b"], HW_4090)[0] == "fp16"
    assert E.pick_variant(cat["wan22_14b"], HW_2080S)[0] == "fp8"
    assert E.pick_variant(cat["wan22_14b"], HW_SPARK)[0] == "fp16"
    assert E.pick_variant(cat["minimax_h3"], HW_2080S)[0] == "int8"       # NVFP4-энкодер только Blackwell
    assert E.pick_variant(cat["minimax_h3"], HW_SPARK)[0] == "int8_nvfp4te"
    assert E.pick_variant(cat["ltx23"], HW_4090)[0] != "uncensored_fp8"     # ручной импорт — не по умолчанию
    assert E.pick_variant(cat["sdxl"], HW_CPU)[0] == "fp16"
    assert E.pick_variant(cat["sdxl"], HW_PASCAL)[0] == "fp16"
    assert E.pick_variant(cat["hunyuan_image3"], HW_4090)[0] is None
    assert W.pick_variant(cat["sdxl"], HW_AMD)[0] == "fp16"


def test_table_480p():
    rows = E.table_480p("wan22_ti2v_5b", "t2v", dict(HW_2080S, warm=True), None)
    assert [r["label"] for r in rows] == ["Фото", "1 с", "2 с", "3 с", "5 с"]
    secs = [r["seconds"] for r in rows]
    assert secs == sorted(secs)
    assert len(E.table_480p("sdxl", "t2i", HW_2080S, None)) == 1


if __name__ == "__main__":
    import inspect
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and inspect.isfunction(fn):
            fn()
            n += 1
            print("OK", name)
    print(n, "tests passed")


def test_reference_modes_and_cost():
    cat = W.load_catalog()
    inst = {k: v["filename"] for k, v in cat["files"].items()}
    for mid, mode, mx in (("flux2_dev", "ref", 6), ("flux2_klein_4b", "ref", 4), ("flux2_klein_9b", "ref", 4),
                          ("krea2_turbo", "ref", 3)):
        md = [m for m in W.list_modes(mid) if m["id"] == mode][0]
        assert md["reference"]["kind"] == "images" and md["reference"]["max"] == mx
        files = {f"ref_image_{i}": "x.png" for i in range(1, mx + 1)}
        p = W.build_prompt(mid, mode, {"prompt": "x"}, files, inst)
        loads = [n for n in p.values() if n["class_type"] == "LoadImage"]
        assert len(loads) == mx
    for mid, mode in (("qwen_image", "control"), ("ltx23", "control"), ("wan22_ti2v_5b", "depth")):
        md = [m for m in W.list_modes(mid) if m["id"] == mode][0]
        pre = [o for o in md["options"] if o["id"] == "control_preprocess"][0]
        assert {c[0] for c in pre["choices"]} == {"pose", "depth", "canny", "none"}
        need = W.required_files(mid, mode, {"control_preprocess": "pose"})
        assert "sdpose_wholebody_fp16" in need
        assert "da3_mono_large" in W.required_files(mid, mode, {"control_preprocess": "depth"})
    base = E.estimate("flux2_klein_4b", "t2i", 1024, 1024, 1, 4, dict(HW_4090, warm=True), {})
    r1 = E.estimate("flux2_klein_4b", "ref", 1024, 1024, 1, 4, dict(HW_4090, warm=True), {}, n_refs=1)
    r4 = E.estimate("flux2_klein_4b", "ref", 1024, 1024, 1, 4, dict(HW_4090, warm=True), {}, n_refs=4)
    assert base["seconds"] < r1["seconds"] < r4["seconds"]
    v = E.estimate("wan22_ti2v_5b", "depth", 832, 480, 49, 20, dict(HW_4090, warm=True), {})
    vp = E.estimate("wan22_ti2v_5b", "depth", 832, 480, 49, 20, dict(HW_4090, warm=True), {}, preprocess="pose")
    vi = E.estimate("wan22_ti2v_5b", "depth", 832, 480, 49, 20, dict(HW_4090, warm=True), {}, preprocess="pose",
                    control_is_image=True)
    assert v["seconds"] < vi["seconds"] < vp["seconds"]
    lc = E.estimate("ltx23", "control", 896, 512, 49, 8, dict(HW_4090, warm=True), {})
    assert lc["breakdown"]["ref_tokens"] > 0
