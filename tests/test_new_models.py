"""Z-Image-Turbo, Z-Image (базовая), Anima и Anima Turbo: каталог (общие файлы), графы по официальным шаблонам,
быстрый режим, Civitai-базы для поиска LoRA, вшивание, прогноз и выбор варианта."""
from genstudio import civitai as C
from genstudio import estimator as E
from genstudio import workflows as W


def _inst(*model_ids):
    cat = W.load_catalog()
    inst = {}
    for m in cat["models"]:
        if m["id"] in model_ids:
            for v in m["variants"]:
                for f in v["files"]:
                    inst[f] = cat["files"][f]["filename"]
            for e in m.get("extras") or []:
                for f in e["files"]:
                    inst[f] = cat["files"][f]["filename"]
    for f in ("sdpose_wholebody_fp16", "da3_mono_large"):
        inst[f] = cat["files"][f]["filename"]
    return inst


def _by(p, cls):
    return [n for n in p.values() if n["class_type"] == cls]


def test_catalog_shared_files():
    cat = W.load_catalog()
    ms = {m["id"]: m for m in cat["models"]}
    for mid in ("z_image_turbo", "z_image", "anima", "anima_turbo"):
        assert ms[mid]["kind"] == "image" and ms[mid]["pros"] and ms[mid]["cons"]
    zt = ms["z_image_turbo"]
    assert {v["id"] for v in zt["variants"]} == {"bf16", "int8", "nvfp4"}
    # энкодер и VAE — те же файлы каталога, что у FLUX.2 klein / FLUX.1 (не качаются второй раз)
    assert {"qwen3_4b", "flux_ae"} <= set(zt["variants"][0]["files"])
    assert "qwen3_4b_fp8" in zt["variants"][1]["files"]
    assert "qwen_image_vae" in ms["anima"]["variants"][0]["files"]          # тот же VAE, что у Krea 2
    assert "Некоммерческая" in " ".join(ms["anima"]["cons"]) and "Non-Commercial" in ms["anima"]["license"]
    assert ms["anima"]["prompt_lang"] == "en_better" and "Danbooru" in ms["anima"]["prompt_lang_note"]
    assert cat["files"]["zit_fun_union"]["dir"] == "model_patches"
    assert ms["anima"]["censorship"]["filter"] == "none" and "uncensored" in ms["anima"]["censorship"]["note"]
    assert cat["files"]["anima_aesthetic"]["filename"] == "anima-aesthetic-v1.0.safetensors"
    assert [m["id"] for m in cat["models"] if m.get("default_selected")] == ["wan22_ti2v_5b"]


def test_z_image_graphs():
    inst = _inst("z_image_turbo", "z_image")
    p = W.build_prompt("z_image_turbo", "t2i", {"prompt": "a cat", "variant": "int8"}, {}, inst)
    ks = _by(p, "KSampler")[0]["inputs"]
    assert (ks["steps"], ks["cfg"], ks["sampler_name"], ks["scheduler"]) == (8, 1.0, "res_multistep", "simple")
    assert _by(p, "CLIPLoader")[0]["inputs"]["type"] == "lumina2"
    assert _by(p, "CLIPLoader")[0]["inputs"]["clip_name"] == "qwen_3_4b_fp8_mixed.safetensors"
    assert _by(p, "UNETLoader")[0]["inputs"]["unet_name"] == "z_image_turbo_int8_convrot.safetensors"
    assert _by(p, "ModelSamplingAuraFlow")[0]["inputs"]["shift"] == 3.0
    assert _by(p, "ConditioningZeroOut") and _by(p, "EmptySD3LatentImage")
    p = W.build_prompt("z_image", "t2i", {"prompt": "a cat", "negative": "blurry"}, {}, inst)
    ks = _by(p, "KSampler")[0]["inputs"]
    assert (ks["steps"], ks["cfg"]) == (25, 4.0) and not _by(p, "ConditioningZeroOut")
    assert any(n["inputs"].get("text") == "blurry" for n in _by(p, "CLIPTextEncode"))
    p = W.build_prompt("z_image_turbo", "control", {"prompt": "x", "control_preprocess": "canny"},
                       {"control_image": "a.png"}, inst)
    assert _by(p, "ModelPatchLoader")[0]["inputs"]["name"] == "Z-Image-Turbo-Fun-Controlnet-Union.safetensors"
    assert _by(p, "QwenImageDiffsynthControlnet") and _by(p, "Canny")[0]["inputs"]["low_threshold"] == 0.1
    assert "zit_fun_union" in W.required_files("z_image_turbo", "control", {"control_preprocess": "canny"})
    assert W.bake_info("z_image_turbo", "bf16")["supported"] and W.bake_info("z_image", "int8")["supported"]


