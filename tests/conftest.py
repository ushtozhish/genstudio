import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import helpers  # noqa: E402

WF_KIND = helpers.install_wf()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Чистая папка данных и установки для каждого теста."""
    appdata = tmp_path / "appdata"
    appdata.mkdir()
    monkeypatch.setenv("GENSTUDIO_APPDATA", str(appdata))
    monkeypatch.setenv("GENSTUDIO_INSTALL_DIR", str(tmp_path / "install"))
    monkeypatch.setenv("GENSTUDIO_FAKE_HW", str(HERE / "stubs" / "hw_2080s.json"))
    monkeypatch.delenv("GENSTUDIO_COMFY_URL", raising=False)
    monkeypatch.delenv("GENSTUDIO_CI", raising=False)
    from genstudio import hardware
    hardware._cache.clear()
    return tmp_path


def pytest_report_header(config):
    return f"GenStudio workflows/estimator: {WF_KIND}"
