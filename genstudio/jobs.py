"""Генерация: подготовка входов, запуск в ComfyUI, прогресс по websocket, сохранение, история, калибровка."""
from __future__ import annotations

import asyncio
import logging
import os
import random
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from . import paths
from .comfy_client import ComfyClient, ComfyError, outputs_from_history
from .config import Config
from .engine import Engine
from .history import History
from .models import ModelManager

log = logging.getLogger("genstudio.jobs")

DESCRIBE_KINDS = ("describe", "describe_edit", "describe_gloss", "enhance")
VIDEO_EXT = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v", ".gif"}


def _wf():
    from . import workflows
    return workflows


def _est():
    from . import estimator
    return estimator


class _SkipCalib(Exception):
    pass


class JobState:
    def __init__(self, req: dict, kind: str = "generate"):
        self.id = uuid.uuid4().hex[:12]
        self.req = req
        self.kind = kind
        self.status = "preparing"   # preparing|starting_engine|uploading|queued|loading|sampling|decoding|saving|done|error|stopped
        self.phase = "Подготовка…"
        self.step = 0
        self.steps = int(req.get("params", {}).get("steps") or 0)
        self.node_steps: dict[str, tuple[int, int]] = {}
        self.t_start = time.time()
        self.t_exec = None
        self.t_first = None
        self.t_last = None
        self.t_end = None
        self.estimate: float | None = None
        self.eta: float | None = None
        self.outputs: list[dict] = []
        self.error = ""
        self.prompt_id: str | None = None
        self.history_id: str | None = None
        self.stop_requested = False
        self.calib_index = 0
        self.calib_total = 0
        self.extra: dict[str, Any] = {}   # bake: name, custom_id, files

    def as_dict(self) -> dict:
        el = (self.t_end or time.time()) - self.t_start
        pct = None
        if self.status == "done":
            pct = 100.0
        elif self.eta is not None and el + self.eta > 0:
            pct = round(100 * el / (el + self.eta), 1)
        return {"id": self.id, "kind": self.kind, "status": self.status, "phase": self.phase, "step": self.step,
                "steps": self.steps, "elapsed": round(el, 1), "eta": None if self.eta is None else round(self.eta, 1),
                "estimate": self.estimate, "percent": pct, "outputs": self.outputs, "error": self.error,
                "history_id": self.history_id, "calib_index": self.calib_index, "calib_total": self.calib_total,
                "model_id": self.req.get("model_id"), "mode_id": self.req.get("mode_id"), "extra": self.extra,
                "meta": self.req.get("_meta") or {}}