def test_anima_graphs():
    inst = _inst("anima", "anima_turbo")
    p = W.build_prompt("anima", "t2i", {"prompt": "1girl, solo", "variant": "base"}, {}, inst)
    ks = _by(p, "KSampler")[0]["inputs"]
    assert (ks["steps"], ks["cfg"], ks["sampler_name"], ks["scheduler"]) == (30, 4.0, "euler", "simple")
    assert _by(p, "CLIPLoader")[0]["inputs"] == {"clip_name": "qwen_3_06b_base.safetensors", "type": "stable_diffusion",
                                                  "device": "default"}
    assert _by(p, "UNETLoader")[0]["inputs"]["unet_name"] == "anima-base-v1.0.safetensors"
    assert any("score_1" in n["inputs"]["text"] for n in _by(p, "CLIPTextEncode"))       # негатив из карточки
    assert not _by(p, "LoraLoaderModelOnly")
    neg = next(n["inputs"]["text"] for n in _by(p, "CLIPTextEncode") if "score_1" in n["inputs"]["text"])
    assert "mosaic censoring" in neg and "bar censor" in neg
    assert "uncensored" in W.list_modes("anima")[0]["notes"]
    p = W.build_prompt("anima_turbo", "t2i", {"prompt": "x"}, {}, inst)
    ks = _by(p, "KSampler")[0]["inputs"]
    assert (ks["steps"], ks["cfg"]) == (8, 1.0)
    assert _by(p, "UNETLoader")[0]["inputs"]["unet_name"] == "anima-turbo-v1.1.safetensors"
    assert W.bake_info("anima", "aesthetic")["supported"]


def test_civitai_bases_and_estimates():
    enum = ["ZImageTurbo", "ZImageBase", "Anima", "Qwen", "SDXL 1.0", "Animagine"]
    assert C.match_bases("z_image_turbo", enum) == ["ZImageTurbo"]
    assert C.match_bases("z_image", enum) == ["ZImageBase"]
    assert C.match_bases("anima", enum) == ["Anima"]
    assert C.match_bases("qwen_image", enum) == ["Qwen"]
    hw = dict(gpu_name="NVIDIA GeForce RTX 2080 SUPER", vram_gb=8, ram_gb=32, arch="sm_75", vendor="nvidia")
    cat = {m["id"]: m for m in W.load_catalog()["models"]}
    assert E.pick_variant(cat["z_image_turbo"], hw)[0] == "int8"         # BF16 12,3 ГБ не влезает в 8 ГБ
    t = E.estimate("z_image_turbo", "t2i", 1024, 1024, 1, 8, dict(hw, warm=True), None, variant_id="int8", cfg=1)
    b = E.estimate("z_image", "t2i", 1024, 1024, 1, 25, dict(hw, warm=True), None, variant_id="int8", cfg=4)
    assert t["fits"] == "ok" and b["seconds"] > 4 * t["seconds"]
    a = E.estimate("anima", "t2i", 1024, 1024, 1, 30, dict(hw, warm=True), None, cfg=4)
    at = E.estimate("anima_turbo", "t2i", 1024, 1024, 1, 8, dict(hw, warm=True), None, cfg=1)
    assert a["fits"] == "ok" and a["seconds"] > 4 * at["seconds"]
    spark = dict(gpu_name="NVIDIA RTX Spark", vram_gb=128, ram_gb=128, arch="sm_121", vendor="nvidia", unified=True)
    assert abs(E.estimate("z_image_turbo", "t2i", 1024, 1024, 1, 8, dict(spark, warm=True), None, cfg=1)["seconds"] - 8.0) < 2
    nv = next(v for v in cat["z_image_turbo"]["variants"] if v["id"] == "nvfp4")
    assert "sm_75" not in nv["arch_ok"]


def test_nsfw_levels_per_model():
    import json
    from pathlib import Path
    cat = json.loads((Path(__file__).resolve().parents[1] / "genstudio" / "catalog.json").read_text("utf-8"))
    lv = {m["id"]: (m.get("censorship") or {}).get("nsfw") for m in cat["models"] if m.get("kind") != "describe"}
    assert lv["z_image_turbo"] == "good" and lv["flux2_klein_4b"] == "poor" and lv["sdxl"] == "weak"
    assert all(v in ("good", "weak", "poor", "unknown") for v in lv.values())
