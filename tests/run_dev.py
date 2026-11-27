"""Ручной запуск для разработки UI: фейковый ComfyUI + API GenStudio без окна.
python tests/run_dev.py [--fresh] [--port 8199]"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--fresh", action="store_true")
ap.add_argument("--port", type=int, default=8199)
ap.add_argument("--comfy-port", type=int, default=8288)
ap.add_argument("--data", default=str(Path(tempfile.gettempdir()) / "gs_dev"))
ap.add_argument("--stub", action="store_true")
a = ap.parse_args()
data = Path(a.data)
if a.fresh and data.exists():
    shutil.rmtree(data)
(data / "appdata").mkdir(parents=True, exist_ok=True)
os.environ["GENSTUDIO_APPDATA"] = str(data / "appdata")
os.environ["GENSTUDIO_INSTALL_DIR"] = str(data / "install")
if a.stub:
    os.environ["GENSTUDIO_TEST_STUB"] = "1"
sys.path.insert(0, str(HERE))
import helpers  # noqa: E402
print("workflows:", helpers.install_wf())
out = data / "output"
fake = subprocess.Popen([sys.executable, str(HERE / "fake_comfy.py"), "--port", str(a.comfy_port), "--output-directory", str(out),
                         "--extra-model-paths-config", str(data / "appdata" / "extra_model_paths.yaml"), "--step-delay", "0.3"])
time.sleep(1)
from genstudio.config import Config  # noqa: E402
from genstudio.server import App, run_forever  # noqa: E402
cfg = Config()
if not cfg.get("output_dir"):
    cfg.set("output_dir", str(out))
try:
    run_forever(App(cfg, external_comfy=f"http://127.0.0.1:{a.comfy_port}"), port=a.port)
finally:
    fake.terminate()
