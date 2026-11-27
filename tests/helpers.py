"""Общие помощники тестов: подмена workflows/estimator заглушками, если файлов агента WF ещё нет."""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "genstudio"
STUBS = Path(__file__).resolve().parent / "stubs"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def install_wf(force_stub: bool | None = None) -> str:
    """Возвращает 'real' или 'stub'. GENSTUDIO_TEST_STUB=1 — всегда заглушка."""
    if force_stub is None:
        force_stub = os.environ.get("GENSTUDIO_TEST_STUB") == "1"
    import genstudio  # noqa: F401
    kinds = []
    wf_real = (PKG / "workflows.py").exists() and (PKG / "catalog.json").exists() and not force_stub
    for n, real in (("workflows", wf_real), ("estimator", (PKG / "estimator.py").exists() and not force_stub and wf_real)):
        if real:
            kinds.append(f"{n}=real")
            continue
        m = _load(f"genstudio.{n}", STUBS / f"{n}.py")
        setattr(sys.modules["genstudio"], n, m)
        kinds.append(f"{n}=stub")
    return ",".join(kinds)