class Generator:
    def __init__(self, cfg: Config, mm: ModelManager, engine: Engine, history: History,
                 hw_provider: Callable[[], dict], on_change: Callable[[], None] | None = None):
        self.cfg = cfg
        self.mm = mm
        self.engine = engine
        self.history = history
        self.hw_provider = hw_provider
        self.on_change = on_change or (lambda: None)
        self.job: JobState | None = None
        self.task: asyncio.Task | None = None
        self.client: ComfyClient | None = None
        self._engine_lock = asyncio.Lock()
        self.engine_ready = False
        # очередь следующих генераций (каждая — со своей моделью, режимом и настройками)
        self.queue: list[dict] = list(cfg.get("gen_queue") or [])
        self.baker = None   # bake.Baker — задаёт App
        self.describer = None   # describe.Describer — задаёт App
        self.enhancer = None    # enhance.Enhancer — задаёт App
        self._qseq = max([int(q.get("id", 0)) for q in self.queue] or [0])

    # ---------- калибровка по машине ----------
    def machine_key(self) -> str:
        return self.hw_provider().get("machine_id", "default")

    def calibration(self) -> dict:
        m = (self.cfg.get("machines") or {}).get(self.machine_key()) or {}
        return m.get("calibration") or {}

    def save_calibration(self, calib: dict) -> None:
        key = self.machine_key()
        def fn(d):
            m = d.setdefault("machines", {}).setdefault(key, {})
            m["calibration"] = calib
            m["last_seen"] = time.time()
        self.cfg.mutate(fn)

    # ---------- движок ----------
    async def ensure_engine(self, timeout: float = 600) -> ComfyClient:
        async with self._engine_lock:
            loop = asyncio.get_running_loop()
            if self.engine.restart_needed and self.engine.status in ("ready", "starting") and not self.engine.external_url:
                self.engine_ready = False
                await loop.run_in_executor(None, self.engine.restart)
            if self.engine.status in ("stopped", "error", "missing") and not self.engine.external_url:
                self.engine_ready = False
                ok = await loop.run_in_executor(None, self.engine.start)
                if not ok:
                    raise ComfyError(self.engine.error or "Движок не запущен")
            if self.client is None or self.client.base != self.engine.url:
                if self.client:
                    await self.client.close()
                self.client = ComfyClient(self.engine.url)
            if not self.engine_ready:
                alive = (lambda: self.engine.proc is not None and self.engine.proc.poll() is None) \
                    if not self.engine.external_url else None
                await self.client.wait_ready(timeout=timeout, proc_alive=alive)
                self.engine.mark_ready()
                self.engine_ready = True
                self.on_change()
            return self.client

    async def watch_engine(self) -> None:
        """Фоновый запуск движка и ожидание готовности."""
        try:
            await self.ensure_engine()
        except Exception as e:  # noqa: BLE001
            log.warning("движок: %s", e)
        self.on_change()

    def busy(self) -> bool:
        return bool(self.job and self.job.status not in ("done", "error", "stopped"))

    # ---------- очередь ----------
    def _save_queue(self) -> None:
        self.cfg.update({"gen_queue": self.queue})

    def enqueue(self, req: dict, meta: dict | None = None) -> dict:
        self._qseq += 1
        item = {"id": self._qseq, "req": req, "meta": meta or {}, "added": time.time()}
        self.queue.append(item)
        self._save_queue()
        self.on_change()
        return item

    def queue_op(self, op: str, qid: int | None = None) -> None:
        idx = next((i for i, q in enumerate(self.queue) if q["id"] == qid), None)
        if op == "clear":
            self.queue = []
        elif idx is not None and op == "remove":
            self.queue.pop(idx)
        elif idx is not None and op == "up" and idx > 0:
            self.queue[idx - 1], self.queue[idx] = self.queue[idx], self.queue[idx - 1]
        elif idx is not None and op == "down" and idx < len(self.queue) - 1:
            self.queue[idx + 1], self.queue[idx] = self.queue[idx], self.queue[idx + 1]
        elif idx is not None and op == "first":
            self.queue.insert(0, self.queue.pop(idx))
        self._save_queue()
        self.on_change()

    def queue_view(self) -> list[dict]:
        return [{"id": q["id"], **(q.get("meta") or {})} for q in self.queue]

    def kick(self) -> None:
        """Запустить следующую работу из очереди, если движок свободен."""
        if self.busy() or not self.queue:
            return
        item = self.queue.pop(0)
        self._save_queue()
        try:
            if (item.get("req") or {}).get("kind") == "bake":
                self.start_bake(item["req"])
            elif (item.get("req") or {}).get("kind") in DESCRIBE_KINDS:
                self.start_describe(item["req"])
            else:
                self.start(item["req"])
        except RuntimeError:
            self.queue.insert(0, item)
            self._save_queue()

    # ---------- генерация ----------
    def start(self, req: dict) -> JobState:
        if self.busy():
            raise RuntimeError("Генерация уже идёт")
        self.job = JobState(req)
        self.task = asyncio.create_task(self._run(self.job))
        self.on_change()
        return self.job

    def start_bake(self, req: dict) -> JobState:
        """«Вшить LoRA в модель» — отдельный вид работы, но через ту же очередь и тот же движок."""
        if self.busy():
            raise RuntimeError("Генерация уже идёт")
        if self.baker is None:
            raise RuntimeError("Вшивание LoRA недоступно")
        self.job = JobState({**req, "params": {}}, kind="bake")
        self.job.phase = "Проверка…"
        self.task = asyncio.create_task(self._run_bake(self.job))
        self.on_change()
        return self.job

    def start_describe(self, req: dict) -> JobState:
        """«Промпт с референса (JSON)»: Qwen3.5 VL через ту же очередь (никогда не параллельно с генерацией)."""
        if self.busy():
            raise RuntimeError("Генерация уже идёт")
        if self.describer is None:
            raise RuntimeError("Описание референса недоступно")
        kind = req.get("kind") if req.get("kind") in DESCRIBE_KINDS else "describe"
        fn = {"describe_edit": self.describer.run_edit, "describe_gloss": self.describer.run_gloss,
              "enhance": getattr(self.enhancer, "run", None)}.get(kind, self.describer.run)
        if fn is None:
            raise RuntimeError("«Улучшить промпт» недоступно")
        self.job = JobState({**req, "params": {}}, kind=kind)
        self.job.phase = "Подготовка…"
        self.task = asyncio.create_task(self._run_worker(self.job, fn, "описание референса"))
        self.on_change()
        return self.job

    async def _run_worker(self, j: JobState, fn, what: str) -> None:
        try:
            await fn(self, j)
        except asyncio.CancelledError:
            j.status, j.phase = "stopped", "Остановлено"
            j.t_end = time.time()
        except Exception as e:  # noqa: BLE001
            log.exception(what)
            j.status, j.error, j.phase = "error", humanize_error(str(e)), "Ошибка"
            j.t_end = time.time()
        if j.status not in ("done", "error", "stopped"):
            j.status, j.phase = "stopped", "Остановлено"
            j.t_end = time.time()
        self.on_change()
        await asyncio.sleep(0.3)
        self.kick()

    async def _run_bake(self, j: JobState) -> None:
        try:
            await self.baker.run(self, j)
        except asyncio.CancelledError:
            j.status, j.phase = "stopped", "Остановлено"
            j.t_end = time.time()
        except Exception as e:  # noqa: BLE001
            log.exception("вшивание LoRA")
            j.status, j.error, j.phase = "error", humanize_error(str(e)), "Ошибка"
            j.t_end = time.time()
        if j.status not in ("done", "error", "stopped"):
            j.status, j.phase = "stopped", "Остановлено"
            j.t_end = time.time()
        self.on_change()
        await asyncio.sleep(0.3)
        self.kick()

    def start_calibration(self, model_id: str, mode_id: str, width: int, height: int) -> JobState:
        if self.busy():
            raise RuntimeError("Генерация уже идёт")
        req = {"model_id": model_id, "mode_id": mode_id,
               "params": {"width": width, "height": height, "steps": 2, "prompt": "calibration", "negative": "",
                          "cfg": 1.0, "seed": 1}, "files": {}}
        self.job = JobState(req, kind="calibrate")
        self.task = asyncio.create_task(self._calibrate(self.job))
        self.on_change()
        return self.job

    async def stop(self) -> None:
        j = self.job
        if not j or not self.busy():
            return
        j.stop_requested = True
        j.phase = "Остановка…"
        if self.client and j.prompt_id:
            await self.client.delete_from_queue(j.prompt_id)
            await self.client.interrupt(j.prompt_id)
        elif self.task:
            self.task.cancel()
        self.on_change()

    async def _calibrate(self, j: JobState) -> None:
        wf = _wf()
        mid = j.req["model_id"]
        points = [1, 3]
        j.calib_total = len(points)
        try:
            for i, sec in enumerate(points):
                j.calib_index = i + 1
                req = {**j.req, "params": {**j.req["params"], "seconds": sec,
                                           "frames": wf.frames_for(mid, sec), "seed": 1 + i}}
                ok = await self._execute(j, req, record=False)
                if not ok:
                    return
                for o in j.outputs:
                    try:
                        Path(o["path"]).unlink()
                    except OSError:
                        pass
                j.outputs = []
                if i + 1 < len(points):
                    j.status, j.step = "preparing", 0
                    j.t_start, j.t_exec, j.t_first, j.t_last, j.t_end = time.time(), None, None, None, None
            j.status, j.phase = "done", "Замер скорости завершён"
            j.t_end = time.time()
        except asyncio.CancelledError:
            j.status, j.phase = "stopped", "Остановлено"
        except Exception as e:  # noqa: BLE001
            j.status, j.error, j.phase = "error", str(e), "Ошибка"
        self.on_change()
        self.kick()

    async def _run(self, j: JobState) -> None:
        try:
            await self._execute(j, j.req, record=True)
        except asyncio.CancelledError:
            j.status, j.phase = "stopped", "Остановлено"
            j.t_end = time.time()
        except Exception as e:  # noqa: BLE001
            log.exception("генерация")
            j.status, j.error, j.phase = "error", str(e), "Ошибка"
            j.t_end = time.time()
        self.on_change()
        # следующая работа из очереди (после ошибки или остановки текущей — тоже)
        await asyncio.sleep(0.3)
        self.kick()

    def shares_output_dir(self) -> bool:
        """Пишет ли движок в ту же папку результатов, что и GenStudio (свой движок — всегда: --output-directory;
        внешний — только если так сказано: GENSTUDIO_COMFY_SHARED_OUTPUT=1 или cfg comfy_shared_output)."""
        if not getattr(self.engine, "external_url", None):
            return True
        return os.environ.get("GENSTUDIO_COMFY_SHARED_OUTPUT") == "1" or bool(self.cfg.get("comfy_shared_output"))

    async def comfy_input(self, client, token: str) -> str:
        """Токен входного файла → имя для LoadImage/LoadVideo. Результат из «Задач» («out:…») движок читает прямо
        из своей папки output (аннотация « [output]») — без копирования и без загрузки; остальное — /upload/image."""
        src = paths.resolve_input(str(token), self.cfg.output_dir)
        if not src.is_file():
            raise FileNotFoundError(f"Входной файл не найден: {token}")
        rel = paths.output_rel(str(token))
        if rel is not None and self.shares_output_dir():
            return f"{rel} [output]"
        return await client.upload(src, name=f"gs_{src.name}")

    def _estimate(self, req: dict) -> float | None:
        p = req["params"]
        try:
            from .hardware import summary_for_estimator
            r = _est().estimate(req["model_id"], req["mode_id"], int(p["width"]), int(p["height"]),
                                int(p.get("frames") or 1), int(p.get("steps") or 1),
                                summary_for_estimator(self.hw_provider()), self.calibration(),
                                variant_id=p.get("variant"), cfg=p.get("cfg"), **_ref_est_opts(p, req.get("files")))
            return float(r.get("seconds")) if r and r.get("seconds") is not None else None
        except Exception:  # noqa: BLE001
            return None

    async def _execute(self, j: JobState, req: dict, record: bool) -> bool:
        wf = _wf()
        params = dict(req.get("params") or {})
        mid, mode_id = req["model_id"], req["mode_id"]
        try:
            mdef = next((m for m in wf.list_modes(mid) if m.get("id") == mode_id), {}) or {}
        except Exception:  # noqa: BLE001
            mdef = {}
        for k, v in (mdef.get("defaults") or {}).items():
            if k in ("width", "height", "steps", "cfg", "fps") and params.get(k) in (None, ""):
                params[k] = v
        params.setdefault("width", 832)
        params.setdefault("height", 480)
        # длина
        if params.get("photo") or params.get("seconds") in (0, "0", None, "") and not params.get("frames"):
            params["frames"] = 1
            params.pop("seconds", None)
        elif not params.get("frames"):
            params["frames"] = wf.frames_for(mid, float(params["seconds"]))
        seed = params.get("seed")
        if seed in (None, "", -1, "-1", "random") or params.get("random_seed"):
            params["seed"] = random.randrange(0, 2 ** 50)
        else:
            params["seed"] = int(seed)
        if isinstance(j.req.get("_meta"), dict):  # карточка «Задачи» показывает реальный seed, а не «случайный»
            j.req["_meta"]["seed"] = params["seed"]
        j.steps = int(params.get("steps") or j.steps or 0)
        if not params.get("variant"):
            vid = self.mm.installed_variant(mid)
            if vid:
                params["variant"] = vid
        req = {**req, "params": params}
        j.estimate = self._estimate(req)
        j.eta = j.estimate

        j.status, j.phase = "starting_engine", "Запуск движка…"
        self.on_change()
        client = await self.ensure_engine()

        # входные файлы
        j.status, j.phase = "uploading", "Передача файлов…"
        self.on_change()
        comfy_files: dict[str, str] = {}
        for role, token in (req.get("files") or {}).items():
            if not token:
                continue
            comfy_files[role] = await self.comfy_input(client, token)

        installed = self.mm.installed_files_map()
        try:
            prompt = wf.build_prompt(mid, mode_id, params, comfy_files, installed)
        except Exception as e:  # noqa: BLE001
            ids = getattr(e, "file_ids", None)
            if ids:
                names = [Path((self.mm.files().get(f) or {}).get("filename", f)).name for f in ids]
                raise RuntimeError("Не скачаны файлы для этого режима: " + ", ".join(names)
                                   + ". Скачайте их на вкладке «Модели».") from e
            raise

        # websocket до постановки в очередь, чтобы не пропустить события
        events: asyncio.Queue = asyncio.Queue()
        ws_task = asyncio.create_task(self._pump_ws(client, events))
        await asyncio.sleep(0.05)
        try:
            j.prompt_id = await client.queue_prompt(prompt)
            j.status, j.phase = "queued", "В очереди движка…"
            self.on_change()
            ok = await self._follow(j, client, events)
        finally:
            ws_task.cancel()
        if not ok:
            return False

        # результаты
        j.status, j.phase = "saving", "Сохранение…"
        self.on_change()
        h = await client.history(j.prompt_id) or {}
        outs = []
        out_dir = self.cfg.output_dir
        for o in outputs_from_history(h):
            local = out_dir / o["subfolder"] / o["filename"] if o["subfolder"] else out_dir / o["filename"]
            if not local.exists():
                data = await client.view(o["filename"], o["subfolder"], o["type"])
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_bytes(data)
            kind = "video" if local.suffix.lower() in VIDEO_EXT else "image"
            outs.append({"path": str(local), "name": local.name, "kind": kind})
        if not outs:
            raise ComfyError("Движок не вернул результат")
        outs.sort(key=lambda x: 0 if x["kind"] == "video" else 1)
        j.outputs = outs
        j.t_end = time.time()
        measured = self._measured(j)
        measured["cfg"] = params.get("cfg")
        # примеры/обработка добавляют работу, которой нет в базовой модели времени — калибровку не портим
        skip_calib = mode_id in ("ref", "control") or (params.get("control_preprocess") or "none") != "none"
        try:
            if skip_calib:
                raise _SkipCalib()
            from .hardware import summary_for_estimator
            calib = _est().update_calibration(self.calibration(), mid, int(params["width"]), int(params["height"]),
                                              int(params["frames"]), int(params.get("steps") or 1), measured,
                                              hw=summary_for_estimator(self.hw_provider()), cfg=params.get("cfg"))
            if isinstance(calib, dict):
                self.save_calibration(calib)
        except _SkipCalib:
            pass
        except Exception:  # noqa: BLE001
            log.exception("калибровка")
        if record:
            entry = self.history.add({
                "model_id": mid, "mode_id": mode_id, "variant": self.mm.installed_variant(mid),
                "model_name": (self.mm.model(mid) or {}).get("name", mid),
                "params": params, "files": req.get("files") or {}, "outputs": outs,
                "duration": round(j.t_end - j.t_start, 1), "measured": measured})
            j.history_id = entry["id"]
        if j.kind != "calibrate":
            j.status, j.phase = "done", "Готово"
        j.eta = 0
        self.on_change()
        return True

    async def run_preprocess(self, kind: str, files: dict, params: dict | None = None,
                             timeout: float = 3600) -> dict:
        """Только обработка примера (поза/глубина/контуры) — для кнопки «Показать карту».
        Результат переносится в папку входных файлов приложения: его можно сразу использовать как
        готовую карту («Как есть»). Возвращает {token, kind, url, name}."""
        wf = _wf()
        client = await self.ensure_engine()
        comfy_files = {}
        for role, token in (files or {}).items():
            if not token:
                continue
            comfy_files[role] = await self.comfy_input(client, token)
        try:
            prompt = wf.build_preprocess(kind, comfy_files, {**(params or {}), "nonce": uuid.uuid4().hex[:8]},
                                         self.mm.installed_files_map())
        except Exception as e:  # noqa: BLE001
            ids = getattr(e, "file_ids", None)
            if ids:
                names = [Path((self.mm.files().get(f) or {}).get("filename", f)).name for f in ids]
                raise RuntimeError("Не скачан инструмент: " + ", ".join(names)) from e
            raise
        pid = await client.queue_prompt(prompt)
        t0 = time.time()
        while True:
            await asyncio.sleep(0.7)
            h = await client.history(pid)
            st = (h or {}).get("status") or {}
            if st.get("status_str") == "error":
                raise ComfyError(humanize_error(_hist_error(h)))
            if st.get("completed"):
                break
            if time.time() - t0 > timeout:
                await client.delete_from_queue(pid)
                await client.interrupt(pid)
                raise ComfyError("Обработка примера заняла слишком долго")
        outs = outputs_from_history(h)
        if not outs:
            raise ComfyError("Движок не вернул карту")
        o = outs[0]
        out_dir = self.cfg.output_dir
        local = out_dir / o["subfolder"] / o["filename"] if o["subfolder"] else out_dir / o["filename"]
        data = local.read_bytes() if local.exists() else await client.view(o["filename"], o["subfolder"], o["type"])
        import hashlib
        token = "map_" + hashlib.sha1(data).hexdigest()[:16] + local.suffix.lower()
        dest = paths.inputs_dir() / token
        if not dest.exists():
            dest.write_bytes(data)
        try:
            if local.exists():
                local.unlink()
        except OSError:
            pass
        kind_out = "video" if local.suffix.lower() in VIDEO_EXT else "image"
        return {"token": token, "kind": kind_out, "url": f"/api/input/{token}",
                "name": {"pose": "Карта позы", "depth": "Карта глубины", "canny": "Контуры"}.get(kind, "Карта")
                        + local.suffix.lower()}

    def _measured(self, j: JobState) -> dict:
        total = (j.t_end or time.time()) - (j.t_exec or j.t_start)
        steps_done = sum(v for v, _ in j.node_steps.values()) or j.steps
        per_step = None
        if j.t_first and j.t_last and steps_done > 1:
            per_step = (j.t_last - j.t_first) / max(1, steps_done - 1)
        sampling = per_step * steps_done if per_step else None
        load = max(0.0, (j.t_first - (j.t_exec or j.t_start)) - (per_step or 0)) if j.t_first else None
        decode = max(0.0, (j.t_end or time.time()) - j.t_last) if j.t_last else None
        res = {"total": round(total, 3), "load": load, "sampling": sampling, "per_step": per_step,
               "decode": decode, "steps": steps_done,
               # ключи контракта estimator.update_calibration
               "total_s": round(total, 3), "decode_s": decode, "load_s": load}
        if sampling is not None:
            res["sampling_s"] = sampling
            res["step_s"] = per_step
        return res

    async def _pump_ws(self, client: ComfyClient, q: asyncio.Queue) -> None:
        while True:
            try:
                async for ev in client.events():
                    await q.put(ev)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                log.info("ws: %s", e)
            await q.put({"type": "_ws_closed"})
            await asyncio.sleep(1.0)

    async def _follow(self, j: JobState, client: ComfyClient, q: asyncio.Queue) -> bool:
        pid = j.prompt_id
        decode_guess = None
        last_poll = time.time()
        while True:
            try:
                ev = await asyncio.wait_for(q.get(), timeout=2.0)
            except asyncio.TimeoutError:
                ev = None
            now = time.time()
            # ETA
            if j.status in ("queued", "loading") and j.estimate:
                j.eta = max(0.0, j.estimate - (now - j.t_start))
            elif j.status == "sampling" and j.t_first and j.step:
                done = sum(v for v, _ in j.node_steps.values())
                per = (now - j.t_first) / max(1, done - 1) if done > 1 else None
                if per:
                    rem = max(0, (j.steps or done) - done)
                    if decode_guess is None:
                        decode_guess = max(2.0, (j.estimate or 0) * 0.12)
                    j.eta = rem * per + decode_guess
            elif j.status == "decoding" and j.t_last:
                dg = decode_guess if decode_guess is not None else max(2.0, (j.estimate or 0) * 0.12)
                j.eta = max(0.0, dg - (now - j.t_last))
            if ev is None or ev.get("type") == "_ws_closed" or now - last_poll > 15:
                last_poll = now
                h = await client.history(pid)
                if h and (h.get("status") or {}).get("completed") is not None:
                    st = h.get("status") or {}
                    if st.get("status_str") == "error":
                        return self._fail(j, _hist_error(h))
                    if st.get("completed"):
                        return True
                if ev is None:
                    self.on_change()
                    continue
                if ev.get("type") == "_ws_closed":
                    continue
            t = ev.get("type")
            d = ev.get("data") or {}
            if d.get("prompt_id") not in (None, pid):
                continue
            if t == "execution_start":
                j.t_exec = now
                j.status, j.phase = "loading", "Загрузка модели и подготовка…"
            elif t == "_text":
                if j.kind in DESCRIBE_KINDS:
                    j.extra["partial"] = str(d.get("text") or "")[-6000:]
                    if j.status in ("loading", "queued"):
                        j.status, j.phase = "sampling", (j.extra.get("verb") or "Модель правит описание…" if j.kind in ("describe_edit", "enhance") else "Перевожу пункты…" if j.kind == "describe_gloss"
                                                         else "Модель смотрит на картинку и пишет…")
                    if now - (j.extra.get("_t_push") or 0) < 0.4:
                        continue
                    j.extra["_t_push"] = now
            elif t == "executed" and j.kind in DESCRIBE_KINDS:
                txt = ((d.get("output") or {}).get("text") or [None])[0]
                if isinstance(txt, str):
                    j.extra["executed_text"] = txt
            elif t == "progress" and j.kind in DESCRIBE_KINDS:
                val = int(d.get("value", 0))
                if j.t_first is None:
                    j.t_first = now
                j.t_last = now
                j.step = val
                j.status = "sampling"
                j.phase = (j.extra.get("verb") or {"describe_edit": "Правлю описание…", "describe_gloss": "Перевожу на русский…"}.get(j.kind, "Пишу описание…")) + f" {val} токенов" + (f" (попытка {j.extra.get('attempt')})"
                                                            if (j.extra.get("attempt") or 1) > 1 else "")
                expect = int(j.extra.get("expect_tokens") or max(64, int((j.steps or 1500) * 0.7)))
                if val > 4 and j.t_first and now > j.t_first:
                    per = (now - j.t_first) / max(1, val)
                    j.eta = max(1.0, (max(expect, val + 20) - val) * per)
            elif t == "progress":
                node = str(d.get("node"))
                val, mx = int(d.get("value", 0)), int(d.get("max", 0))
                j.node_steps[node] = (val, mx)
                if j.t_first is None:
                    j.t_first = now
                j.t_last = now
                done = sum(v for v, _ in j.node_steps.values())
                total_max = sum(m for _, m in j.node_steps.values())
                j.steps = max(j.steps, total_max)
                j.step = done
                j.status = "sampling"
                j.phase = f"Шаг {done} из {j.steps}"
                if done >= j.steps:
                    j.status, j.phase = "decoding", "Декодирование и сборка видео…"
            elif t == "executing":
                if d.get("node") is None and d.get("prompt_id") == pid:
                    return True
                if j.status == "sampling" and j.step >= j.steps and j.steps:
                    j.status, j.phase = "decoding", "Декодирование и сборка видео…"
            elif t == "execution_success":
                return True
            elif t == "execution_error":
                return self._fail(j, d.get("exception_message") or "Ошибка движка", d)
            elif t == "execution_interrupted":
                j.status, j.phase = "stopped", "Остановлено"
                j.t_end = now
                self.on_change()
                return False
            self.on_change()

    def _fail(self, j: JobState, msg: str, d: dict | None = None) -> bool:
        if j.stop_requested:
            j.status, j.phase = "stopped", "Остановлено"
        else:
            j.status, j.phase = "error", "Ошибка"
            j.error = humanize_error(msg, d)
        j.t_end = time.time()
        self.on_change()
        return False


