"""Локальный HTTP API GenStudio (aiohttp, 127.0.0.1:8199) + статический UI."""
from __future__ import annotations

import asyncio
import base64
import re
import hashlib
import json
import logging
import mimetypes
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable

import aiohttp
from aiohttp import web

from . import __version__, hardware, paths
from .config import Config
from .downloader import Downloader
from .engine import Engine
from .history import History
from .importer import Importer
from .jobs import Generator
from .modelpaths import TYPE_TITLES
from .models import GB, ModelManager, file_size_bytes
from .updater import Updater

log = logging.getLogger("genstudio.server")
API_PORT = 8199
UPD_TASK = web.AppKey("upd_task", asyncio.Task)
# В реестре Windows .js иногда отдан text/plain — тогда ES-модули (camera3d.js, three.js) не загрузятся
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
ALLOWED_UPLOAD_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".exr",
                      ".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".gif"}


def _wf():
    from . import workflows
    return workflows


def _est():
    from . import estimator
    return estimator


def preset_dims(label: str, aspect_w: int, aspect_h: int, mult: int = 32) -> tuple[int, int]:
    """480p/720p с сохранением ориентации и пропорций текущего кадра."""
    short = {"480p": 480, "720p": 704 if mult >= 32 else 720, "1080p": 1088}[label]
    aw, ah = max(1, aspect_w), max(1, aspect_h)
    ratio = max(aw, ah) / min(aw, ah)
    long_ = int(round(short * ratio / mult) * mult)
    return (long_, short) if aw >= ah else (short, long_)


