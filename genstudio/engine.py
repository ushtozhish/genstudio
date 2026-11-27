"""Запуск и остановка скрытого движка ComfyUI (портативная сборка)."""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from . import paths
from .config import Config

log = logging.getLogger("genstudio.engine")
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) != 0


def pick_port(preferred: int) -> int:
    for p in [preferred] + list(range(preferred + 1, preferred + 50)):
        if port_free(p):
            return p
    return preferred


class Engine:
    """status: missing | stopped | starting | ready | error | external"""

    def __init__(self, cfg: Config, external_url: str | None = None):
        self.cfg = cfg
        self.external_url = external_url or os.environ.get("GENSTUDIO_COMFY_URL") or None
        self.proc: subprocess.Popen | None = None
        self.port = int(cfg.get("engine_port") or 8188)
        self.status = "external" if self.external_url else "stopped"
        self.error = ""
        self.tail: deque[str] = deque(maxlen=400)
        self.restart_needed = False
        self._lock = threading.RLock()
        self.started_at = 0.0

    @property
    def url(self) -> str:
        return self.external_url.rstrip("/") if self.external_url else f"http://127.0.0.1:{self.port}"

    def available(self) -> bool:
        return bool(self.external_url) or (paths.engine_python().exists() and (paths.comfy_dir() / "main.py").exists())

    def command(self) -> list[str]:
        out_dir = self.cfg.output_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = [str(paths.engine_python()), "-s", str(paths.comfy_dir() / "main.py"),
               "--listen", "127.0.0.1", "--port", str(self.port), "--disable-auto-launch",
               "--extra-model-paths-config", str(paths.extra_paths_yaml()),
               "--output-directory", str(out_dir)]
        info = paths.engine_info()
        for a in list(info.get("extra_args") or []) + list(self.cfg.get("engine_args") or []):
            if a and str(a) not in cmd:
                cmd.append(str(a))
        if info.get("flavor") == "cpu" and "--cpu" not in cmd:
            cmd.append("--cpu")
        return cmd

    def start(self) -> bool:
        with self._lock:
            if self.external_url:
                self.status = "external"
                return True
            if self.proc and self.proc.poll() is None:
                return True
            if not self.available():
                self.status = "missing"
                self.error = f"Движок не найден в {paths.engine_dir()}"
                return False
            if not paths.extra_paths_yaml().exists():
                paths.extra_paths_yaml().write_text("{}\n", "utf-8")
            self.port = pick_port(int(self.cfg.get("engine_port") or 8188))
            cmd = self.command()
            logf = open(paths.logs_dir() / "engine.log", "ab")
            logf.write(f"\n==== {time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(cmd)}\n".encode())
            env = dict(os.environ)
            env.setdefault("PYTHONIOENCODING", "utf-8")
            extra_env = paths.engine_info().get("env") or {}
            if isinstance(extra_env, dict):
                env.update({str(k): str(v) for k, v in extra_env.items() if v is not None})
            env["PYTHONUNBUFFERED"] = "1"
            kw: dict[str, Any] = {"cwd": str(paths.comfy_dir()), "stdout": subprocess.PIPE,
                                  "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL, "env": env}
            if os.name == "nt":
                kw["creationflags"] = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            try:
                self.proc = subprocess.Popen(cmd, **kw)
            except OSError as e:
                self.status = "error"
                self.error = f"Не удалось запустить движок: {e}"
                logf.close()
                return False
            self.status = "starting"
            self.error = ""
            self.restart_needed = False
            self.started_at = time.time()
            threading.Thread(target=self._pump, args=(self.proc, logf), daemon=True).start()
            return True

    def _pump(self, proc: subprocess.Popen, logf) -> None:
        assert proc.stdout
        for raw in proc.stdout:
            logf.write(raw)
            logf.flush()
            self.tail.append(raw.decode("utf-8", "replace").rstrip())
        rc = proc.wait()
        logf.close()
        with self._lock:
            if self.proc is proc and self.status != "stopped":
                self.status = "error"
                last = [l for l in self.tail if l.strip()][-8:]
                self.error = f"Движок завершился (код {rc}). " + " | ".join(last)

    def mark_ready(self) -> None:
        if self.status == "starting":
            self.status = "ready"

    def stop(self, timeout: float = 10.0) -> None:
        with self._lock:
            p = self.proc
            if self.external_url or not p:
                return
            self.status = "stopped"
            if p.poll() is None:
                try:
                    p.terminate()
                    p.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                                       creationflags=CREATE_NO_WINDOW, capture_output=True)
                    else:
                        p.kill()
                    try:
                        p.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
            self.proc = None

    def restart(self) -> bool:
        self.stop()
        return self.start()

    def info(self) -> dict:
        return {"status": self.status, "error": self.error, "url": self.url, "port": self.port,
                "restart_needed": self.restart_needed, "available": self.available(),
                "engine_dir": str(paths.engine_dir()), "pid": self.proc.pid if self.proc else None}