def _ref_est_opts(params: dict, files: dict | None) -> dict:
    """Параметры оценщика для режимов с примерами: число примеров, обработка, примеры-картинки."""
    files = files or {}
    n_refs = sum(1 for k, v in files.items() if v and k.startswith("ref_image_"))
    return {"n_refs": n_refs, "preprocess": params.get("control_preprocess") or "none",
            "control_is_image": bool(files.get("control_image")) and not files.get("control_video")}


def _hist_error(h: dict) -> str:
    for m in (h.get("status") or {}).get("messages") or []:
        if isinstance(m, list) and len(m) == 2 and m[0] == "execution_error":
            return m[1].get("exception_message") or "Ошибка движка"
    return "Ошибка движка"


def humanize_error(msg: str, d: dict | None = None) -> str:
    low = (msg or "").lower()
    if "out of memory" in low or "outofmemory" in low or "allocation on device" in low:
        return ("Не хватило видеопамяти. Уменьшите разрешение или длительность, выберите облегчённый вариант модели "
                "(fp8/GGUF) или закройте другие программы, использующие видеокарту. (" + msg.strip()[:200] + ")")
    if "no kernel image" in low or "cuda error" in low and "kernel" in low:
        return "Видеокарта не поддерживает этот формат весов. Выберите другой вариант модели. (" + msg.strip()[:200] + ")"
    node = (d or {}).get("node_type")
    return (f"{node}: " if node else "") + (msg or "Ошибка движка").strip()[:1500]