class App:
    def __init__(self, cfg: Config | None = None, external_comfy: str | None = None):
        self.cfg = cfg or Config()
        self.first_run = not self.cfg.exists or not self.cfg.get("setup_done")
        self.force_setup = False
        self.mm = ModelManager(self.cfg)
        self.history = History()
        self.engine = Engine(self.cfg, external_comfy)
        self._hw: dict | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self._changed = asyncio.Event() if False else None
        self.version_counter = 0
        self.dl = Downloader(self.cfg, self.mm, self.notify)
        self.dl.on_installed = lambda fid: self.notify()
        from .civitai import Civitai, write_sidecar
        self.civitai = Civitai(self.cfg)

        def _lora_done(it):
            write_sidecar(it.dest, dict(it.info, file=it.dest.name))
            self.notify()
        self.dl.on_custom_done = _lora_done
        self.imp = Importer(self.cfg, self.mm, self.notify, self.paths_changed)
        self.upd = Updater(self.cfg, self.mm, self.notify)
        self.gen = Generator(self.cfg, self.mm, self.engine, self.history, self.hw, self.notify)
        from .bake import Baker
        self.baker = Baker(self.cfg, self.mm, self.hw)
        self.gen.baker = self.baker
        from .describe import Describer
        self.describer = Describer(self.cfg, self.mm, self.hw)
        self.gen.describer = self.describer
        from .enhance import Enhancer
        self.enhancer = Enhancer(self.cfg, self.mm, self.describer, self.hw)
        self.gen.enhancer = self.enhancer
        from .translator import Translator
        self.translator = Translator(lambda: self.cfg.models_dir, lambda: self.cfg.get("hf_token") or "")
        from .voice import Voice
        self.voice = Voice(lambda: self.cfg.models_dir, self.cfg, self.hw, lambda: self.cfg.get("hf_token") or "")
        from .scenes import Scenes
        self.scenes = Scenes(self.cfg)
        self.focus_cb: Callable[[], None] | None = None
        self.quit_cb: Callable[[], None] | None = None
        self.pick_folder_cb = None
        self.native_drag_cb: Callable[[list[str]], bool] | None = None  # __main__: OLE-перетаскивание в Проводник
        self.http: aiohttp.ClientSession | None = None

    # ---------- общее ----------
    def hw(self, refresh: bool = False) -> dict:
        if self._hw is None or refresh:
            self._hw = hardware.detect(refresh=True)
            self._remember_machine()
        else:
            self._hw["disks"] = hardware.disks()
        return self._hw

    def _remember_machine(self):
        hw = self._hw or {}
        key = hw.get("machine_id", "default")
        snap = {k: hw.get(k) for k in ("gpu", "ram_gb", "cpu", "engine_flavor", "expected_flavor")}
        def fn(d):
            m = d.setdefault("machines", {}).setdefault(key, {})
            m["hardware"] = snap
            m["last_seen"] = time.time()
        if self.cfg.exists:
            self.cfg.mutate(fn)

    def notify(self) -> None:
        loop = self.loop
        if loop is None:
            return
        def bump():
            self.version_counter += 1
            if self._changed is not None:
                self._changed.set()
        try:
            if threading.current_thread() is threading.main_thread() or _in_loop(loop):
                bump()
            else:
                loop.call_soon_threadsafe(bump)
        except RuntimeError:
            pass

    def paths_changed(self) -> None:
        self.engine.restart_needed = True
        if self.loop:
            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._restart_if_idle()))

    async def _restart_if_idle(self):
        await asyncio.sleep(0.5)
        if self.gen.busy() or not self.engine.restart_needed or self.engine.external_url:
            return
        if self.engine.status in ("ready", "starting", "error"):
            self.gen.engine_ready = False
            await asyncio.get_running_loop().run_in_executor(None, self.engine.restart)
            asyncio.ensure_future(self.gen.watch_engine())
        if self.gen.queue:
            # очередь с прошлого запуска — продолжаем, когда движок поднимется
            async def _resume_queue():
                await asyncio.sleep(3)
                self.gen.kick()
            asyncio.ensure_future(_resume_queue())
        self.notify()

    def setup_needed(self) -> bool:
        return self.force_setup or not self.cfg.get("setup_done")

    # ---------- жизненный цикл ----------
    async def on_startup(self, app: web.Application) -> None:
        self.loop = asyncio.get_running_loop()
        self._changed = asyncio.Event()
        self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60), trust_env=True)
        await asyncio.get_running_loop().run_in_executor(None, self.hw)
        if self.cfg.get("models_dir"):
            self.mm.ensure_dirs()
            self.mm.reconcile()
            self.mm.write_library()
        self.mm.write_extra_paths()
        # движок запускаем сразу (в фоне), даже во время мастера — к концу настройки он уже готов
        if not self.engine.external_url:
            await asyncio.get_running_loop().run_in_executor(None, self.engine.start)
        asyncio.ensure_future(self.gen.watch_engine())
        await self.dl.start()
        app[UPD_TASK] = asyncio.ensure_future(self.upd.loop(lambda: self.http))

    async def on_cleanup(self, app: web.Application) -> None:
        t = app.get(UPD_TASK)
        if t:
            t.cancel()
        await self.dl.stop()
        if self.gen.client:
            await self.gen.client.close()
        if self.http:
            await self.http.close()

    def quit(self) -> None:
        """Выход из приложения (окно или headless)."""
        if self.quit_cb:
            try:
                self.quit_cb()
                return
            except Exception:  # noqa: BLE001
                pass
        self.engine.stop()
        os._exit(0)

    def shutdown_engine(self) -> None:
        try:
            self.translator.unload()
        except Exception:  # noqa: BLE001
            pass
        self.engine.stop()

    # ---------- снимок состояния ----------
    def engine_info(self) -> dict:
        e = self.engine.info()
        e["ready"] = self.gen.engine_ready
        return e

    def state(self) -> dict:
        return {"v": self.version_counter, "downloads": self.dl.status(), "job": self.gen.job.as_dict() if self.gen.job else None,
                "queue": self.gen.queue_view(),
                "engine": self.engine_info(), "imports": self.imp.status(), "updates": self.upd.state(),
                "engine_task": {"running": self.upd.engine_update.get("running"), "rc": self.upd.engine_update.get("rc"),
                                "kind": self.upd.engine_update.get("kind")}}

    # ---------- каталог ----------
    def forecast(self, model: dict, hw: dict, variant_id: str | None = None) -> dict:
        res = {}
        try:
            modes = _wf().list_modes(model["id"])
        except Exception:  # noqa: BLE001
            return res
        if not modes:
            return res
        vmode = next((m for m in modes if m.get("is_video")), None)
        imode = next((m for m in modes if not m.get("is_video")), None)
        hws = hardware.summary_for_estimator(hw)
        calib = self.gen.calibration()
        est = _est()
        try:
            if vmode:
                d = vmode.get("defaults") or {}
                w, h = preset_dims("480p", d.get("width", 16), d.get("height", 9))
                steps = int(d.get("steps", 20))
                p480 = (vmode.get("presets") or {}).get("480p")
                if p480:
                    w, h = int(p480[0]), int(p480[1])
                for sec in (1, 5):
                    r = est.estimate(model["id"], vmode["id"], w, h, _wf().frames_for(model["id"], sec), steps, hws, calib,
                                     variant_id=variant_id)
                    res[f"480p_{sec}s"] = r
            if imode:
                d = imode.get("defaults") or {}
                r = est.estimate(model["id"], imode["id"], int(d.get("width", 1024)), int(d.get("height", 1024)), 1,
                                 int(d.get("steps", 20)), hws, calib, variant_id=variant_id)
                res["photo"] = r
        except Exception as e:  # noqa: BLE001
            res["error"] = str(e)
        return res

    def catalog_view(self) -> dict:
        hw = self.hw()
        cat = self.mm.catalog()
        files = self.mm.files()
        dls = {i["file_id"]: i for i in self.dl.status()["items"]}
        upd = (self.cfg.get("updates") or {}).get("files") or {}
        sel = self.cfg.get("selected_variants") or {}
        installed = self.cfg.get("installed") or {}
        out = []
        for m in cat.get("models", []):
            variants = []
            for v in m.get("variants") or []:
                shared = self.mm.files_used_elsewhere(m["id"], v.get("id"))
                fl = []
                for fid in v.get("files") or []:
                    f = files.get(fid, {})
                    inst = self.mm.is_installed(fid)
                    fl.append({"id": fid, "filename": Path(f.get("filename", fid)).name, "dir": f.get("dir"),
                               "size_gb": round((file_size_bytes(f) or 0) / GB, 2), "installed": inst,
                               "source": (installed.get(fid) or {}).get("source"),
                               "path": (installed.get(fid) or {}).get("path"),
                               "download": dls.get(fid), "update": upd.get(fid),
                               "manual": not f.get("url"), "repo_url": f.get("repo_url") or v.get("repo_url") or m.get("repo_url"),
                               "url": f.get("url")})
                total = sum(x["size_gb"] for x in fl)
                need = sum(x["size_gb"] for x in fl if not x["installed"])
                variants.append({"id": v.get("id"), "title": v.get("title", v.get("id")), "files": fl,
                                 "size_gb": round(total, 2), "need_gb": round(need, 2),
                                 "installed": bool(fl) and all(x["installed"] for x in fl),
                                 "partial": any(x["installed"] and x["id"] not in shared for x in fl) and not all(x["installed"] for x in fl),
                                 "downloading": any(x["download"] and x["download"]["status"] in ("queued", "downloading") for x in fl),
                                 "paused": any(x["download"] and x["download"]["status"] == "paused" for x in fl),
                                 "error": next((x["download"]["error"] for x in fl if x["download"] and x["download"]["status"] == "error"), ""),
                                 "update": any(x["update"] for x in fl),
                                 "manual": any(x["manual"] and not x["installed"] for x in fl),
                                 "verdict": self.mm.verdict(m, v, hw),
                                 "min_vram_gb": v.get("min_vram_gb"), "rec_vram_gb": v.get("rec_vram_gb"),
                                 "note": v.get("note") or v.get("description") or ""})
            extras = []
            for ex in m.get("extras") or []:
                fl = []
                for fid in ex.get("files") or []:
                    f = files.get(fid, {})
                    fl.append({"id": fid, "filename": Path(f.get("filename", fid)).name, "size_gb": round((file_size_bytes(f) or 0) / GB, 2),
                               "installed": self.mm.is_installed(fid), "download": dls.get(fid), "update": upd.get(fid),
                               "manual": not f.get("url"), "repo_url": f.get("repo_url")})
                extras.append({"id": ex.get("id"), "title": ex.get("title", ex.get("id")), "files": fl,
                               "enables_modes": ex.get("enables_modes") or [], "default_selected": bool(ex.get("default_selected")),
                               "size_gb": round(sum(x["size_gb"] for x in fl), 2),
                               "need_gb": round(sum(x["size_gb"] for x in fl if not x["installed"]), 2),
                               "installed": bool(fl) and all(x["installed"] for x in fl),
                               "downloading": any(x["download"] and x["download"]["status"] in ("queued", "downloading") for x in fl),
                               "paused": any(x["download"] and x["download"]["status"] == "paused" for x in fl)})
            best = self.mm.best_variant(m, hw)
            out.append({"id": m["id"], "name": m.get("name", m["id"]), "kind": m.get("kind"),
                        "params_b": m.get("params_b"), "pros": m.get("pros") or [], "cons": m.get("cons") or [],
                        "license": m.get("license", ""), "modes": m.get("modes") or [],
                        "default_selected": bool(m.get("default_selected")), "censorship": m.get("censorship") or {},
                        "description": m.get("description", ""), "repo_url": m.get("repo_url"),
                        "variants": variants, "best_variant": best, "selected_variant": sel.get(m["id"]) or best,
                        "installed_variant": self.mm.installed_variant(m["id"]),
                        "forecast": self.forecast(m, hw, sel.get(m["id"]) or best) if variants else {}, "requires": m.get("requires") or [],
                        "extras": extras, "supported": bool(variants) and m.get("supported", True) is not False,
                        "unsupported_reason": m.get("unsupported_reason") or "", "links": m.get("links") or []})
        return {"models": out, "updated": cat.get("updated"), "version": cat.get("version")}

    def base_download_info(self, model_id: str) -> dict | None:
        """Какой вариант модели скачать «для этой LoRA»: выбранный ранее, иначе лучший под железо (как мастер)."""
        m = self.mm.model(model_id)
        if not m or not m.get("variants") or m.get("supported") is False:
            return None
        hw = self.hw()
        sel = (self.cfg.get("selected_variants") or {}).get(model_id)
        vid = sel if any(v.get("id") == sel for v in m["variants"]) else None
        if vid and self.mm.verdict(m, self.mm.variant(model_id, vid), hw)["level"] == "no":
            vid = None
        vid = vid or self.mm.best_variant(m, hw)
        v = self.mm.variant(model_id, vid) or {}
        fids = list(v.get("files") or [])
        manual = [f for f in fids if not self.mm.is_installed(f) and not self.mm.file_url(f)]
        need = sum(self.mm.remaining_bytes(f) for f in fids)
        items = {i["file_id"]: i for i in self.dl.status()["items"]}
        downloading = any(f in items and items[f]["status"] in ("queued", "downloading", "paused") for f in fids)
        return {"model_id": model_id, "name": m.get("name", model_id), "variant_id": v.get("id"),
                "variant_title": v.get("title", v.get("id")), "need_gb": round(need / GB, 1),
                "files": fids, "manual": bool(manual), "downloading": downloading,
                "verdict": self.mm.verdict(m, v, hw) if v else None}

    def lora_view(self) -> list[dict]:
        """Список LoRA + для какой модели каталога и установлена ли она (для «Докачать нужную модель»)."""
        res = self.mm.list_loras()
        names = {m["id"]: m.get("name", m["id"]) for m in self.mm.catalog().get("models", [])}
        cache: dict[str, dict | None] = {}
        for lo in res:
            fm = lo.get("for_model") or ""
            if not fm:
                continue
            lo["for_model_name"] = names.get(fm, fm)
            lo["for_model_known"] = fm in names
            inst = bool(self.mm.installed_variant(fm)) if fm in names else False
            lo["for_model_installed"] = inst
            if fm in names and not inst:
                if fm not in cache:
                    cache[fm] = self.base_download_info(fm)
                lo["for_model_download"] = cache[fm]
        return res

    def installed_view(self) -> list[dict]:
        hw = self.hw()
        res = self.mm.installed_models()
        for m in res:
            model = self.mm.model(m["id"]) or {}
            v = self.mm.variant(m["id"], m["variant"]) or {}
            m["verdict"] = self.mm.verdict(model, v, hw)
            inst_map = self.mm.installed_files_map()
            extras = {e.get("id"): e for e in model.get("extras") or []}
            for mode in m["modes"]:
                req = list(mode.get("requires_files") or [])
                try:
                    opt_defaults = {o["id"]: o.get("default") for o in mode.get("options") or []}
                    req += _wf().required_files(m["id"], mode["id"], {"variant": m["variant"], **opt_defaults}, inst_map)
                except Exception:  # noqa: BLE001
                    pass
                if mode.get("needs_extra") in extras:
                    req += extras[mode["needs_extra"]].get("files") or []
                missing = sorted({f for f in req if not self.mm.is_installed(f)})
                mode["missing_titles"] = [Path((self.mm.files().get(f) or {}).get("filename", f)).name for f in missing]
                if mode.get("needs_extra") in extras:
                    mode["extra_title"] = extras[mode["needs_extra"]].get("title")
                for o in mode.get("options") or []:
                    cf = o.get("choice_files")
                    if cf:   # инструменты для отдельных вариантов (поза → SDPose, глубина → Depth Anything 3)
                        cm = {}
                        for ch, fids in cf.items():
                            need = [f for f in fids if not self.mm.is_installed(f)]
                            if need:
                                cm[ch] = {"files": need, "mb": round(sum(self.mm.file_bytes(f) for f in need) / 1e6),
                                          "titles": [Path((self.mm.files().get(f) or {}).get("filename", f)).name
                                                     for f in need]}
                        o["choice_missing"] = cm
                    ne = o.get("needs_extra")
                    if ne in extras:
                        o["extra_installed"] = all(self.mm.is_installed(f) for f in extras[ne].get("files") or [])
                        o["extra_files"] = extras[ne].get("files") or []
                req_models = mode.get("requires_models") or []
                missing_models = [x for x in req_models if not self.mm.installed_variant(x)]
                mode["missing_files"] = missing
                mode["missing_mb"] = round(sum(self.mm.file_bytes(f) for f in missing) / 1e6)
                mode["missing_models"] = [{"id": x, "name": (self.mm.model(x) or {}).get("name", x)} for x in missing_models]
                mode["recommended"] = self.recommend(m["id"], mode, hw)
        return res

    def missing_for(self, model_id: str, mode_id: str, params: dict) -> list[str]:
        """Имена файлов, которых не хватает для режима с такими параметрами."""
        try:
            p = dict(params)
            if p.get("model_file"):
                p.setdefault("model_file", p["model_file"])
            p.setdefault("variant", self.mm.installed_variant(model_id))
            inst = self.mm.installed_files_map()
            rf = getattr(_wf(), "required_files", None)
            req = rf(model_id, mode_id, p, inst) if rf else []
        except Exception:  # noqa: BLE001
            req = []
        try:
            mode = next((m for m in _wf().list_modes(model_id) if m.get("id") == mode_id), {}) or {}
        except Exception:  # noqa: BLE001
            mode = {}
        req = list(req) + list(mode.get("requires_files") or [])
        extras = {e.get("id"): e for e in (self.mm.model(model_id) or {}).get("extras") or []}
        if mode.get("needs_extra") in extras:
            req += extras[mode["needs_extra"]].get("files") or []
        files = self.mm.files()
        return sorted({Path((files.get(f) or {}).get("filename", f)).name for f in req if not self.mm.is_installed(f)})

    def recommend(self, model_id: str, mode: dict, hw: dict) -> dict:
        d = mode.get("defaults") or {}
        w0, h0 = int(d.get("width") or 832), int(d.get("height") or 480)
        steps = int(d.get("steps") or 20)
        presets = mode.get("presets") or {}
        hws = hardware.summary_for_estimator(hw)
        calib = self.gen.calibration()
        frames = _wf().frames_for(model_id, 2) if mode.get("is_video") else 1
        choice = "480p"
        try:
            w, h = presets.get("720p") or preset_dims("720p", w0, h0)
            r = _est().estimate(model_id, mode["id"], int(w), int(h), frames, steps, hws, calib,
                                variant_id=self.mm.installed_variant(model_id))
            if r.get("fits") == "ok" and (r.get("seconds") or 1e9) < 15 * 60:
                choice = "720p"
        except Exception:  # noqa: BLE001
            pass
        if not mode.get("is_video"):
            return {"preset": "custom", "width": w0, "height": h0, "steps": steps}
        w, h = presets.get(choice) or preset_dims(choice, w0, h0)
        return {"preset": choice, "width": int(w), "height": int(h), "steps": steps}

    # ---------- прогноз ----------
    def estimate_view(self, b: dict) -> dict:
        hw = self.hw()
        hws = hardware.summary_for_estimator(hw)
        calib = self.gen.calibration()
        mid, mode_id = b["model_id"], b["mode_id"]
        vid_ = self.mm.installed_variant(mid)
        cfg_ = b.get("cfg")
        w, h = int(b.get("width") or 832), int(b.get("height") or 480)
        steps = int(b.get("steps") or 20)
        photo = bool(b.get("photo"))
        est = _est()
        wf = _wf()
        frames = 1 if photo else wf.frames_for(mid, float(b.get("seconds") or 1))
        ref_opts = {"n_refs": int(b.get("n_refs") or 0), "preprocess": b.get("preprocess") or "none",
                    "control_is_image": bool(b.get("control_is_image"))}
        def one(ww, hh, fr):
            try:
                r = est.estimate(mid, mode_id, ww, hh, fr, steps, hws, calib, variant_id=vid_, cfg=cfg_, **ref_opts)
                return {"seconds": r.get("seconds"), "source": r.get("source"), "fits": r.get("fits"),
                        "reason": r.get("reason") or ""}
            except Exception as e:  # noqa: BLE001
                return {"seconds": None, "source": "estimate", "fits": None, "error": str(e)}
        cur = one(w, h, frames)
        cur["frames"] = frames
        tw, th = preset_dims("480p", w, h)
        try:
            md = next((m for m in wf.list_modes(mid) if m.get("id") == mode_id), {})
            p480 = (md.get("presets") or {}).get("480p")
            if p480:
                lo, sh = max(p480), min(p480)
                tw, th = (lo, sh) if w > h else (sh, lo) if h > w else (sh, sh)
        except Exception:  # noqa: BLE001
            pass
        table = [{"label": "Фото", **one(tw, th, 1)}]
        if not b.get("image_only"):
            for s in (1, 2, 3, 5):
                table.append({"label": f"{s} с", **one(tw, th, wf.frames_for(mid, s))})
        blocked, warn = None, None
        cap = hw.get("capability") or {}
        model = self.mm.model(mid) or {}
        vid = self.mm.installed_variant(mid)
        verdict = self.mm.verdict(model, self.mm.variant(mid, vid) or {}, hw) if model else None
        if cap.get("level") == "no":
            blocked = cap.get("reason")
        elif verdict and verdict["level"] == "no":
            blocked = "Эта модель не запустится на этом компьютере: " + verdict["reason"]
        elif cur.get("fits") == "no":
            blocked = ("Так не получится: " + cur["reason"] + ". " if cur.get("reason") else
                       "Не хватит видеопамяти и ОЗУ для таких параметров. ") + \
                      "Уменьшите разрешение или длительность, либо выберите облегчённый вариант модели."
        elif cap.get("level") == "slow" or (verdict and verdict["level"] == "slow"):
            warn = "Генерация на процессоре: очень медленно. " + _fmt_eta(cur.get("seconds"))
        elif cur.get("fits") == "offload" or (verdict and verdict["level"] == "offload"):
            warn = "Не помещается в видеопамять целиком — будет выгрузка в ОЗУ, заметно медленнее." + \
                   (" " + cur["reason"][:1].upper() + cur["reason"][1:] + "." if cur.get("reason") else "")
        if hw.get("flavor_mismatch") and not blocked:
            warn = (warn + " " if warn else "") + "Движок установлен для другой видеокарты — переустановите его в «Настройках»."
        return {"current": cur, "table": table, "table_dims": [tw, th], "blocked": blocked, "warn": warn}


