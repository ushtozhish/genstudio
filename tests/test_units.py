"""Модульные тесты: железо, extra_model_paths.yaml, сравнение версий, разбор ошибок."""
import json

import yaml

from genstudio import hardware, modelpaths, updater, netutil
from genstudio.comfy_client import outputs_from_history, _format_prompt_error


def test_nvidia_smi_parse():
    g = hardware.parse_nvidia_smi_csv("NVIDIA GeForce RTX 2080 SUPER, 8192, 581.57, 7.5\nNVIDIA GB10, [N/A], 580.95, 12.1\n")
    assert g[0]["arch"] == "sm_75" and g[0]["vram_gb"] == 8.0 and g[0]["arch_name"] == "Turing"
    assert g[1]["arch"] == "sm_121" and g[1]["unified"] is True
    assert hardware.parse_cuda_version("| NVIDIA-SMI 581.57   Driver Version: 581.57   CUDA Version: 13.0 |") == "13.0"
    # старый драйвер без compute_cap — архитектура по имени
    g2 = hardware.parse_nvidia_smi_csv("NVIDIA GeForce RTX 4090, 24564, 560.10")
    assert g2[0]["arch"] == "sm_89"


def test_driver_and_flavor():
    assert hardware.driver_ok("581.57") and hardware.driver_ok("580.00")
    assert not hardware.driver_ok("566.36") and not hardware.driver_ok(None)
    nv = {"vendor": "nvidia", "arch": "sm_75", "driver": "581.57"}
    assert hardware.expected_flavor(nv) == "nvidia"
    assert hardware.expected_flavor({**nv, "driver": "560.0"}) == "nvidia_cu126"
    assert hardware.expected_flavor({**nv, "arch": "sm_61"}) == "nvidia_cu126"
    assert hardware.expected_flavor({"vendor": "amd", "integrated": False}) == "amd"
    assert hardware.expected_flavor({"vendor": "intel", "integrated": True}) == "cpu"
    assert hardware.expected_flavor(None) == "cpu"
    assert hardware.vendor_of("AMD Radeon RX 7900 XTX") == "amd"
    assert hardware.vendor_of("Intel(R) Arc(TM) A770 Graphics", "PCI\\VEN_8086") == "intel"


def test_capability():
    arm = {"cpu_info": {"arm64": True, "os": "Windows", "cores": 12}, "gpu": None, "ram_gb": 64}
    assert hardware.capability(arm)["level"] == "no"
    weak = {"cpu_info": {"cores": 2, "os": "Windows"}, "gpu": None, "ram_gb": 8}
    assert hardware.capability(weak)["level"] == "no"
    cpu = {"cpu_info": {"cores": 16, "os": "Windows"}, "gpu": None, "ram_gb": 64}
    assert hardware.capability(cpu)["level"] == "slow"
    old = {"cpu_info": {"cores": 8}, "gpu": {"vendor": "nvidia", "driver": "552.0"}, "ram_gb": 32, "engine_flavor": "nvidia"}
    c = hardware.capability(old)
    assert c["level"] == "no" and "драйвер" in c["reason"].lower()
    ok = {"cpu_info": {"cores": 8}, "gpu": {"vendor": "nvidia", "driver": "581.57"}, "ram_gb": 32, "engine_flavor": "nvidia"}
    assert hardware.capability(ok)["level"] == "ok"


def test_detect_with_fake_hw(env):
    hw = hardware.detect(refresh=True)
    assert hw["gpu"]["name"].startswith("NVIDIA GeForce RTX 2080")
    assert hw["expected_flavor"] == "nvidia" and hw["capability"]["level"] == "ok"
    assert hw["machine_id"].endswith("NVIDIA_GeForce_RTX_2080_SUPER")
    (env / "appdata" / "engine.json").write_text(json.dumps({"flavor": "cpu"}), "utf-8")
    hw = hardware.detect(refresh=True)
    assert hw["flavor_mismatch"] is True


def test_yaml_roundtrip(tmp_path):
    txt = modelpaths.build_yaml(r"D:\GenStudio_Models", [{"types": {"loras": [r"E:\Forge\models\Lora"]}}],
                                {"vae": [r"C:\x y\vae", r"C:\x y\vae"]})
    d = yaml.safe_load(txt)
    assert d["genstudio"]["base_path"] == r"D:\GenStudio_Models" and d["genstudio"]["is_default"] is True
    assert d["genstudio_extra_1"]["loras"].split("\n")[0] == r"E:\Forge\models\Lora"
    assert d["genstudio_attached"]["vae"].strip() == r"C:\x y\vae"  # дубликаты убраны
    assert d["genstudio_fixes"]["custom_nodes"] == str(modelpaths.FIXES_DIR)
    assert (modelpaths.FIXES_DIR / "genstudio_fixes" / "__init__.py").exists()
    assert set(yaml.safe_load(modelpaths.build_yaml(None, [], {}))) <= {"genstudio_fixes"}
    f = tmp_path / "e.yaml"
    assert modelpaths.write_yaml(f, txt) is True
    assert modelpaths.write_yaml(f, txt) is False


