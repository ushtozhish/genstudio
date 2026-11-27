"""Определение железа: GPU (nvidia-smi), VRAM, драйвер, архитектура, ОЗУ, диски."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil

from .paths import IS_WINDOWS

CREATE_NO_WINDOW = 0x08000000

# CUDA 13 (cu130) требует драйвер R580+ (Windows 580.xx и новее)
MIN_DRIVER_CU130 = 580.0

ARCH_NAMES = {
    "sm_61": "Pascal", "sm_70": "Volta", "sm_75": "Turing", "sm_80": "Ampere", "sm_86": "Ampere",
    "sm_87": "Ampere", "sm_89": "Ada Lovelace", "sm_90": "Hopper", "sm_100": "Blackwell",
    "sm_103": "Blackwell", "sm_120": "Blackwell", "sm_121": "Blackwell (GB10)",
}

# Запасное определение архитектуры по названию, если nvidia-smi не отдаёт compute_cap
_NAME_ARCH = [
    (r"\b(N1X|GB10|DGX Spark|RTX Spark)\b", "sm_121"),
    (r"RTX\s*PRO\s*\d{4}\s*Blackwell|RTX\s*50\d0", "sm_120"),
    (r"RTX\s*40\d0|RTX\s*\d{4}\s*Ada|L40|L4\b", "sm_89"),
    (r"RTX\s*30\d0|RTX\s*A\d{4}|A40|A10\b", "sm_86"),
    (r"A100|A30\b", "sm_80"),
    (r"H100|H200", "sm_90"),
    (r"RTX\s*20\d0|GTX\s*16\d0|TITAN RTX|Quadro RTX|T4\b", "sm_75"),
    (r"GTX\s*10\d0|TITAN X|P40|P100", "sm_61"),
]


def _run(cmd: list[str], timeout: float = 8.0) -> str | None:
    try:
        kw: dict[str, Any] = {"capture_output": True, "text": True, "timeout": timeout}
        if IS_WINDOWS:
            kw["creationflags"] = CREATE_NO_WINDOW
        r = subprocess.run(cmd, **kw)
        if r.returncode != 0:
            return None
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return None


def find_nvidia_smi() -> str | None:
    p = shutil.which("nvidia-smi")
    if p:
        return p
    if IS_WINDOWS:
        for c in (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe",
                  Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"):
            if c.exists():
                return str(c)
    return None


def arch_from_name(name: str) -> str | None:
    for pat, arch in _NAME_ARCH:
        if re.search(pat, name, re.I):
            return arch
    return None


def _num(v: str) -> float | None:
    try:
        return float(v.strip())
    except (ValueError, AttributeError):
        return None


def parse_nvidia_smi_csv(text: str) -> list[dict[str, Any]]:
    """Строки формата name, memory.total [MiB], driver_version, compute_cap (csv,noheader,nounits)."""
    gpus = []
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3 or not parts[0]:
            continue
        name = parts[0]
        mem = _num(parts[1])
        driver = parts[2]
        cc = parts[3] if len(parts) > 3 else ""
        arch = None
        if re.fullmatch(r"\d+\.\d+", cc or ""):
            ma, mi = cc.split(".")
            arch = f"sm_{int(ma)}{int(mi)}"
        arch = arch or arch_from_name(name)
        gpus.append({
            "name": name,
            "vram_gb": round(mem / 1024, 1) if mem else None,
            "driver": driver,
            "compute_cap": cc if arch else "",
            "arch": arch,
            "arch_name": ARCH_NAMES.get(arch or "", ""),
            "unified": mem is None,  # [N/A] у памяти — общая (Spark/GB10)
        })
    return gpus


def parse_cuda_version(text: str) -> str | None:
    m = re.search(r"CUDA Version:\s*([\d.]+)", text or "")
    return m.group(1) if m else None


def driver_ok(driver: str | None) -> bool:
    if not driver:
        return False
    m = re.match(r"(\d+)(?:\.(\d+))?", driver)
    if not m:
        return False
    return float(f"{m.group(1)}.{m.group(2) or 0}") >= MIN_DRIVER_CU130


def detect_gpus() -> tuple[list[dict[str, Any]], str | None]:
    smi = find_nvidia_smi()
    if not smi:
        return [], None
    out = _run([smi, "--query-gpu=name,memory.total,driver_version,compute_cap",
                "--format=csv,noheader,nounits"])
    if out is None:  # старые драйверы не знают compute_cap
        out = _run([smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
    gpus = parse_nvidia_smi_csv(out or "")
    cuda = parse_cuda_version(_run([smi]) or "")
    return gpus, cuda


def _win_drive_info(root: str) -> tuple[int, str]:
    """(тип диска, метка) через WinAPI."""
    import ctypes
    k32 = ctypes.windll.kernel32
    dtype = k32.GetDriveTypeW(ctypes.c_wchar_p(root))
    buf = ctypes.create_unicode_buffer(261)
    fs = ctypes.create_unicode_buffer(261)
    ok = k32.GetVolumeInformationW(ctypes.c_wchar_p(root), buf, 261, None, None, None, fs, 261)
    return dtype, (buf.value if ok else "")


_PSEUDO_FS = {"proc", "sysfs", "tmpfs", "devtmpfs", "overlay", "squashfs", "cgroup", "cgroup2",
              "devpts", "mqueue", "tracefs", "debugfs", "securityfs", "pstore", "autofs", "fusectl",
              "configfs", "binfmt_misc", "nsfs", "ramfs", "hugetlbfs", "efivarfs", "bpf"}


def disks() -> list[dict[str, Any]]:
    res: list[dict[str, Any]] = []
    seen = set()
    try:
        parts = psutil.disk_partitions(all=False)
    except OSError:
        parts = []
    for p in parts:
        mp = p.mountpoint
        if mp in seen:
            continue
        label = ""
        kind = "fixed"
        if IS_WINDOWS:
            try:
                dtype, label = _win_drive_info(mp)
            except Exception:
                dtype = 3
            if dtype not in (2, 3):  # 2 — съёмный, 3 — локальный; сеть/CD пропускаем
                continue
            kind = "removable" if dtype == 2 else "fixed"
        else:
            if p.fstype in _PSEUDO_FS or mp.startswith(("/proc", "/sys", "/dev", "/run", "/snap", "/boot/efi")):
                continue
        try:
            u = psutil.disk_usage(mp)
        except OSError:
            continue
        if u.total < 2 * 1024**3:
            continue
        seen.add(mp)
        res.append({"mount": mp, "label": label, "fs": p.fstype, "kind": kind,
                    "total_gb": round(u.total / 1024**3, 1), "free_gb": round(u.free / 1024**3, 1)})
    if not res:
        try:
            u = psutil.disk_usage(str(Path.home()))
            res.append({"mount": str(Path.home().anchor or "/"), "label": "", "fs": "", "kind": "fixed",
                        "total_gb": round(u.total / 1024**3, 1), "free_gb": round(u.free / 1024**3, 1)})
        except OSError:
            pass
    return res


def free_space_gb(path: str | Path) -> float | None:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return round(psutil.disk_usage(str(p)).free / 1024**3, 1)
    except OSError:
        return None


def ram_gb() -> float:
    return round(psutil.virtual_memory().total / 1024**3, 1)


def summary_for_estimator(hw: dict[str, Any]) -> dict[str, Any]:
    """Плоский словарь для estimator.estimate(hw=...)."""
    g = hw.get("gpu") or {}
    vram = g.get("vram_gb")
    if g.get("unified") and not vram:
        vram = hw.get("ram_gb")
    return {
        "gpu": g.get("name"), "gpu_name": g.get("name"), "vram_gb": vram or 0,
        "arch": g.get("arch"), "sm": g.get("arch"), "compute_cap": g.get("compute_cap"),
        "unified": bool(g.get("unified")), "ram_gb": hw.get("ram_gb"), "driver": g.get("driver"),
        "vendor": g.get("vendor") or ("cpu" if not g else None), "integrated": bool(g.get("integrated")),
        "cpu_cores": (hw.get("cpu_info") or {}).get("cores"), "engine_flavor": hw.get("engine_flavor"),
        "cpu_only": (not g) or hw.get("engine_flavor") == "cpu",
    }


_cache: dict[str, Any] = {}


# ---------------- AMD / Intel / прочие адаптеры (Windows) ----------------
_VIRTUAL = re.compile(r"Microsoft Basic|Remote Display|Parsec|Virtual|Hyper-V|VMware|VirtualBox|"
                      r"Citrix|Meta Virtual|Splashtop|Dameware|Indirect Display|Spacedesk", re.I)


def vendor_of(name: str, pnp: str = "") -> str:
    s = f"{name} {pnp}".upper()
    if "VEN_10DE" in s or "NVIDIA" in s or "GEFORCE" in s or "QUADRO" in s:
        return "nvidia"
    if "VEN_1002" in s or "VEN_1022" in s or "AMD" in s or "RADEON" in s:
        return "amd"
    if "VEN_8086" in s or "INTEL" in s:
        return "intel"
    if "QUALCOMM" in s or "ADRENO" in s or "VEN_QCOM" in s:
        return "qualcomm"
    return "other"


def _win_registry_adapters() -> list[dict[str, Any]]:
    """Адаптеры из реестра класса Display: имя, VRAM (qwMemorySize — без ограничения 4 ГБ у WMI)."""
    res = []
    try:
        import winreg
    except ImportError:
        return res
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base)
    except OSError:
        return res
    i = 0
    while True:
        try:
            sub = winreg.EnumKey(root, i)
        except OSError:
            break
        i += 1
        if not re.fullmatch(r"\d{4}", sub):
            continue
        try:
            k = winreg.OpenKey(root, sub)
        except OSError:
            continue
        def val(n):
            try:
                return winreg.QueryValueEx(k, n)[0]
            except OSError:
                return None
        name = val("DriverDesc") or ""
        mem = val("HardwareInformation.qwMemorySize")
        if mem is None:
            m2 = val("HardwareInformation.MemorySize")
            if isinstance(m2, bytes) and len(m2) >= 4:
                m2 = int.from_bytes(m2[:8], "little")
            mem = m2
        if isinstance(mem, bytes):
            mem = int.from_bytes(mem[:8], "little")
        res.append({"name": name, "vram_bytes": int(mem) if isinstance(mem, int) else None,
                    "driver": val("DriverVersion") or "", "pnp": val("MatchingDeviceId") or ""})
    return res


def _win_wmi_adapters() -> list[dict[str, Any]]:
    out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,DriverVersion,PNPDeviceID "
                "| ConvertTo-Json -Compress"], timeout=15)
    if not out:
        return []
    import json
    try:
        data = json.loads(out)
    except ValueError:
        return []
    if isinstance(data, dict):
        data = [data]
    return [{"name": d.get("Name") or "", "vram_bytes": d.get("AdapterRAM"), "driver": d.get("DriverVersion") or "",
             "pnp": d.get("PNPDeviceID") or ""} for d in data]


def other_adapters() -> list[dict[str, Any]]:
    """Все не-NVIDIA (и NVIDIA без nvidia-smi) видеоадаптеры."""
    if not IS_WINDOWS:
        return _linux_adapters()
    raw = _win_registry_adapters()
    wmi = _win_wmi_adapters()
    # WMI ограничивает AdapterRAM 4 ГБ — берём реестр, WMI только как запасной источник имён
    names = {r["name"] for r in raw}
    for w in wmi:
        if w["name"] and w["name"] not in names:
            raw.append(w)
    res = []
    for a in raw:
        if not a["name"] or _VIRTUAL.search(a["name"]):
            continue
        vb = a.get("vram_bytes")
        res.append({"name": a["name"], "vendor": vendor_of(a["name"], a.get("pnp", "")),
                    "vram_gb": round(vb / 1024**3, 1) if vb else None, "driver": a.get("driver", ""),
                    "arch": None, "arch_name": "", "compute_cap": "", "unified": False,
                    "integrated": _is_integrated(a["name"], vb)})
    return res


def _is_integrated(name: str, vram_bytes: int | None) -> bool:
    n = name.lower()
    if re.search(r"\barc\b.*\b(a\d{3}|b\d{3})", n) or "radeon rx" in n or "radeon pro" in n:
        return False
    if "uhd" in n or "iris" in n or re.search(r"radeon\(tm\) graphics|radeon graphics|vega \d+ graphics", n):
        return True
    return bool(vram_bytes and vram_bytes < 2 * 1024**3)


def _linux_adapters() -> list[dict[str, Any]]:
    out = _run(["lspci"]) or ""
    res = []
    for line in out.splitlines():
        if re.search(r"VGA compatible|3D controller|Display controller", line):
            name = line.split(":", 2)[-1].strip()
            v = vendor_of(name)
            if v == "nvidia":
                continue
            res.append({"name": name, "vendor": v, "vram_gb": None, "driver": "", "arch": None, "arch_name": "",
                        "compute_cap": "", "unified": False, "integrated": True})
    return res


def cpu_info() -> dict[str, Any]:
    import platform
    machine = platform.machine().upper()
    return {"name": platform.processor() or machine, "cores": psutil.cpu_count(logical=False) or 0,
            "threads": psutil.cpu_count() or 0, "machine": machine,
            "arm64": machine in ("ARM64", "AARCH64"), "os": platform.system()}


def expected_flavor(gpu: dict | None) -> str:
    """Какая сборка движка подходит этому железу."""
    if not gpu:
        return "cpu"
    v = gpu.get("vendor")
    if v == "nvidia":
        arch = gpu.get("arch") or ""
        num = int(arch[3:]) if arch.startswith("sm_") and arch[3:].isdigit() else 75
        if num < 75 or not driver_ok(gpu.get("driver")):
            return "nvidia_cu126"
        return "nvidia"
    if v == "amd" and not gpu.get("integrated"):
        return "amd"
    if v == "intel" and not gpu.get("integrated"):
        return "intel"
    return "cpu"


FLAVOR_TITLES = {"nvidia": "NVIDIA (CUDA 13)", "nvidia_cu126": "NVIDIA (CUDA 12.6, для старых карт и драйверов)",
                 "amd": "AMD Radeon", "intel": "Intel Arc", "cpu": "Только процессор"}


def installed_flavor() -> str | None:
    from . import paths
    return (str(paths.engine_info().get("flavor") or "")).strip() or None


def machine_id(hw: dict) -> str:
    import platform
    host = platform.node() or "pc"
    g = (hw.get("gpu") or {}).get("name") or "cpu"
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{host}__{g}")[:120]


def capability(hw: dict) -> dict[str, Any]:
    """Может ли эта машина генерировать вообще: {"level": ok|slow|no, "reason": "..."}."""
    cpu = hw.get("cpu_info") or {}
    gpu = hw.get("gpu")
    flavor = hw.get("engine_flavor")
    if cpu.get("arm64") and cpu.get("os") == "Windows":
        return {"level": "no", "reason": "Windows на ARM64: портативный движок (x64) не может использовать видеокарту на этой системе."}
    if gpu and gpu.get("vendor") == "nvidia" and flavor in (None, "nvidia") and not driver_ok(gpu.get("driver")):
        return {"level": "no", "reason": f"Драйвер NVIDIA {gpu.get('driver') or 'не найден'} не поддерживает CUDA 13. "
                f"Обновите драйвер (версия {int(MIN_DRIVER_CU130)}+) или переустановите движок для старых драйверов."}
    if not gpu or flavor == "cpu":
        cores = cpu.get("cores") or 0
        if cores < 4 or (hw.get("ram_gb") or 0) < 12:
            return {"level": "no", "reason": "Нет подходящей видеокарты, а процессор/ОЗУ слишком слабые "
                    f"(ядер: {cores}, ОЗУ: {hw.get('ram_gb')} ГБ) для генерации."}
        return {"level": "slow", "reason": "Генерация на процессоре: будет очень медленно (десятки минут–часы)."}
    return {"level": "ok", "reason": ""}


def _fake_hw() -> dict | None:
    """GENSTUDIO_FAKE_HW=<json-файл> — подмена железа для тестов/CI."""
    p = os.environ.get("GENSTUDIO_FAKE_HW")
    if not p:
        return None
    import json
    try:
        return json.loads(Path(p).read_text("utf-8"))
    except (OSError, ValueError):
        return None


def detect(refresh: bool = False) -> dict[str, Any]:
    """Определение железа. Кэш только в памяти текущего запуска (каждый запуск — заново)."""
    if _cache and not refresh:
        hw = dict(_cache)
        hw["disks"] = disks()
        return hw
    fake = _fake_hw()
    if fake is not None:
        gpus = [g for g in fake.get("gpus", []) if g.get("vendor", "nvidia") == "nvidia"]
        cuda = fake.get("cuda")
        others = [g for g in fake.get("gpus", []) if g.get("vendor", "nvidia") != "nvidia"]
    else:
        gpus, cuda = detect_gpus()
        others = None
    for g in gpus:
        g["vendor"] = "nvidia"
        g.setdefault("integrated", False)
        g.setdefault("unified", False)
        g.setdefault("arch_name", ARCH_NAMES.get(g.get("arch") or "", ""))
    if others is None:
        others = [a for a in other_adapters() if a["vendor"] != "nvidia" or not gpus]
    all_gpus = gpus + others
    gpu = gpus[0] if gpus else None
    if not gpu:
        disc = [a for a in others if not a.get("integrated") and a["vendor"] in ("amd", "intel")]
        disc.sort(key=lambda a: a.get("vram_gb") or 0, reverse=True)
        gpu = disc[0] if disc else None
    cpu = cpu_info()
    if fake is not None and fake.get("cpu_info"):
        cpu.update(fake["cpu_info"])
    flavor = installed_flavor()
    exp = expected_flavor(gpu)
    warnings = []
    if not gpu:
        warnings.append("Подходящая видеокарта не найдена — генерация возможна только на процессоре (очень медленно).")
    elif gpu["vendor"] == "nvidia" and not driver_ok(gpu.get("driver")):
        warnings.append(
            f"Драйвер NVIDIA {gpu.get('driver') or '?'} старый: основной сборке движка нужен драйвер с поддержкой "
            f"CUDA 13 (версия {int(MIN_DRIVER_CU130)} или новее). Обновите драйвер с nvidia.com или через NVIDIA App.")
    elif gpu["vendor"] in ("amd", "intel"):
        warnings.append("Видеокарты AMD/Intel поддерживаются движком, но работают заметно медленнее NVIDIA, "
                        "часть форматов весов (fp8/nvfp4) может не ускоряться.")
    hw = {
        "gpu": gpu, "gpus": all_gpus, "cuda": cuda,
        "ram_gb": (fake or {}).get("ram_gb") or ram_gb(), "cpu_info": cpu,
        "cpu": f"ядер: {cpu['cores'] or '?'}, потоков: {cpu['threads'] or '?'}",
        "driver_ok": bool(gpu and gpu.get("vendor") == "nvidia" and driver_ok(gpu.get("driver"))),
        "warnings": warnings, "min_driver": MIN_DRIVER_CU130,
        "engine_flavor": flavor, "expected_flavor": exp,
        "flavor_mismatch": bool(flavor and flavor != exp),
        "flavor_titles": FLAVOR_TITLES,
    }
    hw["capability"] = capability(hw)
    hw["machine_id"] = machine_id(hw)
    _cache.clear()
    _cache.update(hw)
    hw["disks"] = disks()
    return hw