def _fmt_eta(s):
    if not s:
        return ""
    m = s / 60
    return f"Прогноз ≈ {m:.0f} мин." if m >= 1 else f"Прогноз ≈ {s:.0f} с."


def _in_loop(loop) -> bool:
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


# =====================================================================
def build_app(state: App) -> web.Application:
    app = web.Application(client_max_size=4 * 1024 ** 3)
    r = web.RouteTableDef()
    S = state

    def ok(data: Any = None, **kw):
        payload = {"ok": True}
        if data is not None:
            payload["data"] = data
        payload.update(kw)
        return web.json_response(payload, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))

    def err(msg: str, status: int = 400):
        return web.json_response({"ok": False, "error": msg}, status=status,
                                 dumps=lambda o: json.dumps(o, ensure_ascii=False))

    @web.middleware
    async def errors_mw(request, handler):
        try:
            return await handler(request)
        except web.HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("API %s", request.path)
            return err(str(e) or e.__class__.__name__, 500)

    @web.middleware
    async def nocache_mw(request, handler):
        resp = await handler(request)
        if request.path.startswith("/api/") or request.path.endswith((".html", ".js", ".css")) or request.path == "/":
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    app.middlewares.extend([errors_mw, nocache_mw])

    async def body(request) -> dict:
        try:
            return await request.json()
        except Exception:  # noqa: BLE001
            return {}

    # ---------- статика ----------
    @r.get("/")
    async def index(request):
        return web.FileResponse(paths.UI_DIR / "index.html")

    # ---------- базовые ----------
    @r.get("/api/ping")
    async def ping(request):
        return ok({"app": "GenStudio", "version": __version__, "pid": os.getpid()})

    @r.post("/api/focus")
    async def focus(request):
        if S.focus_cb:
            S.focus_cb()
        return ok()

    @r.get("/api/boot")
    async def boot(request):
        hw = await asyncio.get_running_loop().run_in_executor(None, S.hw)
        return ok({"setup_needed": S.setup_needed(), "version": __version__, "hardware": hw,
                   "config": settings_view(), "ui": S.cfg.get("ui") or {}, "native": S.pick_folder_cb is not None,
                   "state": S.state(), "type_titles": TYPE_TITLES})

    @r.get("/api/state")
    async def get_state(request):
        return ok(S.state())

    @r.get("/api/events")
    async def events(request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store",
                                           "X-Accel-Buffering": "no"})
        await resp.prepare(request)
        last = -1
        try:
            while True:
                if S.version_counter != last or True:
                    last = S.version_counter
                    data = json.dumps(S.state(), ensure_ascii=False, default=str)
                    await resp.write(f"data: {data}\n\n".encode("utf-8"))
                S._changed.clear()
                try:
                    await asyncio.wait_for(S._changed.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    pass
                await asyncio.sleep(0.25)  # не чаще 4 раз в секунду
        except (ConnectionResetError, asyncio.CancelledError, RuntimeError):
            pass
        return resp

    # ---------- железо, диски, папки ----------
    @r.get("/api/hardware")
    async def get_hw(request):
        refresh = request.query.get("refresh") == "1"
        return ok(await asyncio.get_running_loop().run_in_executor(None, lambda: S.hw(refresh)))

    @r.get("/api/disks")
    async def get_disks(request):
        return ok(hardware.disks())

    @r.get("/api/fs/free")
    async def fs_free(request):
        return ok({"free_gb": hardware.free_space_gb(request.query.get("path", ""))})

    @r.get("/api/fs/dirs")
    async def fs_dirs(request):
        p = request.query.get("path") or ""
        if not p:
            return ok({"path": "", "parent": None, "dirs": [{"name": d["mount"], "path": d["mount"],
                                                              "free_gb": d["free_gb"], "label": d["label"]}
                                                             for d in hardware.disks()]})
        pp = Path(p)
        if not pp.is_dir():
            return err("Папка не найдена")
        dirs, files = [], []
        want_files = request.query.get("files") == "1"
        from .modelpaths import MODEL_EXTS
        try:
            for e in sorted(pp.iterdir(), key=lambda x: x.name.lower()):
                try:
                    if e.is_dir() and not e.name.startswith(("$", ".")):
                        dirs.append({"name": e.name, "path": str(e)})
                    elif want_files and e.is_file() and e.name.lower().endswith(MODEL_EXTS):
                        files.append({"name": e.name, "path": str(e), "size_gb": round(e.stat().st_size / GB, 2)})
                except OSError:
                    pass
        except OSError as e:
            return err(f"Нет доступа: {e}")
        parent = str(pp.parent) if pp.parent != pp else ""
        return ok({"path": str(pp), "parent": parent, "dirs": dirs[:2000], "files": files[:2000],
                   "free_gb": hardware.free_space_gb(pp)})

    @r.post("/api/fs/mkdir")
    async def fs_mkdir(request):
        b = await body(request)
        p = Path(b["path"])
        p.mkdir(parents=True, exist_ok=True)
        return ok({"path": str(p)})

    @r.post("/api/pick_folder")
    async def pick_folder(request):
        b = await body(request)
        if not S.pick_folder_cb:
            return ok({"native": False, "path": None})
        res = await asyncio.get_running_loop().run_in_executor(None, S.pick_folder_cb, b.get("start") or "")
        return ok({"native": True, "path": res})

    @r.post("/api/open")
    async def open_path(request):
        b = await body(request)
        p = Path(b.get("path") or "")
        if not p.exists():
            return err("Путь не найден")
        open_in_explorer(p, select=bool(b.get("select")))
        return ok()

    @r.post("/api/open_url")
    async def open_url(request):
        b = await body(request)
        url = str(b.get("url") or "")
        if not url.startswith(("https://", "http://")):
            return err("Неверная ссылка")
        webbrowser.open(url)
        return ok()

    # ---------- настройки ----------
    def settings_view() -> dict:
        c = S.cfg.snapshot()
        md = c.get("models_dir") or ""
        return {"models_dir": md, "output_dir": str(S.cfg.output_dir), "catalog_url": c.get("catalog_url", ""),
                "hf_token_set": bool(c.get("hf_token")),
                "civitai_token_set": bool(c.get("civitai_token")),
                "civitai_nsfw": c.get("civitai_nsfw", True), "civitai_blur": c.get("civitai_blur", True), "extra_model_dirs": c.get("extra_model_dirs", []),
                "attached_dirs": c.get("attached_dirs", {}), "engine_args": c.get("engine_args", []),
                "models_free_gb": hardware.free_space_gb(md) if md else None,
                "output_free_gb": hardware.free_space_gb(S.cfg.output_dir),
                "setup_done": c.get("setup_done"), "custom_models": c.get("custom_models", []),
                "manual_files": c.get("manual_files", []), "appdata": str(paths.appdata_dir()),
                "calibrated": bool(S.gen.calibration())}

    @r.get("/api/settings")
    async def get_settings(request):
        return ok(settings_view())

    @r.post("/api/settings")
    async def set_settings(request):
        b = await body(request)
        restart = False
        upd: dict[str, Any] = {}
        if "models_dir" in b and b["models_dir"] and b["models_dir"] != S.cfg.get("models_dir"):
            p = Path(b["models_dir"])
            p.mkdir(parents=True, exist_ok=True)
            upd["models_dir"] = str(p.resolve())
            restart = True
        if "output_dir" in b and b["output_dir"]:
            p = Path(b["output_dir"])
            p.mkdir(parents=True, exist_ok=True)
            if str(p.resolve()) != str(S.cfg.output_dir):
                upd["output_dir"] = str(p.resolve())
                restart = True
        if "catalog_url" in b:
            upd["catalog_url"] = str(b["catalog_url"] or "").strip()
        if "hf_token" in b:
            upd["hf_token"] = str(b["hf_token"] or "").strip()
        if "civitai_token" in b:
            upd["civitai_token"] = str(b["civitai_token"] or "").strip()
        if "civitai_nsfw" in b:
            upd["civitai_nsfw"] = bool(b["civitai_nsfw"])
        if "civitai_blur" in b:
            upd["civitai_blur"] = bool(b["civitai_blur"])
        if "engine_args" in b and isinstance(b["engine_args"], list):
            upd["engine_args"] = [str(x) for x in b["engine_args"] if str(x).strip()]
            restart = True
        if upd:
            S.cfg.update(upd)
        if restart:
            S.mm.ensure_dirs()
            S.mm.reconcile()
            S.mm.write_extra_paths()
            S.mm.write_library()
            S.paths_changed()
        S.notify()
        return ok(settings_view())

    @r.post("/api/ui_state")
    async def ui_state(request):
        b = await body(request)
        S.cfg.set("ui", b)
        return ok()

    # ---------- мастер ----------
    @r.get("/api/setup/info")
    async def setup_info(request):
        loop = asyncio.get_running_loop()
        hw = await loop.run_in_executor(None, lambda: S.hw(True))
        disks = hw.get("disks") or []
        best = max(disks, key=lambda d: d["free_gb"], default=None)
        suggested = S.cfg.get("models_dir") or (str(Path(best["mount"]) / "GenStudio_Models") if best else "")
        libs = await loop.run_in_executor(None, ModelManager.find_existing_libraries, disks)
        cat = await loop.run_in_executor(None, S.catalog_view)
        return ok({"hardware": hw, "suggested_models_dir": suggested, "existing": libs,
                   "output_dir": str(S.cfg.output_dir), "catalog": cat})

    @r.post("/api/setup/adopt")
    async def setup_adopt(request):
        b = await body(request)
        p = Path(b.get("path") or "")
        if not p.is_dir():
            return err("Папка не найдена")
        res = S.mm.adopt_library(p)
        S.paths_changed()
        S.notify()
        return ok(res)

    @r.post("/api/setup/finish")
    async def setup_finish(request):
        b = await body(request)
        md = b.get("models_dir") or S.cfg.get("models_dir")
        if not md:
            return err("Не выбрана папка моделей")
        Path(md).mkdir(parents=True, exist_ok=True)
        out = b.get("output_dir") or str(S.cfg.output_dir)
        Path(out).mkdir(parents=True, exist_ok=True)
        sel = dict(S.cfg.get("selected_variants") or {})
        # Порядок загрузки: сначала модели, которым осталось докачать меньше всего, — первая
        # становится доступной как можно раньше; у каждой модели основные файлы раньше дополнений.
        groups: list[tuple[float, list[str]]] = []
        for d in b.get("downloads") or []:
            base: list[str] = []
            if d.get("variant_id"):
                sel[d["model_id"]] = d["variant_id"]
                base = S.mm.variant_files(d["model_id"], d["variant_id"])
            model = S.mm.model(d["model_id"]) or {}
            extra: list[str] = []
            for ex in model.get("extras") or []:
                if ex.get("id") in (d.get("extras") or []):
                    extra += ex.get("files") or []
            need = sum(S.mm.remaining_bytes(f) for f in base)
            groups.append((need, base))
            if extra:
                groups.append((need + sum(S.mm.remaining_bytes(f) for f in extra) + 1, extra))
        groups.sort(key=lambda g: g[0])
        fids: list[str] = [f for _, g in groups for f in g]
        S.cfg.update({"models_dir": str(Path(md).resolve()), "output_dir": str(Path(out).resolve()),
                      "selected_variants": sel, "setup_done": True})
        S.force_setup = False
        S.mm.ensure_dirs()
        S.mm.reconcile()
        S.mm.write_extra_paths()
        S.mm.write_library()
        S._remember_machine()
        res = S.dl.add(list(dict.fromkeys(fids)))
        if S.engine.status in ("stopped", "missing", "error") and not S.engine.external_url:
            await asyncio.get_running_loop().run_in_executor(None, S.engine.start)
            asyncio.ensure_future(S.gen.watch_engine())
        else:
            S.paths_changed()
        S.notify()
        return ok(res)

    # ---------- каталог и модели ----------
    @r.get("/api/catalog")
    async def catalog(request):
        if request.query.get("reload") == "1":
            S.mm.catalog(reload=True)
        return ok(await asyncio.get_running_loop().run_in_executor(None, S.catalog_view))

    @r.post("/api/models/select_variant")
    async def select_variant(request):
        b = await body(request)
        S.cfg.mutate(lambda d: d.setdefault("selected_variants", {}).__setitem__(b["model_id"], b["variant_id"]))
        return ok()

    @r.post("/api/models/download")
    async def model_download(request):
        b = await body(request)
        if not S.cfg.get("models_dir"):
            return err("Сначала выберите папку моделей")
        fids = []
        if b.get("variant_id"):
            S.cfg.mutate(lambda d: d.setdefault("selected_variants", {}).__setitem__(b["model_id"], b["variant_id"]))
            fids += S.mm.variant_files(b["model_id"], b["variant_id"])
        model = S.mm.model(b["model_id"]) or {}
        for ex in model.get("extras") or []:
            if ex.get("id") in (b.get("extras") or []):
                fids += ex.get("files") or []
        res = S.dl.add(list(dict.fromkeys(fids)))
        return ok(res)

    @r.post("/api/models/delete")
    async def model_delete(request):
        b = await body(request)
        mid, vid = b["model_id"], b.get("variant_id")
        md = S.cfg.models_dir
        removed, detached, kept = [], [], []
        if b.get("extra_id"):
            ex = next((e for e in (S.mm.model(mid) or {}).get("extras") or [] if e.get("id") == b["extra_id"]), {})
            targets = list(ex.get("files") or [])
            keep = set()
        else:
            targets = S.mm.variant_files(mid, vid)
            keep = S.mm.files_used_elsewhere(mid, vid)
        for fid in targets:
            if fid in S.dl.items:
                S.dl.cancel(fid)
            if fid in keep:
                kept.append(fid)
                continue
            rec = (S.cfg.get("installed") or {}).get(fid)
            if not rec:
                continue
            p = Path(rec["path"])
            inside = md and os.path.normcase(str(p.resolve())).startswith(os.path.normcase(str(md.resolve())) + os.sep)
            if inside and rec.get("source") in ("download", "found", "import", "library"):
                try:
                    p.unlink()
                except OSError as e:
                    return err(f"Не удалось удалить {p.name}: {e}")
                removed.append(fid)
            else:
                detached.append(fid)  # чужую папку не трогаем — только отключаем
            S.cfg.mutate(lambda d, fid=fid: d.get("installed", {}).pop(fid, None))
        S.mm.write_library()
        S.notify()
        return ok({"removed": removed, "detached": detached, "kept_shared": kept})

    @r.post("/api/models/attach_file")
    async def attach_file(request):
        """Подключить вручную скачанный файл к позиции каталога (для моделей без прямой ссылки)."""
        b = await body(request)
        res = S.imp.apply([{"path": b["path"], "kind": "catalog", "file_id": b["file_id"],
                            "action": b.get("action", "attach")}])
        return ok(res)

    # ---------- загрузки ----------
    @r.get("/api/downloads")
    async def downloads(request):
        return ok(S.dl.status())

    @r.post("/api/downloads/{op}")
    async def downloads_op(request):
        op = request.match_info["op"]
        b = await body(request)
        fid = b.get("file_id")
        if op == "pause":
            S.dl.pause(fid)
        elif op == "resume":
            S.dl.resume(fid)
        elif op == "cancel":
            S.dl.cancel(fid)
        elif op == "clear":
            S.dl.clear_done()
        elif op == "add":
            return ok(S.dl.add(b.get("file_ids") or []))
        else:
            return err("Неизвестная операция", 404)
        return ok(S.dl.status())

    # ---------- импорт ----------
    @r.post("/api/import/scan")
    async def import_scan(request):
        b = await body(request)
        folders = [f for f in (b.get("paths") or []) if f]
        res = await asyncio.get_running_loop().run_in_executor(None, S.imp.scan, folders)
        return ok(res)

    @r.post("/api/import/apply")
    async def import_apply(request):
        b = await body(request)
        res = await asyncio.get_running_loop().run_in_executor(None, S.imp.apply, b.get("items") or [])
        return ok(res)

    @r.get("/api/import/jobs")
    async def import_jobs(request):
        return ok(S.imp.status())

    @r.post("/api/extra_dirs/add")
    async def extra_add(request):
        b = await body(request)
        res = await asyncio.get_running_loop().run_in_executor(None, S.imp.add_extra_folder, b["path"])
        return ok(res)

    @r.post("/api/extra_dirs/remove")
    async def extra_remove(request):
        b = await body(request)
        S.imp.remove_extra_folder(b["path"])
        return ok()

    @r.post("/api/attached_dirs/remove")
    async def attached_remove(request):
        b = await body(request)
        t, p = b["dir"], b["path"]
        def fn(d):
            lst = d.get("attached_dirs", {}).get(t, [])
            if p in lst:
                lst.remove(p)
        S.cfg.mutate(fn)
        S.mm.reconcile()
        S.mm.write_extra_paths()
        S.paths_changed()
        return ok()

    # ---------- LoRA и свои модели ----------
    @r.get("/api/loras")
    async def loras(request):
        return ok(await asyncio.get_running_loop().run_in_executor(None, S.lora_view))

    @r.get("/api/models/base_info")
    async def base_info(request):
        info = await asyncio.get_running_loop().run_in_executor(None, S.base_download_info, request.query.get("model_id", ""))
        if not info:
            return err("Неизвестная модель")
        info["installed"] = bool(S.mm.installed_variant(info["model_id"]))
        return ok(info)

    @r.post("/api/models/download_base")
    async def download_base(request):
        """«Скачать модель для этой LoRA»: рекомендуемый вариант (как в мастере) через обычный загрузчик."""
        b = await body(request)
        if not S.cfg.get("models_dir"):
            return err("Сначала выберите папку моделей")
        info = await asyncio.get_running_loop().run_in_executor(None, S.base_download_info, b.get("model_id", ""))
        if not info or not info.get("variant_id"):
            return err("Эту модель нельзя скачать из каталога")
        if S.mm.installed_variant(info["model_id"]):
            return ok({**info, "already": True})
        if info["manual"]:
            return err(f"Файлы модели «{info['name']}» нужно скачать вручную — откройте её на вкладке «Модели».")
        S.cfg.mutate(lambda d: d.setdefault("selected_variants", {}).__setitem__(info["model_id"], info["variant_id"]))
        res = S.dl.add(list(dict.fromkeys(info["files"])))
        S.notify()
        return ok({**info, "download": res})

    # ---------- «Вшить LoRA в модель» ----------
    @r.get("/api/bake/options")
    async def bake_options(request):
        return ok(await asyncio.get_running_loop().run_in_executor(None, S.baker.options))

    @r.post("/api/bake/plan")
    async def bake_plan(request):
        b = await body(request)
        return ok(await asyncio.get_running_loop().run_in_executor(None, S.baker.plan, b))

    @r.post("/api/bake/start")
    async def bake_start(request):
        b = await body(request)
        plan = await asyncio.get_running_loop().run_in_executor(None, S.baker.plan, b)
        if plan.get("blocked"):
            return err(plan["blocked"])
        req = {"kind": "bake", "model_id": plan["model_id"], "variant_id": plan["variant_id"],
               "part_id": plan["part_id"], "loras": [{k: lo.get(k) for k in ("file", "strength", "target")}
                                                     for lo in plan["loras"]], "name": plan["name"]}
        meta = {"kind": "bake", "model_name": plan["model_name"], "mode_title": "Вшивание LoRA",
                "prompt": plan["name"], "photo": False, "est_seconds": plan.get("est_seconds")}
        req["_meta"] = meta
        if S.gen.busy() or S.gen.queue:
            item = S.gen.enqueue(req, meta)
            if not S.gen.busy():
                S.gen.kick()
            return ok({"queued": True, "queue_id": item["id"], "position": len(S.gen.queue)})
        try:
            job = S.gen.start_bake(req)
        except RuntimeError as e:
            return err(str(e), 409)
        return ok(job.as_dict())

    # ---------- «Промпт с референса (JSON)» ----------
    def describe_info() -> dict:
        from . import describe as D
        m = S.mm.model(D.MODEL_ID) or {}
        dl = S.base_download_info(D.MODEL_ID) if m else None
        vid = S.describer.variant()
        sel = S.cfg.get("describe") or {}
        keys = D.normalize_sections(sel.get("sections")) if sel.get("sections") is not None else D.default_sections()
        detail = sel.get("detail") if sel.get("detail") in D.DETAILS else "detailed"
        hw = S.hw()
        variants = []
        for v in m.get("variants") or []:
            variants.append({"id": v["id"], "title": v.get("title", v["id"]),
                             "installed": S.mm.variant_installed(D.MODEL_ID, v["id"]),
                             "verdict": S.mm.verdict(m, v, hw)})
        est = {d: S.describer.estimate(vid, keys, d) for d in D.DETAILS} if (vid or dl) else {}
        return {"model_id": D.MODEL_ID, "name": m.get("name", ""), "installed": bool(vid), "variant": vid,
                "variant_title": (S.mm.variant(D.MODEL_ID, vid) or {}).get("title", "") if vid else "",
                "variants": variants, "download": dl, "sections": D.sections_view(), "groups": D.groups_view(), "selected": keys,
                "detail": detail, "details": D.DETAILS, "notes": sel.get("notes", ""), "estimate": est,
                "busy": S.gen.busy(), "queue": len(S.gen.queue)}

    @r.get("/api/describe/info")
    async def describe_info_h(request):
        return ok(await asyncio.get_running_loop().run_in_executor(None, describe_info))

    @r.post("/api/describe/start")
    async def describe_start(request):
        """{image: токен из /api/upload | path: файл из «Задач», detail, notes, sections, variant?}"""
        from . import describe as D
        b = await body(request)
        token = str(b.get("image") or "")
        if paths.output_rel(token) is not None:
            token = materialize_input(token)
        if b.get("path"):
            src = Path(str(b["path"]))
            if not src.is_file() or not allowed_file(src):
                return err("Файл не найден")
            if src.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}:
                return err("Описать можно только картинку")
            data = src.read_bytes()
            token = hashlib.sha1(data).hexdigest()[:20] + src.suffix.lower()
            dest = paths.inputs_dir() / token
            if not dest.exists():
                dest.write_bytes(data)
        if not token or not (paths.inputs_dir() / Path(token).name).exists():
            return err("Загрузите картинку-референс")
        if Path(token).suffix.lower() in {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".gif"}:
            return err("Нужна картинка, а не видео")
        if not S.describer.variant(b.get("variant")):
            return err("Модель «Описание референса (Qwen3.5 VL)» не скачана")
        keys = D.normalize_sections(b.get("sections"))
        detail = b.get("detail") if b.get("detail") in D.DETAILS else "detailed"
        notes = str(b.get("notes") or "")[:2000]
        S.cfg.update({"describe": {"sections": keys, "detail": detail, "notes": notes}})
        est = S.describer.estimate(S.describer.variant(b.get("variant")), keys, detail)
        req = {"kind": "describe", "image": Path(token).name, "detail": detail, "notes": notes, "sections": keys,
               "variant": b.get("variant"), "name": str(b.get("name") or "")[:120]}
        meta = {"kind": "describe", "model_name": "Qwen3.5 VL", "mode_title": "Промпт с референса (JSON)",
                "prompt": "Описание референса" + (f": {req['name']}" if req["name"] else ""), "photo": True,
                "est_seconds": est.get("seconds"), "image": req["image"]}
        req["_meta"] = meta
        if S.gen.busy() or S.gen.queue:
            item = S.gen.enqueue(req, meta)
            if not S.gen.busy():
                S.gen.kick()
            return ok({"queued": True, "queue_id": item["id"], "position": len(S.gen.queue)})
        try:
            job = S.gen.start_describe(req)
        except RuntimeError as e:
            return err(str(e), 409)
        return ok(job.as_dict())

    @r.get("/api/describe/result")
    async def describe_result(request):
        res = S.describer.get(request.query.get("id", ""))
        if res is None:
            return err("Описание не найдено — создайте его ещё раз", 404)
        return ok(res)

    @r.post("/api/describe/edit")
    async def describe_edit(request):
        """«Правка дизайн-скрипта словами»: {id, instruction} → задача describe_edit в общей очереди."""
        b = await body(request)
        res = S.describer.get(str(b.get("id") or ""))
        if not res or not res.get("versions"):
            return err("Описание не найдено — создайте его ещё раз")
        instr = str(b.get("instruction") or "").strip()
        if not instr:
            return err("Напишите, что изменить")
        if not S.describer.variant(res.get("variant")):
            return err("Модель «Описание референса (Qwen3.5 VL)» не скачана")
        cur = res["versions"][res["current"]]["json"]
        section = str(b.get("section") or "") or None
        if section and section not in json.loads(cur):
            return err("Этого пункта уже нет в описании")
        est = S.describer.edit_estimate(cur, res.get("variant"), instr)
        from .describe import title_of
        req = {"kind": "describe_edit", "base_id": res["id"], "instruction": instr[:2000], "section": section}
        meta = {"kind": "describe_edit", "model_name": "Qwen3.5 VL", "mode_title": "Правка дизайн-скрипта",
                "prompt": ("Правка «" + title_of(section) + "»: " if section else "Правка: ") + instr[:200],
                "photo": True, "est_seconds": est.get("seconds"), "image": res.get("image")}
        return describe_enqueue(req, meta)

    def describe_enqueue(req: dict, meta: dict):
        req["_meta"] = meta
        if S.gen.busy() or S.gen.queue:
            item = S.gen.enqueue(req, meta)
            if not S.gen.busy():
                S.gen.kick()
            return ok({"queued": True, "queue_id": item["id"], "position": len(S.gen.queue)})
        try:
            job = S.gen.start_describe(req)
        except RuntimeError as e:
            return err(str(e), 409)
        return ok(job.as_dict())

    @r.post("/api/describe/gloss")
    async def describe_gloss(request):
        """«По-русски»: русский пересказ пунктов текущей версии (только текст, кэшируется в версии)."""
        b = await body(request)
        res = S.describer.get(str(b.get("id") or ""))
        if not res or not res.get("versions"):
            return err("Описание не найдено — создайте его ещё раз")
        if not S.describer.variant(res.get("variant")):
            return err("Модель «Описание референса (Qwen3.5 VL)» не скачана")
        v = res["versions"][res["current"]]
        if v.get("gloss"):
            return ok({"cached": True, "result": res})
        meta = {"kind": "describe_gloss", "model_name": "Qwen3.5 VL", "mode_title": "Пункты по-русски",
                "prompt": f"Перевод пунктов (v{v['n']})", "photo": True, "image": res.get("image")}
        return describe_enqueue({"kind": "describe_gloss", "base_id": res["id"]}, meta)

    @r.post("/api/describe/add")
    async def describe_add(request):
        """«Добавить пункт»: описать выбранные пункты по исходной картинке и добавить новой версией."""
        b = await body(request)
        from . import describe as D
        res = S.describer.get(str(b.get("id") or ""))
        if not res or not res.get("versions"):
            return err("Описание не найдено — создайте его ещё раз")
        have = json.loads(res["versions"][res["current"]]["json"])
        add = [k for k in (b.get("sections") or []) if k in D.SECTION_KEYS and k not in have]
        if not add:
            return err("Выберите пункты, которых ещё нет в описании")
        if not res.get("image") or not (paths.inputs_dir() / Path(str(res["image"])).name).exists():
            return err("Исходная картинка не найдена — создайте описание заново")
        if not S.describer.variant(res.get("variant")):
            return err("Модель «Описание референса (Qwen3.5 VL)» не скачана")
        est = S.describer.estimate(res.get("variant"), add, res.get("detail") or "detailed")
        meta = {"kind": "describe", "model_name": "Qwen3.5 VL", "mode_title": "Добавить пункт",
                "prompt": "Добавить: " + ", ".join(D.title_of(k) for k in add), "photo": True,
                "est_seconds": est.get("seconds"), "image": res.get("image")}
        return describe_enqueue({"kind": "describe", "base_id": res["id"], "add_sections": add}, meta)

    @r.post("/api/describe/version")
    async def describe_version(request):
        """{id, op: undo|redo|goto|keep|discard|manual, index?, text?} → результат с цепочкой версий."""
        b = await body(request)
        op = str(b.get("op") or "")
        try:
            res = S.describer.version_op(str(b.get("id") or ""), op, b.get("index"), str(b.get("text") or ""),
                                         str(b.get("key") or ""))
        except ValueError as e:
            if op in ("check", "check_section"):        # проверка при уходе из поля — не ошибка запроса
                return ok({"error": str(e)})
            return err(str(e))
        if op in ("check", "check_section"):
            return ok({"error": ""})
        S.notify()
        return ok(res)

    @r.post("/api/describe/save")
    async def describe_save(request):
        b = await body(request)
        text = str(b.get("text") or "")
        if not text.strip():
            return err("Нечего сохранять")
        p = S.describer.save(text, str(b.get("name") or ""))
        if b.get("open"):
            try:
                open_in_explorer(p, select=True)
            except Exception:  # noqa: BLE001
                pass
        return ok({"path": str(p)})

    def CAM_caption(p: dict, m: dict, mode: dict) -> str:
        if not isinstance(p.get("camera"), dict):
            return ""
        from . import camera as CAM
        t = CAM.for_target(m, mode, p.get("width"), p.get("height"))
        return CAM.caption_ru(p["camera"], t["aspect"], t["image_conditioned"], t["is_video"])

    # ---------- «Голосовой ввод» ----------
    @r.get("/api/voice/status")
    async def voice_status(request):
        return ok(await asyncio.get_running_loop().run_in_executor(None, S.voice.status))

    @r.post("/api/voice/settings")
    async def voice_settings(request):
        from .voice import DEFAULTS, LANGS, MODELS
        b = await body(request)
        cur = S.voice.settings()
        if b.get("model") in ("auto", *MODELS):
            cur["model"] = b["model"]
        if b.get("language") in LANGS:
            cur["language"] = b["language"]
        for k, lo, hi in (("auto_stop", 0.0, 10.0), ("unload_min", 0.0, 1440.0)):
            if k in b:
                try:
                    cur[k] = max(lo, min(hi, float(b[k])))
                except (TypeError, ValueError):
                    cur[k] = DEFAULTS[k]
        S.cfg.update({"voice": cur})
        return ok(S.voice.status())

    @r.post("/api/voice/transcribe")
    async def voice_transcribe(request):
        """Тело — WAV (запись из страницы, 16 кГц моно PCM16). ?lang=auto|ru|en|kk. Распознаёт Whisper на процессоре."""
        data = await request.read()
        if len(data) > 64 * 1024 * 1024:
            return err("Запись слишком длинная (больше 30 минут)")
        lang = request.query.get("lang") or None
        try:
            res = await asyncio.get_running_loop().run_in_executor(None, S.voice.transcribe, data, lang)
        except ValueError as e:
            return err(f"Не удалось прочитать запись: {e}")
        except Exception as e:  # noqa: BLE001
            return err(f"Голосовой ввод не сработал: {e}")
        return ok(res)

    # ---------- «Сцена» (порт «Превиз Omni»): проекты на диске вместо базы артефакта ----------
    def scene_err(e: Exception):
        if isinstance(e, FileNotFoundError):
            return err(str(e) or "Не найдено", 404)
        return err(str(e))

    @r.get("/api/scene/projects")
    async def scene_projects(request):
        return ok({"projects": S.scenes.projects(), "root": str(S.scenes.root())})

    @r.post("/api/scene/projects/new")
    async def scene_project_new(request):
        b = await body(request)
        try:
            pid = S.scenes.create(str(b.get("title") or "Новый проект"), b.get("clips") or None, b.get("meta") or None)
        except Exception as e:  # noqa: BLE001
            return scene_err(e)
        return ok({"id": pid})

    @r.post("/api/scene/projects/import")
    async def scene_project_import(request):
        """Перенос данных превиза-артефакта: {meta, clips} или {"project/meta": …, "clips/<id>": …}."""
        b = await body(request)
        try:
            pid = S.scenes.import_data(b.get("data") or b, b.get("title"))
        except Exception as e:  # noqa: BLE001
            return scene_err(e)
        return ok({"id": pid})

    @r.get("/api/scene/db")
    async def scene_db(request):
        try:
            return ok(S.scenes.snapshot(request.query.get("project") or ""))
        except Exception as e:  # noqa: BLE001
            return scene_err(e)

    @r.post("/api/scene/db/set")
    async def scene_db_set(request):
        b = await body(request)
        try:
            doc = S.scenes.set_doc(str(b.get("project") or ""), str(b.get("path") or ""), b.get("data") or {},
                                   merge=bool(b.get("merge")))
        except Exception as e:  # noqa: BLE001
            return scene_err(e)
        return ok({"doc": doc})

    @r.post("/api/scene/db/delete")
    async def scene_db_delete(request):
        b = await body(request)
        try:
            S.scenes.delete_doc(str(b.get("project") or ""), str(b.get("path") or ""))
        except Exception as e:  # noqa: BLE001
            return scene_err(e)
        return ok()

    @r.post("/api/scene/db/add")
    async def scene_db_add(request):
        b = await body(request)
        try:
            S.scenes.log(str(b.get("project") or ""), b.get("data") or {})
        except Exception as e:  # noqa: BLE001
            return scene_err(e)
        return ok()

    @r.post("/api/scene/files/{op}")
    async def scene_files(request):
        """Замена помощника host:previz-files: get_folder | pick_folder | write_files | open_folder."""
        op = request.match_info["op"]
        b = await body(request)
        pid = str(b.get("project") or "")
        try:
            if op == "get_folder":
                return ok({"root": str(S.scenes.export_dir(pid))})
            if op == "pick_folder":
                if not S.pick_folder_cb:
                    return ok({"root": str(S.scenes.export_dir(pid)), "native": False})
                cur = str(S.scenes.export_dir(pid))
                res = await asyncio.get_running_loop().run_in_executor(None, S.pick_folder_cb, cur)
                if res:
                    S.scenes.set_doc(pid, "project/meta", {"exportDir": str(res)}, merge=True)
                return ok({"root": str(S.scenes.export_dir(pid))})
            if op == "write_files":
                files = await asyncio.get_running_loop().run_in_executor(None, S.scenes.write_files, pid, b.get("files") or [])
                return ok({"written": len(files)})
            if op == "open_folder":
                base = S.scenes.export_dir(pid)
                sub = str(b.get("path") or "").replace("\\", "/").strip("/")
                target = (base / sub) if sub and ".." not in sub.split("/") else base
                open_in_explorer(target if target.exists() else base)
                return ok({})
        except Exception as e:  # noqa: BLE001
            return scene_err(e)
        return err("неизвестная операция")

    @r.post("/api/scene/shot_prompt")
    async def scene_shot_prompt(request):
        """Шот «Сцены» → промпт под модель/режим: {model_id, mode_id, width, height, shot} → {prompt, parts, camera}."""
        from . import camera as CAM
        from . import shotprompt as SP
        b = await body(request)
        m = S.mm.model(b.get("model_id") or "") or {}
        try:
            mode = next((x for x in _wf().list_modes(b.get("model_id") or "") if x.get("id") == b.get("mode_id")), None)
        except Exception:  # noqa: BLE001
            mode = None
        t = CAM.for_target(m, mode, b.get("width"), b.get("height"))
        try:
            res = SP.build(b.get("shot") or {}, t["family"], t["is_video"], t["image_conditioned"], t["aspect"] or 16 / 9)
        except Exception as e:  # noqa: BLE001
            return err(f"Не удалось собрать промпт шота: {e}")
        return ok({**res, "target": t})

    @r.post("/api/scene/control")
    async def scene_control(request):
        """Карта управления шота из 3D → входной файл: {kind: pose|depth, width, height, fps,
        frames: [{people, camera}] (поза) | ["data:image/png;base64,…"] (глубина)} → {token, kind: image|video, url}.
        Один кадр — PNG, несколько — mp4 с тем же числом кадров."""
        from . import controlmap as CM
        b = await body(request)
        kind = b.get("kind")
        W, Hh = int(b.get("width") or 832), int(b.get("height") or 480)
        fr = b.get("frames") or []
        if kind not in ("pose", "depth") or not fr or not (64 <= W <= 4096 and 64 <= Hh <= 4096) or len(fr) > 600:
            return err("Неверный запрос карты")

        def work():
            if kind == "pose":
                imgs = [CM.render_pose(f.get("people") or [], f.get("camera") or {}, W, Hh) for f in fr]
            else:
                imgs = [CM.load_png(base64.b64decode(str(x).split(",", 1)[-1]), (W, Hh)) for x in fr]
            if len(imgs) == 1:
                return CM.save_input(CM.png_bytes(imgs[0]), ".png"), "image"
            return CM.save_input(CM.encode_mp4(imgs, float(b.get("fps") or 16)), ".mp4"), "video"
        try:
            token, k = await asyncio.get_running_loop().run_in_executor(None, work)
        except Exception as e:  # noqa: BLE001
            return err(f"Не удалось сделать карту: {e}")
        return ok({"token": token, "kind": k, "name": f"{kind}_{token}", "url": "/api/input/" + token, "frames": len(fr)})

    @r.get("/api/frames_for")
    async def frames_for_h(request):
        try:
            n = _wf().frames_for(request.query.get("model_id") or "", float(request.query.get("seconds") or 1))
        except Exception as e:  # noqa: BLE001
            return err(str(e))
        return ok({"frames": n})

    @r.get("/api/scene/export_zip")
    async def scene_export_zip(request):
        pid = request.query.get("project") or ""
        try:
            data = await asyncio.get_running_loop().run_in_executor(None, S.scenes.export_zip, pid)
        except Exception as e:  # noqa: BLE001
            return scene_err(e)
        return web.Response(body=data, content_type="application/zip",
                            headers={"Content-Disposition": f'attachment; filename="{pid}.zip"'})

    @r.post("/api/voice/unload")
    async def voice_unload(request):
        await asyncio.get_running_loop().run_in_executor(None, S.voice.unload)
        return ok()

    # ---------- «Камера» ----------
    @r.get("/api/camera/info")
    async def camera_info(request):
        from . import camera as CAM
        return ok(CAM.info())

    def camera_target(b: dict) -> dict:
        from . import camera as CAM
        mid, mode_id = b.get("model_id") or "", b.get("mode_id") or ""
        m = S.mm.model(mid) or {}
        mode = None
        if mid:
            try:
                mode = next((x for x in _wf().list_modes(mid) if x.get("id") == mode_id), None)
            except Exception:  # noqa: BLE001
                mode = None
        return CAM.for_target(m, mode, b.get("width"), b.get("height"))

    @r.post("/api/camera/describe")
    async def camera_describe(request):
        """{camera, model_id, mode_id, width, height} → подпись по-русски, точный английский текст, конечная поза."""
        from . import camera as CAM
        b = await body(request)
        t = camera_target(b)
        cam = CAM.normalize(b.get("camera"))
        c = CAM.clause(cam, t["family"], t["aspect"], t["is_video"], t["image_conditioned"])
        return ok({"camera": cam, "caption": CAM.caption_ru(cam, t["aspect"], t["image_conditioned"], t["is_video"]),
                   "clause": c["text"], "parts": CAM.parts(cam, t["aspect"]), "target": t,
                   "end_pose": CAM.end_pose(cam, t["aspect"]) if t["is_video"] else None})

    @r.post("/api/camera/preset")
    async def camera_preset(request):
        """{camera, kind: shot|angle|side|lens, value, width, height} → новое состояние камеры."""
        from . import camera as CAM
        b = await body(request)
        t = camera_target(b)
        return ok(CAM.apply_preset(b.get("camera") or {}, str(b.get("kind") or ""), str(b.get("value") or ""),
                                   t["aspect"]))

    # ---------- «Улучшить промпт» ----------
    def enhance_info(model_id: str, mode_id: str) -> dict:
        from . import describe as D
        vid = S.describer.variant()
        style = S.enhancer.target(model_id, mode_id) if model_id else None
        m = S.mm.model(D.MODEL_ID) or {}
        rec = None
        if vid in ("2b", "2b_free"):   # 2B путается на длинных промптах — советуем 4B (без цензуры)
            want = "4b_free"
            v = S.mm.variant(D.MODEL_ID, want) or {}
            fids = list(v.get("files") or [])
            items = {i["file_id"]: i for i in S.dl.status()["items"]}
            rec = {"variant_id": want, "title": v.get("title", want),
                   "need_gb": round(sum(S.mm.remaining_bytes(f) for f in fids) / GB, 1),
                   "verdict": S.mm.verdict(m, v, S.hw()) if v else None,
                   "downloading": any(f in items and items[f]["status"] in ("queued", "downloading", "paused")
                                      for f in fids)}
        return {"installed": bool(vid), "variant": vid,
                "variant_title": (S.mm.variant(D.MODEL_ID, vid) or {}).get("title", "") if vid else "",
                "download": None if vid else S.base_download_info(D.MODEL_ID), "recommend": rec,
                "model_id": D.MODEL_ID, "style": style,
                "estimate": S.enhancer.estimate(style, "x" * 120, False, vid) if style and vid else {}}

    @r.get("/api/enhance/info")
    async def enhance_info_h(request):
        q = request.query
        return ok(await asyncio.get_running_loop().run_in_executor(None, enhance_info, q.get("model_id", ""),
                                                                  q.get("mode_id", "")))

    def enhance_enqueue(req: dict, meta: dict):
        req["_meta"] = meta
        if S.gen.busy() or S.gen.queue:
            item = S.gen.enqueue(req, meta)
            if not S.gen.busy():
                S.gen.kick()
            return ok({"queued": True, "queue_id": item["id"], "position": len(S.gen.queue)})
        try:
            job = S.gen.start_describe(req)
        except RuntimeError as e:
            return err(str(e), 409)
        return ok(job.as_dict())

    @r.post("/api/enhance/start")
    async def enhance_start(request):
        """{idea, model_id, mode_id, image?: токен картинки из формы, use_image}"""
        b = await body(request)
        idea = str(b.get("idea") or "").strip()
        if not idea:
            return err("Напишите идею в поле промпта")
        if not b.get("model_id"):
            return err("Выберите модель генерации")
        if not S.describer.variant():
            return err("Нужна модель «Описание референса (Qwen3.5 VL)» — скачайте её")
        image = materialize_input(str(b.get("image") or "")) if b.get("use_image") else Path(str(b.get("image") or "")).name
        use_image = bool(b.get("use_image")) and bool(image) and (paths.inputs_dir() / image).exists()
        style = S.enhancer.target(b["model_id"], b.get("mode_id"))
        est = S.enhancer.estimate(style, idea, use_image)
        req = {"kind": "enhance", "idea": idea[:4000], "model_id": b["model_id"], "mode_id": b.get("mode_id"),
               "image": image if use_image else "", "use_image": use_image, "camera_separate": bool(b.get("camera_on"))}
        meta = {"kind": "enhance", "model_name": "Qwen3.5 VL", "mode_title": "Улучшить промпт · " + style["model_name"],
                "prompt": idea[:200], "photo": True, "est_seconds": est.get("seconds"),
                "image": image if use_image else ""}
        return enhance_enqueue(req, meta)

    @r.post("/api/enhance/again")
    async def enhance_again(request):
        """«Ещё вариант» (без instruction) или «Изменить словами» ({id, instruction})."""
        b = await body(request)
        res = S.enhancer.get(str(b.get("id") or ""))
        if not res:
            return err("Результат не найден — улучшите промпт заново")
        if not S.describer.variant():
            return err("Нужна модель «Описание референса (Qwen3.5 VL)» — скачайте её")
        instr = str(b.get("instruction") or "").strip()
        est = S.enhancer.estimate(res["style"], res["idea"], bool(res.get("use_image")))
        req = {"kind": "enhance", "base_id": res["id"], "instruction": instr[:2000]}
        meta = {"kind": "enhance", "model_name": "Qwen3.5 VL",
                "mode_title": ("Правка промпта · " if instr else "Ещё вариант · ") + res["style"]["model_name"],
                "prompt": (instr or res["idea"])[:200], "photo": True, "est_seconds": est.get("seconds"),
                "image": res.get("image") if res.get("use_image") else ""}
        return enhance_enqueue(req, meta)

    @r.get("/api/enhance/result")
    async def enhance_result(request):
        res = S.enhancer.get(request.query.get("id", ""))
        return ok(res) if res else err("Результат не найден", 404)

    @r.post("/api/enhance/version")
    async def enhance_version(request):
        b = await body(request)
        try:
            res = S.enhancer.version_op(str(b.get("id") or ""), str(b.get("op") or ""), b.get("index"),
                                        str(b.get("text") or ""))
        except ValueError as e:
            return err(str(e))
        return ok(res)

    @r.get("/api/custom_models")
    async def custom_models(request):
        return ok(S.cfg.get("custom_models") or [])

    @r.post("/api/custom_models/add")
    async def custom_add(request):
        b = await body(request)
        if not S.mm.model(b.get("base_model_id", "")):
            return err("Выберите модель каталога, к которой относятся веса")
        res = await asyncio.get_running_loop().run_in_executor(None, S.imp.apply, [{
            "path": b["path"], "kind": "custom", "base_model_id": b["base_model_id"], "name": b.get("name", ""),
            "dir": b.get("dir") or "diffusion_models", "action": b.get("action", "attach")}])
        return ok(res)

    @r.post("/api/custom_models/remove")
    async def custom_remove(request):
        b = await body(request)
        removed = S.mm.remove_custom_model(b["id"], bool(b.get("delete_files")))
        S.mm.write_library()
        S.notify()
        return ok({"deleted": removed})

    # ---------- обновления и движок ----------
    @r.get("/api/updates")
    async def updates(request):
        return ok(S.upd.state())

    @r.post("/api/updates/check")
    async def updates_check(request):
        res = await S.upd.check_all(S.http)
        return ok(res)

    @r.post("/api/updates/apply")
    async def updates_apply(request):
        b = await body(request)
        fids = b.get("file_ids") or list(((S.cfg.get("updates") or {}).get("files") or {}).keys())
        return ok(S.dl.add(fids, force=True))

    @r.get("/api/engine")
    async def engine_get(request):
        return ok({**S.engine_info(), "log_tail": list(S.engine.tail)[-200:]})

    @r.post("/api/engine/restart")
    async def engine_restart(request):
        if S.gen.busy():
            return err("Идёт генерация")
        S.gen.engine_ready = False
        await asyncio.get_running_loop().run_in_executor(None, S.engine.restart)
        asyncio.ensure_future(S.gen.watch_engine())
        return ok(S.engine_info())

    @r.post("/api/engine/update")
    async def engine_update(request):
        if S.gen.busy():
            return err("Дождитесь окончания генерации")
        S.gen.engine_ready = False
        started = S.upd.run_engine_update(S.engine, on_done=lambda: S.loop.call_soon_threadsafe(
            lambda: asyncio.ensure_future(S.gen.watch_engine())))
        if not started:
            return err(S.upd.engine_update.get("log") or "Обновление уже идёт")
        return ok()

    @r.post("/api/engine/reinstall")
    async def engine_reinstall(request):
        b = await body(request)
        if S.gen.busy():
            return err("Дождитесь окончания генерации")
        res = S.upd.run_engine_reinstall(S.engine, b.get("flavor") or "auto")
        if not res.get("ok"):
            return err(res.get("error", "Не удалось запустить установку движка"))
        # установщик ждёт нашего выхода, затем перезапускает GenStudio
        S.loop.call_later(1.0, S.quit)
        return ok({"quitting": True})

    @r.get("/api/engine/task_log")
    async def engine_task_log(request):
        return ok({**{k: S.upd.engine_update.get(k) for k in ("running", "rc", "kind")},
                   "log": S.upd.engine_update.get("log", "")})

    # ---------- генерация ----------
    @r.get("/api/models/installed")
    async def models_installed(request):
        return ok(await asyncio.get_running_loop().run_in_executor(None, S.installed_view))

    @r.post("/api/models/rescan")
    async def models_rescan(request):
        def work():
            S.mm.ensure_dirs()
            S.mm.reconcile()
            S.mm.write_extra_paths()
            S.mm.write_library()
            return list(S.mm.last_found)
        found = await asyncio.get_running_loop().run_in_executor(None, work)
        inst = S.mm.installed_files_map()
        S.paths_changed()
        S.notify()
        return ok({"found": found, "installed_count": len(inst)})

    @r.get("/api/civitai/search")
    async def civitai_search(request):
        q = request.query
        model_id = q.get("model_id") or ""
        try:
            res = await S.civitai.search(model_id, q.get("query", ""), q.get("sort", "popular"),
                                         q.get("period", "AllTime"), q.get("cursor", ""),
                                         nsfw=S.cfg.get("civitai_nsfw", True))
        except Exception as e:  # noqa: BLE001
            return err(f"Не удалось связаться с Civitai: {e}", 502)
        have = {Path(x["path"]).name.lower() for x in S.mm.list_loras()}
        dl = {i["file_id"]: i for i in S.dl.status()["items"]}
        for it in res["items"]:
            for v in it["versions"]:
                v["installed"] = str(v["file"]).lower() in have
                d = dl.get(f"civitai:{v['version_id']}")
                v["download"] = {"status": d["status"], "percent": d["percent"], "error": d["error"]} if d else None
        res["blur"] = S.cfg.get("civitai_blur", True)
        return ok(res)

    @r.get("/api/civitai/check")
    async def civitai_check(request):
        try:
            return ok(await S.civitai.check_key())
        except Exception as e:  # noqa: BLE001
            return ok({"ok": False, "message": f"Не удалось связаться с Civitai: {e}"})

    @r.post("/api/civitai/download")
    async def civitai_download(request):
        b = await body(request)
        m, v = b.get("model") or {}, b.get("version") or {}
        if not v.get("version_id") or not v.get("file"):
            return err("Нет данных о версии LoRA")
        md = S.cfg.models_dir
        if not md:
            return err("Сначала выберите папку моделей (Настройки)")
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(v["file"])).strip() or f"lora_{v['version_id']}.safetensors"
        dest = Path(md) / "loras" / "civitai" / safe
        info = {"source": "civitai", "for_model": b.get("model_id") or "", "name": m.get("name") or safe,
                "version": v.get("name") or "", "base": v.get("base") or "", "trained_words": v.get("trained_words") or [],
                "page": m.get("page") or "", "creator": m.get("creator") or "", "version_id": v["version_id"],
                "sha256": v.get("sha256") or "", "preview": ((v.get("images") or [{}])[0] or {}).get("url") or ""}
        approx = int(float(v.get("size_mb") or 0) * 1024 * 1024) or None
        res = S.dl.add_custom(f"civitai:{v['version_id']}", v.get("download_url") or
                              f"https://civitai.com/api/download/models/{v['version_id']}",
                              dest, f"LoRA: {info['name']}", approx, info)
        if res.get("exists"):
            from .civitai import write_sidecar, read_sidecar
            if not read_sidecar(dest):
                write_sidecar(dest, dict(info, file=dest.name))
        S.notify()
        return ok({**res, "file": f"civitai/{safe}"})

    @r.get("/api/models/pending")
    async def models_pending(request):
        """Модели, которые сейчас докачиваются: для выпадающего списка «Создать» и полоски прогресса."""
        st = S.dl.status()
        items = {i["file_id"]: i for i in st["items"]}
        active = {f for f, i in items.items() if i["status"] in ("queued", "downloading", "paused", "error")}
        res = []
        if active:
            for m in S.mm.catalog().get("models", []):
                if S.mm.installed_variant(m["id"]):
                    continue
                for v in m.get("variants") or []:
                    fids = v.get("files") or []
                    if not fids or not (set(fids) & active):
                        continue
                    total = done = 0
                    for f in fids:
                        size = S.mm.file_bytes(f)
                        total += size
                        if S.mm.is_installed(f):
                            done += size
                        elif f in items:
                            done += items[f]["done"] or 0
                    st_m = "downloading" if any(items.get(f, {}).get("status") == "downloading" for f in fids) else \
                        "error" if any(items.get(f, {}).get("status") == "error" for f in fids) else \
                        "paused" if any(items.get(f, {}).get("status") == "paused" for f in fids) else "queued"
                    res.append({"id": m["id"], "name": m.get("name", m["id"]), "variant": v.get("id"),
                                "variant_title": v.get("title", ""), "status": st_m,
                                "pct": round(100 * done / total) if total else 0,
                                "done": done, "total": total})
                    break
        return ok({"models": res, "speed": st["speed"], "eta": st["eta"], "active": st["active"]})

    @r.post("/api/translate")
    async def translate(request):
        """{text, direction: ru-en | en-ru | auto (по умолчанию ru-en), pairs?} → {text, changed, pairs, direction, json}.
        pairs — из ответа на прошлый перевод этого поля в обратную сторону: неизменённые сегменты вернутся дословно."""
        from . import prompt_tr as PT
        b = await body(request)
        text = str(b.get("text") or "")
        direction = str(b.get("direction") or "ru-en")
        if direction == "auto":
            lang = PT.detect(text)
            direction = "en-ru" if lang == "en" else "ru-en"
        if direction not in ("ru-en", "en-ru"):
            return err("Неизвестное направление перевода")
        if len(text) > 20000:
            return err("Слишком длинный текст для перевода")
        pairs = b.get("pairs") if isinstance(b.get("pairs"), list) else None
        try:
            res = await asyncio.get_running_loop().run_in_executor(None, S.translator.translate_doc, text, direction, pairs)
        except Exception as e:  # noqa: BLE001
            return err(f"Не удалось перевести: {e}. Проверьте интернет для первой загрузки переводчика.", 500)
        return ok({**res, "direction": direction})

    @r.get("/api/translate/status")
    async def translate_status(request):
        return ok({**S.translator.state, "installed": S.translator.installed(),
                   "installed_en_ru": S.translator.installed("en-ru")})

    @r.post("/api/translate/detect")
    async def translate_detect(request):
        from . import prompt_tr as PT
        b = await body(request)
        return ok({"lang": PT.detect(str(b.get("text") or ""))})

    @r.get("/api/modes")
    async def modes(request):
        return ok(_wf().list_modes(request.query["model_id"]))

    @r.post("/api/estimate")
    async def estimate(request):
        b = await body(request)
        return ok(S.estimate_view(b))

    @r.post("/api/upload")
    async def upload(request):
        reader = await request.multipart()
        field = await reader.next()
        while field is not None and field.name != "file":
            field = await reader.next()
        if field is None:
            return err("Нет файла")
        name = field.filename or "file"
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXT:
            return err(f"Неподдерживаемый тип файла: {ext or name}")
        h = hashlib.sha1()
        tmp = paths.inputs_dir() / f"_upload_{os.getpid()}_{time.time_ns()}{ext}"
        size = 0
        with open(tmp, "wb") as fh:
            while True:
                chunk = await field.read_chunk(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
                size += len(chunk)
                fh.write(chunk)
        token = h.hexdigest()[:20] + ext
        dest = paths.inputs_dir() / token
        if dest.exists():
            tmp.unlink()
        else:
            os.replace(tmp, dest)
        kind = "video" if ext in {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".gif"} else "image"
        return ok({"token": token, "name": name, "kind": kind, "size": size, "url": f"/api/input/{token}"})

    @r.get("/api/input/{token:.+}")
    async def input_file(request):
        tok = request.match_info["token"]
        p = paths.resolve_input(tok, S.cfg.output_dir)
        if not p.is_file() or (paths.output_rel(tok) is not None and not allowed_file(p)):
            raise web.HTTPNotFound()
        return web.FileResponse(p)

    @r.post("/api/input/from_output")
    async def input_from_output(request):
        """Результат из «Задач» → токен входного файла «out:<путь в папке результатов>» без копирования и загрузки:
        при генерации движок читает файл прямо из своей папки output (LoadImage «… [output]»)."""
        b = await body(request)
        src = Path(str(b.get("path") or ""))
        if not src.is_file() or not allowed_file(src):
            return err("Файл не найден — возможно, он удалён или перенесён")
        ext = src.suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXT:
            return err(f"Неподдерживаемый тип файла: {ext}")
        token = paths.output_token(src, S.cfg.output_dir)
        if not token:
            return err("Файл не в папке результатов — перетащите его из Проводника")
        kind = "video" if ext in {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".gif"} else "image"
        return ok({"token": token, "name": src.name, "kind": kind, "size": src.stat().st_size,
                   "url": "/api/input/" + token, "path": str(src)})

    def materialize_input(token: str) -> str:
        """Для ИИ-помощников (описание, «Улучшить промпт»): токен «out:…» → обычный токен в inputs (копия по хэшу)."""
        if paths.output_rel(token) is None:
            return Path(token).name
        src = paths.resolve_input(token, S.cfg.output_dir)
        if not src.is_file() or not allowed_file(src):
            return ""
        data = src.read_bytes()
        t = hashlib.sha1(data).hexdigest()[:20] + src.suffix.lower()
        dest = paths.inputs_dir() / t
        if not dest.exists():
            dest.write_bytes(data)
        return t

    @r.post("/api/clipboard/files")
    async def clipboard_files(request):
        """«Копировать файл» / Ctrl+C на карточке: файл в буфер обмена Windows (CF_HDROP), вставка в Проводник/мессенджер."""
        from . import clipboard
        b = await body(request)
        files = [Path(str(x)) for x in (b.get("paths") or ([b["path"]] if b.get("path") else []))]
        if not files or not all(f.is_file() and allowed_file(f) for f in files):
            return err("Файл не найден")
        try:
            await asyncio.get_running_loop().run_in_executor(None, clipboard.copy_files, files)
        except Exception as e:  # noqa: BLE001
            return err(f"Не удалось скопировать файл: {e}")
        return ok({"copied": len(files)})

    @r.post("/api/native/drag")
    async def native_drag(request):
        """Перетаскивание файла из окна в Проводник средствами Windows (OLE DoDragDrop через WinForms) —
        работает только в окне приложения; страница вызывает это, пока кнопка мыши зажата."""
        b = await body(request)
        f = Path(str(b.get("path") or ""))
        if not f.is_file() or not allowed_file(f):
            return err("Файл не найден")
        cb = getattr(S, "native_drag_cb", None)
        if not cb:
            return err("Доступно только в окне приложения в Windows")
        try:
            started = bool(cb([str(f.resolve())]))
        except Exception as e:  # noqa: BLE001
            return err(f"Не удалось начать перетаскивание: {e}")
        return ok({"started": started})

    def assemble_prompt(p: dict, m: dict, mode: dict, files: dict) -> tuple[dict, str]:
        """Итоговый промпт при отправке: метки «@imageN» → формат модели (reftags), затем фраза «Камеры».
        В params: prompt_user — как в поле (с метками), prompt — что ушло модели."""
        from . import reftags as RT
        raw = str(p.get("prompt") or "")
        text = RT.rewrite(raw, m, mode, files)
        p = dict(p)
        if isinstance(p.get("negative"), str) and RT.TAG_RE.search(p["negative"]):
            p["negative"] = RT.rewrite(p["negative"], {}, mode)          # в негативе метки не нужны
        cam = p.get("camera")
        if isinstance(cam, dict) and cam.get("enabled"):
            from . import camera as CAM
            t = CAM.for_target(m, mode, p.get("width"), p.get("height"))
            cam = CAM.normalize(cam)
            text, cl = CAM.assemble(text, cam, t["family"], t["aspect"], t["is_video"], t["image_conditioned"])
            p.update({"camera": cam, "camera_clause": cl})
        else:
            p.pop("camera", None)
        if text != raw:
            p.update({"prompt_user": raw, "prompt": text})
        return p, text

    @r.post("/api/prompt/final")
    async def prompt_final(request):
        """«Показать текст»: что уйдёт модели — метки референсов заменены, фраза камеры добавлена."""
        b = await body(request)
        m = S.mm.model(b.get("model_id") or "") or {}
        try:
            mode = next((x for x in _wf().list_modes(b.get("model_id") or "") if x.get("id") == b.get("mode_id")), {}) or {}
        except Exception:  # noqa: BLE001
            mode = {}
        p, text = assemble_prompt(b.get("params") or {}, m, mode, b.get("files") or {})
        return ok({"prompt": text, "negative": p.get("negative") or "", "camera_clause": p.get("camera_clause") or ""})

    @r.post("/api/generate")
    async def generate(request):
        b = await body(request)
        if not b.get("model_id") or not b.get("mode_id"):
            return err("Выберите модель и режим")
        p0 = b.get("params") or {}
        if p0.get("custom_id"):
            c = S.mm.custom_model(p0["custom_id"])
            cp = S.mm.custom_params(b["model_id"], p0["custom_id"])
            if not c or not cp:
                return err("Свои веса не найдены — возможно, файл удалён. Выберите модель заново.")
            if c.get("modes") and b["mode_id"] not in c["modes"]:
                titles = {m["id"]: m["title"] for m in _wf().list_modes(b["model_id"])}
                return err(f"Веса «{c.get('name')}» подходят только для режимов: "
                           + ", ".join(titles.get(x, x) for x in c["modes"]))
            b = {**b, "params": {**p0, **cp}}
        est = S.estimate_view({**(b.get("params") or {}), "model_id": b["model_id"], "mode_id": b["mode_id"]})
        if est.get("blocked"):
            return err(est["blocked"])
        miss = S.missing_for(b["model_id"], b["mode_id"], b.get("params") or {})
        if miss:
            return err("Для этого режима не скачаны файлы: " + ", ".join(miss) + ". Скачайте их на вкладке «Модели».")
        p = b.get("params") or {}
        m = S.mm.model(b["model_id"]) or {}
        mode = next((x for x in _wf().list_modes(b["model_id"]) if x.get("id") == b["mode_id"]), {}) or {}
        # «Камера»: текст о кадре добавляется к промпту только здесь, при отправке (поле промпта не меняется)
        p = {k: v for k, v in p.items() if k not in ("prompt_user", "camera_clause")}
        p, _final = assemble_prompt(p, m, mode, b.get("files") or {})
        b = {**b, "params": p}
        sref = p.get("scene_ref") if isinstance(p.get("scene_ref"), dict) else None
        meta = {"model_name": m.get("name", b["model_id"]),
                "mode_title": ((str(sref.get("label")) + " · ") if sref and sref.get("label") else "") + mode.get("title", b["mode_id"]),
                "prompt": str(p.get("prompt_user") or p.get("prompt") or "")[:300], "width": p.get("width"),
                "height": p.get("height"), "camera": CAM_caption(p, m, mode),
                "seconds": None if p.get("photo") else p.get("seconds"), "photo": bool(p.get("photo")),
                "steps": p.get("steps"), "cfg": p.get("cfg"), "est_seconds": (est.get("current") or {}).get("seconds"),
                "seed": p.get("seed")}
        b = {**b, "_meta": meta}  # карточка задачи в «Задачах»
        if S.gen.busy() or S.gen.queue:
            item = S.gen.enqueue(b, meta)
            if not S.gen.busy():
                S.gen.kick()
            return ok({"queued": True, "queue_id": item["id"], "position": len(S.gen.queue)})
        try:
            job = S.gen.start(b)
        except RuntimeError as e:
            return err(str(e), 409)
        return ok(job.as_dict())

    @r.post("/api/queue/{op}")
    async def queue_op(request):
        b = await body(request)
        S.gen.queue_op(request.match_info["op"], b.get("id"))
        return ok({"queue": S.gen.queue_view()})

    @r.post("/api/stop")
    async def stop(request):
        await S.gen.stop()
        return ok()

    @r.get("/api/job")
    async def job(request):
        return ok(S.gen.job.as_dict() if S.gen.job else None)

    @r.post("/api/calibrate")
    async def calibrate(request):
        b = await body(request)
        mid = b.get("model_id")
        if not mid:
            inst = S.mm.installed_models()
            vid = [m for m in inst if any(x.get("is_video") for x in m["modes"])]
            if not vid:
                return err("Нет установленной видеомодели для замера")
            mid = vid[0]["id"]
        modes = _wf().list_modes(mid)
        mode = next((m for m in modes if m.get("is_video") and not [i for i in _inputs(m) if "image" in i or "video" in i]), None) \
            or next((m for m in modes if m.get("is_video")), None)
        if not mode:
            return err("У модели нет видеорежима")
        d = mode.get("defaults") or {}
        w, h = preset_dims("480p", d.get("width", 16), d.get("height", 9))
        try:
            job = S.gen.start_calibration(mid, mode["id"], w, h)
        except RuntimeError as e:
            return err(str(e), 409)
        return ok(job.as_dict())

    @r.post("/api/calibration/reset")
    async def calib_reset(request):
        S.gen.save_calibration({})
        return ok()

    @r.post("/api/preprocess")
    async def preprocess(request):
        """«Показать карту»: только обработка примера (поза/глубина/контуры), без генерации."""
        b = await body(request)
        kind = str(b.get("kind") or "")
        files = {k: v for k, v in (b.get("files") or {}).items() if k in ("control_video", "control_image") and v}
        if not files:
            return err("Сначала загрузите фото или видео-пример")
        if kind not in ("pose", "depth", "canny"):
            return err("Карту можно показать для «Поза», «Глубина» или «Контуры»")
        params = dict(b.get("params") or {})
        if b.get("model_id"):
            params["model_id"] = b["model_id"]
        if b.get("seconds") and b.get("model_id"):
            try:
                params["frames"] = _wf().frames_for(b["model_id"], float(b["seconds"]))
            except Exception:  # noqa: BLE001
                pass
        try:
            res = await S.gen.run_preprocess(kind, files, params)
        except Exception as e:  # noqa: BLE001
            return err(str(e) or e.__class__.__name__, 500)
        return ok(res)

    # ---------- проверка промптов движком (CI) ----------
    @r.post("/api/validate")
    async def validate(request):
        from .jobs import validate_prompt
        b = await body(request)
        res = await validate_prompt(S.gen, b["model_id"], b["mode_id"], b.get("params"), b.get("variant_id"))
        return web.json_response({**res, "data": res}, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))

    @r.get("/api/validate_all")
    async def validate_all(request):
        from .jobs import validate_prompt
        results = []
        for m in S.mm.catalog().get("models", []):
            try:
                modes = _wf().list_modes(m["id"])
            except Exception as e:  # noqa: BLE001
                results.append({"model_id": m["id"], "mode_id": None, "ok": False, "error": f"list_modes: {e}"})
                continue
            variants = [v.get("id") for v in m.get("variants") or []] or [None]
            for mode in modes:
                alts = [None]
                for i in mode.get("inputs") or []:
                    if isinstance(i, str) and "|" in i:
                        alts = i.rstrip("?").split("|")
                # варианты блока «Пример / референс»: каждая обработка (поза/глубина/контуры/как есть), размер
                choices = [None]
                for o in mode.get("options") or []:
                    if o.get("group") == "ref" and o.get("type") == "choice":
                        choices += [(o["id"], c[0]) for c in o.get("choices") or [] if c[0] != o.get("default")]
                for vid in variants:
                    for alt in alts:
                        for ch in (choices if vid == variants[0] else [None]):
                            p = {"_use": alt} if alt else {}
                            if ch:
                                p[ch[0]] = ch[1]
                            try:
                                res = await validate_prompt(S.gen, m["id"], mode["id"], p or None, vid)
                            except Exception as e:  # noqa: BLE001
                                res = {"ok": False, "error": f"{e.__class__.__name__}: {e}"}
                            results.append({"model_id": m["id"], "mode_id": mode["id"], "variant_id": vid,
                                            "input": alt + (f"/{ch[0]}={ch[1]}" if ch else "") if alt
                                            else (f"{ch[0]}={ch[1]}" if ch else None), **res})
        summary = {"total": len(results), "ok": sum(1 for x in results if x.get("ok")),
                   "failed": [f"{x['model_id']}/{x['mode_id']}/{x.get('variant_id')}" + (f"/{x['input']}" if x.get("input") else "")
                              for x in results if not x.get("ok")]}
        return ok({"summary": summary, "results": results})

    # ---------- история и файлы ----------
    @r.get("/api/history")
    async def history(request):
        lim = int(request.query.get("limit", 200))
        off = int(request.query.get("offset", 0))
        return ok(S.history.list(lim, off))

    @r.post("/api/history/delete")
    async def history_delete(request):
        b = await body(request)
        return ok(S.history.delete(b["id"], bool(b.get("files"))))

    def allowed_file(p: Path) -> bool:
        ap = os.path.normcase(str(p.resolve()))
        roots = [S.cfg.output_dir, paths.inputs_dir()]
        for root in roots:
            rr = os.path.normcase(str(Path(root).resolve()))
            if ap.startswith(rr.rstrip("\\/") + os.sep):
                return True
        return ap in S.history.output_paths()

    @r.get("/api/file")
    async def file(request):
        p = Path(request.query.get("path", ""))
        if not p.is_file() or not allowed_file(p):
            raise web.HTTPNotFound()
        return web.FileResponse(p)

    app.add_routes(r)
    app.router.add_static("/", paths.UI_DIR, show_index=False)
    app.on_startup.append(state.on_startup)
    app.on_cleanup.append(state.on_cleanup)
    return app