def test_detect_layout(tmp_path):
    forge = tmp_path / "forge"
    (forge / "models" / "Stable-diffusion").mkdir(parents=True)
    (forge / "models" / "Lora").mkdir()
    lay, types = modelpaths.detect_layout(forge)
    assert lay == "forge" and "checkpoints" in types and "loras" in types
    comfy = tmp_path / "ComfyUI"
    (comfy / "models" / "unet").mkdir(parents=True)
    (comfy / "models" / "clip").mkdir()
    lay, types = modelpaths.detect_layout(comfy)
    assert lay == "comfyui" and "diffusion_models" in types and "text_encoders" in types
    assert modelpaths.detect_layout(tmp_path / "nothing")[0] == "flat"


def test_compare_file_and_versions():
    assert updater.compare_file({"etag": "a", "size": 10}, {"etag": "b", "size": 10})[0]
    assert not updater.compare_file({"etag": "a", "size": 10}, {"etag": "a", "size": 10, "commit": "zz"})[0]
    assert updater.compare_file({"size": 10}, {"etag": "x", "size": 11})[0]
    assert not updater.compare_file({"size": 10}, {"etag": "x", "size": 10})[0]
    assert updater.compare_file({"commit": "c1"}, {"commit": "c2"})[0]
    assert updater.parse_version("v0.47.1") > updater.parse_version("0.46.0")
    assert not updater.parse_version("v0.46.0") > updater.parse_version("0.46.0")


def test_remote_meta():
    m = netutil.remote_meta({"X-Linked-Etag": '"abc"', "X-Linked-Size": "123", "X-Repo-Commit": "c0ffee",
                             "Location": "https://cdn/x", "Content-Length": "1100"}, 302)
    assert m == {"etag": "abc", "commit": "c0ffee", "size": 123, "location": "https://cdn/x"}
    m = netutil.remote_meta({"ETag": 'W/"e1"', "Content-Length": "55"}, 200)
    assert m["etag"] == "e1" and m["size"] == 55
    assert "Authorization" in netutil.headers_for("https://huggingface.co/x", "hf_t")
    assert "Authorization" not in netutil.headers_for("https://example.com/x", "hf_t")


def test_history_outputs_and_errors():
    h = {"outputs": {"9": {"images": [{"filename": "a.mp4", "subfolder": "GenStudio", "type": "output"}], "animated": [True]},
                     "5": {"images": [{"filename": "tmp.png", "subfolder": "", "type": "temp"}]}}}
    outs = outputs_from_history(h)
    assert len(outs) == 1 and outs[0]["animated"] and outs[0]["subfolder"] == "GenStudio"
    msg = _format_prompt_error({"error": {"message": "Prompt outputs failed validation"},
                                "node_errors": {"1": {"class_type": "UNETLoader", "errors": [{"type": "value_not_in_list", "details": "unet_name: 'x' not in []"}]}}})
    assert "UNETLoader" in msg and "не найден" in msg


def test_size_matches_real_hf_sizes():
    """Реальные размеры файлов, скачанных с Hugging Face (байты), должны совпадать с size_gb каталога."""
    import json
    from pathlib import Path
    from genstudio.models import size_matches
    cat = json.loads((Path(__file__).resolve().parents[1] / "genstudio" / "catalog.json").read_text("utf-8"))
    real = {"umt5_xxl_fp8_e4m3fn_scaled.safetensors": 6735906897,
            "wan2.2_fun_control_5B_bf16.safetensors": 10003303280,
            "wan2.2_fun_inpaint_5B_bf16.safetensors": 10000937656,
            "wan2.2_ti2v_5B_fp16.safetensors": 9999658848,
            "wan2.2_vae.safetensors": 1409400960}
    seen = 0
    for f in cat["files"].values():
        n = f["filename"].split("/")[-1]
        if n in real:
            assert size_matches(f, real[n]) is not False, n
            seen += 1
    assert seen == 5


def test_loose_files_in_models_root_are_adopted(tmp_path, monkeypatch):
    """Файлы, положенные прямо в корень папки моделей, раскладываются по подпапкам и считаются установленными."""
    monkeypatch.delenv("GENSTUDIO_CI", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    from genstudio.config import Config
    from genstudio.models import ModelManager
    md = tmp_path / "AI Models"
    md.mkdir()
    cfg = Config(path=tmp_path / "cfg.json") if "path" in Config.__init__.__code__.co_varnames else Config()
    cfg.update({"models_dir": str(md)})
    mm = ModelManager(cfg)
    files = mm.files()
    vae = next(f for f in files.values() if f["filename"].endswith("wan2.2_vae.safetensors"))
    p = md / "wan2.2_vae.safetensors"
    with open(p, "wb") as fh:
        fh.truncate(int(float(vae["size_gb"]) * 1e9))  # разреженный файл нужного размера
    mm.ensure_dirs()
    mm.reconcile()
    assert (md / vae.get("dir", "vae") / "wan2.2_vae.safetensors").exists()
    assert not p.exists()
    assert any(r["action"] == "moved" for r in mm.last_found)