# ---------------- проверка сборки промптов движком (для CI) ----------------
def _tiny_png() -> bytes:
    import struct
    import zlib
    w = h = 64
    raw = b"".join(b"\x00" + b"".join(bytes([(x * 4) % 256, (y * 4) % 256, 128]) for x in range(w)) for y in range(h))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


VALIDATE_ROLES_VIDEO = {"control_video", "video", "ref_video"}
MODEL_LOADERS_EXTRA = {"LoadDA3Model", "LoadMoGeModel"}   # загрузчики моделей без «Loader» в имени


async def validate_prompt(gen: "Generator", model_id: str, mode_id: str, params: dict | None = None,
                          variant_id: str | None = None) -> dict:
    """Строит промпт через workflows.build_prompt и отдаёт движку только на проверку:
    POST /prompt (ComfyUI проверяет граф), затем сразу удаление из очереди и прерывание.
    В ComfyUI нет режима «только проверить», поэтому так."""
    import uuid as _uuid
    wf = _wf()
    if gen.busy():
        return {"ok": False, "error": "Идёт генерация — проверка невозможна"}
    modes = wf.list_modes(model_id)
    mode = next((m for m in modes if m.get("id") == mode_id), None)
    if not mode:
        return {"ok": False, "error": f"Нет режима {mode_id} у модели {model_id}"}
    d = dict(mode.get("defaults") or {})
    p = {"prompt": "validation", "negative": "", "width": d.get("width", 832), "height": d.get("height", 480),
         "steps": d.get("steps", 4), "cfg": d.get("cfg", 1.0), "seed": 1}
    if mode.get("is_video"):
        p["seconds"] = 1
        p["frames"] = wf.frames_for(model_id, 1)
    else:
        p["frames"] = 1
        p["photo"] = True
    p.update(params or {})
    p.pop("_use", None)
    if variant_id:
        p.setdefault("variant", variant_id)
    client = await gen.ensure_engine()
    # входные файлы-заглушки
    roles = []
    for i in mode.get("inputs") or []:
        r = i if isinstance(i, str) else (i.get("id") or i.get("name") or "")
        r = r.rstrip("?")
        alts = r.split("|")
        roles.append(next((a for a in alts if (params or {}).get("_use") == a), alts[0]))
    files = {}
    png = paths.inputs_dir() / "gs_validate.png"
    if not png.exists():
        png.write_bytes(_tiny_png())
    mp4 = paths.inputs_dir() / "gs_validate.mp4"
    if not mp4.exists():
        mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")
    for role in roles:
        if not role or role in ("prompt", "negative"):
            continue
        if role in VALIDATE_ROLES_VIDEO or role.endswith("_video"):
            files[role] = await client.upload(mp4, name="gs_validate.mp4")
        elif "image" in role:
            files[role] = await client.upload(png, name="gs_validate.png")
    installed = gen.mm.installed_files_map()
    cat_files = gen.mm.files()
    for fid, f in cat_files.items():
        installed.setdefault(fid, Path(f.get("filename", fid)).name)
    try:
        prompt = wf.build_prompt(model_id, mode_id, p, files, installed)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stage": "build_prompt", "error": f"{e.__class__.__name__}: {e}"}
    pid = str(_uuid.uuid4())
    body = {"prompt": prompt, "client_id": client.client_id, "prompt_id": pid}
    async with client.session.post(f"{client.base}/prompt", json=body) as r:
        status = r.status
        try:
            res = await r.json(content_type=None)
        except Exception:  # noqa: BLE001
            res = {"error": await r.text()}
    if status == 200 and "prompt_id" in res:
        await client.delete_from_queue(pid)
        await client.interrupt(pid)
        await asyncio.sleep(0.3)
        await client.interrupt(pid)
    node_errors = res.get("node_errors") or {}
    missing, structural = [], {}
    for nid, ne in node_errors.items():
        errs = ne.get("errors") or []
        ct = prompt.get(nid, {}).get("class_type", "")
        if errs and all(e.get("type") == "value_not_in_list" and ("Loader" in ct or ct in MODEL_LOADERS_EXTRA)
                        for e in errs):
            missing.append({"node": nid, "class_type": ne.get("class_type"),
                            "details": [e.get("details") for e in errs]})
        else:
            structural[nid] = ne
    ok = status == 200 or (not structural and bool(missing))
    return {"ok": ok and not structural, "accepted": status == 200, "status": status,
            "missing_model_files": missing, "node_errors": structural,
            "error": None if status == 200 else res.get("error"), "nodes": len(prompt)}