def _inputs(mode: dict) -> list[str]:
    res = []
    for i in mode.get("inputs") or []:
        res.append(i if isinstance(i, str) else str(i.get("id") or i.get("name") or ""))
    return res


def open_in_explorer(p: Path, select: bool = False) -> None:
    if os.name == "nt":
        if select and p.is_file():
            subprocess.Popen(["explorer", "/select,", str(p)])
        else:
            os.startfile(str(p if p.is_dir() else p.parent))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R" if select else "", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p if p.is_dir() else p.parent)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)


class ServerThread(threading.Thread):
    """aiohttp в отдельном потоке со своим циклом событий."""

    def __init__(self, state: App, host: str = "127.0.0.1", port: int = API_PORT):
        super().__init__(daemon=True, name="genstudio-api")
        self.state = state
        self.host, self.port = host, port
        self.ready = threading.Event()
        self.error: Exception | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self._runner: web.AppRunner | None = None

    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._start())
        except Exception as e:  # noqa: BLE001
            self.error = e
            self.ready.set()
            return
        self.ready.set()
        self.loop.run_forever()
        self.loop.run_until_complete(self._runner.cleanup())
        self.loop.close()

    async def _start(self):
        app = build_app(self.state)
        self._runner = web.AppRunner(app, access_log=None, shutdown_timeout=2.0)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.host, self.port)
        await site.start()

    def stop(self):
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.join(timeout=10)


def run_forever(state: App, port: int = API_PORT) -> None:
    """Запуск без окна (для отладки/тестов)."""
    web.run_app(build_app(state), host="127.0.0.1", port=port, access_log=None)
