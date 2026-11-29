"""Сквозные тесты: API GenStudio + фейковый ComfyUI (/prompt, /upload/image, /ws, /history, /view, ...).
Мастер настройки, импорт, своя модель и LoRA, прогноз, генерация с прогрессом, стоп, ошибка OOM,
проверка промптов (validate), перенос папки моделей на другой ПК, запуск движка как процесса."""
import asyncio
import json
import os
import struct
import sys
import time
from pathlib import Path

import aiohttp
from aiohttp.test_utils import TestServer

from fake_comfy import PNG_1PX, Fake
from genstudio import paths
from genstudio.config import Config
from genstudio.engine import Engine
from genstudio.comfy_client import ComfyClient
from genstudio.server import App, build_app

HERE = Path(__file__).resolve().parent


def sparse(path: Path, size: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)


def st_file(path: Path, keys, meta=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    h = {k: {"dtype": "F16", "shape": [4, 4], "data_offsets": [0, 32]} for k in keys}
    if meta:
        h["__metadata__"] = meta
    b = json.dumps(h).encode()
    path.write_bytes(struct.pack("<Q", len(b)) + b + b"\0" * (2 * 1024 * 1024))


class Ctx:
    async def __aenter__(self):
        return self

    async def start(self, env, step_delay=0.03):
        self.env = env
        self.out = env / "output"
        self.fake = Fake(self.out, env / "comfy_input", step_delay, str(paths.extra_paths_yaml()))
        self.fsrv = TestServer(self.fake.app())
        await self.fsrv.start_server()
        cfg = Config()
        cfg.set("output_dir", str(self.out))
        self.app = App(cfg, external_comfy=str(self.fsrv.make_url("")).rstrip("/"))
        self.asrv = TestServer(build_app(self.app))
        await self.asrv.start_server()
        self.base = str(self.asrv.make_url("")).rstrip("/")
        self.http = aiohttp.ClientSession()
        return self

    async def get(self, path):
        async with self.http.get(self.base + path) as r:
            j = await r.json()
            return r.status, j

    async def post(self, path, body=None):
        async with self.http.post(self.base + path, json=body or {}) as r:
            j = await r.json()
            return r.status, j

    async def api(self, path, body=None):
        st, j = await (self.post(path, body) if body is not None else self.get(path))
        assert st == 200 and j.get("ok"), (path, st, j)
        return j.get("data")

    async def close(self):
        await self.http.close()
        await self.asrv.close()
        await self.fsrv.close()

    async def __aexit__(self, *a):
        await self.close()


def wan_files(app):
    """Файлы основного варианта Wan 2.2 5B и его дополнений из каталога (реального или заглушки)."""
    mm = app.mm
    m = mm.model("wan22_ti2v_5b")
    v = m["variants"][0]
    extras = [f for e in m.get("extras") or [] for f in e.get("files") or []]
    return m, v, extras


async def wait_job(c, statuses=("done", "error", "stopped"), timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        j = await c.api("/api/job")
        if j and j["status"] in statuses:
            return j
        await asyncio.sleep(0.1)
    raise AssertionError(f"job timeout: {j}")


def test_full_flow(env):
    async def main():
        async with Ctx() as c:
            await c.start(env)
            boot = await c.api("/api/boot")
            assert boot["setup_needed"] is True
            assert boot["hardware"]["gpu"]["arch"] == "sm_75"
            st, _ = await c.get("/api/ping")
            assert st == 200
            async with c.http.get(c.base + "/") as r:
                assert r.status == 200 and "GenStudio" in await r.text()
            info = await c.api("/api/setup/info")
            cat = {m["id"]: m for m in info["catalog"]["models"]}
            w = cat["wan22_ti2v_5b"]
            assert w["default_selected"] and w["variants"][0]["verdict"]["level"] in ("ok", "offload")
            assert info["suggested_models_dir"]

            # --- уже скачанные файлы в «чужой» папке ---
            m, v, extras = wan_files(c.app)
            files = c.app.mm.files()
            old = env / "old" / "models"
            for fid in v["files"] + extras[:1]:
                f = files[fid]
                size = int(f.get("size") or float(f["size_gb"]) * 1e9)
                sparse(old / f["dir"] / Path(f["filename"]).name, size)
            st_file(env / "old" / "dl" / "style_lora.safetensors", ["lora_unet_x.lora_down.weight"], {"ss_network_module": "networks.lora"})
            st_file(env / "old" / "dl" / "civitai_wan_finetune.safetensors", ["blocks.0.self_attn.q.weight"])

            md = env / "GenStudio_Models"
            await c.api("/api/settings", {"models_dir": str(md), "output_dir": str(c.out)})
            scan = await c.api("/api/import/scan", {"paths": [str(env / "old")]})
            assert {x["file_id"] for x in scan["matched"]} == set(v["files"] + extras[:1])
            assert [x["name"] for x in scan["loras"]] == ["style_lora.safetensors"]
            unk = {x["name"]: x for x in scan["unknown"]}
            assert unk["civitai_wan_finetune.safetensors"]["guess"] == "diffusion_models"
            items = [{"path": x["path"], "kind": "catalog", "file_id": x["file_id"], "action": "attach"} for x in scan["matched"]]
            items += [{"path": scan["loras"][0]["path"], "kind": "lora", "action": "copy"},
                      {"path": unk["civitai_wan_finetune.safetensors"]["path"], "kind": "custom",
                       "base_model_id": "wan22_ti2v_5b", "name": "Civitai", "action": "attach"}]
            res = await c.api("/api/import/apply", {"items": items})
            assert not res["errors"] and res["attached"] == len(items) - 1 and len(res["jobs"]) == 1
            for _ in range(50):
                if all(j["status"] == "done" for j in c.app.imp.status()):
                    break
                await asyncio.sleep(0.05)
            assert (md / "loras" / "style_lora.safetensors").exists()
            ytxt = paths.extra_paths_yaml().read_text("utf-8")
            assert str(old / "vae") in ytxt and str(env / "old" / "dl") in ytxt

            fin = await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            assert fin["added"] == []
            boot = await c.api("/api/boot")
            assert boot["setup_needed"] is False

            inst = await c.api("/api/models/installed")
            wi = next(x for x in inst if x["id"] == "wan22_ti2v_5b")
            assert wi["custom"] and wi["custom"][0]["comfy_name"] == "civitai_wan_finetune.safetensors"
            modes = {x["id"]: x for x in wi["modes"]}
            assert "t2v" in modes and not modes["t2v"]["missing_files"]
            loras = await c.api("/api/loras")
            assert loras[0]["file"] == "style_lora.safetensors"

            # --- прогноз ---
            est = await c.api("/api/estimate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "width": 832, "height": 480,
                                               "seconds": 2, "steps": 20})
            assert est["current"]["seconds"] and len(est["table"]) == 5 and est["blocked"] is None

            # --- загрузка входного файла и генерация кадр → видео со своей моделью и LoRA ---
            fd = aiohttp.FormData()
            fd.add_field("file", PNG_1PX, filename="кадр.png", content_type="image/png")
            async with c.http.post(c.base + "/api/upload", data=fd) as r:
                up = (await r.json())["data"]
            assert up["kind"] == "image" and up["token"].endswith(".png")
            async with c.http.get(c.base + up["url"]) as r:
                assert r.status == 200
            params = {"prompt": "закат над морем", "negative": "", "width": 832, "height": 480, "seconds": 2,
                      "steps": 5, "cfg": 5, "seed": 123, "loras": [{"file": "style_lora.safetensors", "strength": 0.7}],
                      "model_file": "civitai_wan_finetune.safetensors"}
            job = await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "i2v", "params": params,
                                                "files": {"start_image": up["token"]}})
            seen_steps = set()
            end = time.time() + 30
            while time.time() < end:
                j = await c.api("/api/job")
                if j["status"] == "sampling":
                    seen_steps.add(j["step"])
                if j["status"] in ("done", "error"):
                    break
                await asyncio.sleep(0.02)
            assert j["status"] == "done", j
            assert len(seen_steps) >= 2, seen_steps
            out = Path(j["outputs"][0]["path"])
            assert out.exists() and out.suffix == ".mp4" and j["outputs"][0]["kind"] == "video"
            prompt = c.fake.prompts[-1]
            dump = json.dumps(prompt, ensure_ascii=False)
            assert "civitai_wan_finetune.safetensors" in dump and "style_lora.safetensors" in dump
            assert any(f.name.startswith("gs_") for f in (env / "comfy_input").iterdir())  # файл передан движку
            hist = await c.api("/api/history")
            assert hist[0]["id"] == j["history_id"] and hist[0]["params"]["seed"] == 123 and hist[0]["exists"]
            assert hist[0]["files"]["start_image"] == up["token"]
            async with c.http.get(c.base + "/api/file", params={"path": str(out)}) as r:
                assert r.status == 200
            async with c.http.get(c.base + "/api/file", params={"path": str(paths.config_path())}) as r:
                assert r.status == 404  # чужие файлы не отдаются
            calib = c.app.gen.calibration()
            assert calib, "калибровка должна обновиться после генерации"

            # --- фото (t2i): png ---
            await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2i",
                                          "params": {"prompt": "портрет", "width": 832, "height": 480, "photo": True, "steps": 3, "seed": -1}, "files": {}})
            j = await wait_job(c)
            assert j["status"] == "done" and j["outputs"][0]["kind"] == "image"

            # --- стоп ---
            c.fake.step_delay = 0.3
            await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v",
                                          "params": {"prompt": "долго", "width": 832, "height": 480, "seconds": 1, "steps": 40, "seed": 1}, "files": {}})
            await wait_job(c, ("sampling",))
            st, j2 = await c.post("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "params": {"prompt": "в очереди", "seconds": 1, "steps": 2}})
            assert st == 200 and j2["data"]["queued"] and j2["data"]["position"] == 1  # вторая — в очередь, не параллельно
            st3, j3 = await c.post("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "params": {"prompt": "третья", "seconds": 1, "steps": 2}})
            assert j3["data"]["position"] == 2
            # карточки «Задачи»: у текущей работы и у ожидающих есть промпт/модель/seed
            cur = c.app.gen.job.as_dict()
            assert cur["meta"]["prompt"] == "долго" and cur["meta"]["seed"] == 1 and cur["meta"]["model_name"]
            assert [x["prompt"] for x in c.app.gen.queue_view()] == ["в очереди", "третья"]
            q = (await c.api("/api/state"))["queue"] if "queue" in (await c.api("/api/state")) else c.app.gen.queue_view()
            assert [x["prompt"] for x in q] == ["в очереди", "третья"]
            await c.api("/api/queue/remove", {"id": q[1]["id"]})  # убрать третью
            assert len(c.app.gen.queue) == 1
            await c.api("/api/stop", {})
            j = await wait_job(c)
            assert j["status"] == "stopped"
            # после остановки текущей очередь продолжается сама
            ok = False
            for _ in range(100):
                await asyncio.sleep(0.1)
                jj = await c.api("/api/job")
                if jj and jj["status"] == "done" and jj.get("prompt", jj.get("params", {}).get("prompt") if isinstance(jj.get("params"), dict) else None) in (None, "в очереди"):
                    ok = not c.app.gen.queue
                    if ok:
                        break
            assert ok, (jj, c.app.gen.queue_view())
            c.fake.step_delay = 0.03

            # --- ошибка нехватки памяти ---
            await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v",
                                          "params": {"prompt": "OOM", "width": 832, "height": 480, "seconds": 1, "steps": 2, "seed": 1}, "files": {}})
            j = await wait_job(c)
            assert j["status"] == "error" and "видеопамяти" in j["error"]

            # --- режим, которому не хватает дополнительных файлов ---
            need_extra = [x for x in modes.values() if x.get("missing_files")]
            if need_extra:
                mode = need_extra[0]
                st, r = await c.post("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": mode["id"],
                                                       "params": {"prompt": "x", "seconds": 1, "steps": 2}, "files": {}})
                if st == 200:
                    j = await wait_job(c)
                    assert j["status"] == "error" and "Скачайте" in j["error"] or "файл" in j["error"].lower()

            # --- проверка промптов движком (CI) ---
            st, vr = await c.post("/api/validate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v"})
            assert st == 200 and vr["ok"] is True, vr
            va = await c.api("/api/validate_all")
            assert va["summary"]["total"] >= 3
            assert any((x.get("input") or "").endswith("control_preprocess=pose") for x in va["results"]), \
                "validate_all должен проверять варианты обработки примера"

            # --- «Пример / референс»: инструменты и предпросмотр карты ---
            dm = modes["depth"]
            assert dm["reference"]["kind"] == "control" and dm["reference"]["preview"]
            pre = next(o for o in dm["options"] if o["id"] == "control_preprocess")
            assert pre["group"] == "ref" and {c_[0] for c_ in pre["choices"]} == {"pose", "depth", "canny", "none"}
            assert set(pre["choice_missing"]) == {"pose", "depth"} and pre["choice_missing"]["pose"]["mb"] > 1000
            st, r = await c.post("/api/preprocess", {"kind": "pose", "files": {"control_image": up["token"]}})
            assert st == 500 and "sdpose" in r["error"].lower(), r   # инструмент не скачан
            pv = await c.api("/api/preprocess", {"kind": "canny", "model_id": "wan22_ti2v_5b", "seconds": 1,
                                                 "files": {"control_image": up["token"]}})
            assert pv["kind"] == "image" and pv["token"].startswith("map_")
            async with c.http.get(c.base + pv["url"]) as r:
                assert r.status == 200
            pp = c.fake.prompts[-1]
            assert any(n["class_type"] == "Canny" for n in pp.values())
            assert not any(n["class_type"] in ("KSampler", "UNETLoader") for n in pp.values())
            est_ref = await c.api("/api/estimate", {"model_id": "wan22_ti2v_5b", "mode_id": "depth", "width": 832,
                                                    "height": 480, "seconds": 2, "steps": 20, "preprocess": "pose"})
            est_no = await c.api("/api/estimate", {"model_id": "wan22_ti2v_5b", "mode_id": "depth", "width": 832,
                                                   "height": 480, "seconds": 2, "steps": 20})
            assert est_ref["current"]["seconds"] > est_no["current"]["seconds"]

            # --- удаление: подключённые чужие файлы только отключаются ---
            r = await c.api("/api/models/delete", {"model_id": "wan22_ti2v_5b", "variant_id": v["id"]})
            assert set(r["detached"]) == set(v["files"]) and r["removed"] == []
            assert (old / "vae").exists() and any((old / "vae").iterdir())

            # --- закрытие окна/выход: SSE отдаёт состояние ---
            async with c.http.get(c.base + "/api/events") as r:
                line = await asyncio.wait_for(r.content.readline(), 5)
                assert line.startswith(b"data: ")
    asyncio.run(main())


def test_portable_library(env, monkeypatch):
    """Папка GenStudio_Models с другого ПК подхватывается мгновенно (по genstudio_library.json)."""
    async def main():
        async with Ctx() as c:
            await c.start(env)
            m, v, _ = wan_files(c.app)
            files = c.app.mm.files()
            md = env / "ext_drive" / "GenStudio_Models"
            for fid in v["files"]:
                f = files[fid]
                sparse(md / f["dir"] / Path(f["filename"]).name, int(float(f["size_gb"]) * 1e9))
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            assert (md / "genstudio_library.json").exists()
            lib = json.loads((md / "genstudio_library.json").read_text("utf-8"))
            assert set(lib["files"]) >= set(v["files"])
        # «другой компьютер»: новая папка данных, железо другое
        appdata2 = env / "appdata2"
        appdata2.mkdir()
        monkeypatch.setenv("GENSTUDIO_APPDATA", str(appdata2))
        from genstudio import hardware
        hardware._cache.clear()
        async with Ctx() as c2:
            await c2.start(env)
            boot = await c2.api("/api/boot")
            assert boot["setup_needed"] is True
            info = await c2.api("/api/setup/info")
            r = await c2.api("/api/setup/adopt", {"path": str(md)})
            assert r["had_library"] and r["files"] >= len(v["files"])
            cat = await c2.api("/api/catalog")
            wm = next(x for x in cat["models"] if x["id"] == "wan22_ti2v_5b")
            assert wm["installed_variant"]
    asyncio.run(main())


def test_blocked_on_weak_machine(env, monkeypatch):
    weak = env / "weak.json"
    weak.write_text(json.dumps({"gpus": [], "ram_gb": 8, "cpu_info": {"cores": 2, "threads": 4, "arm64": False, "os": "Windows"}}))
    monkeypatch.setenv("GENSTUDIO_FAKE_HW", str(weak))

    async def main():
        async with Ctx() as c:
            await c.start(env)
            m, v, _ = wan_files(c.app)
            files = c.app.mm.files()
            md = env / "M"
            for fid in v["files"]:
                f = files[fid]
                sparse(md / f["dir"] / Path(f["filename"]).name, int(float(f["size_gb"]) * 1e9))
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            est = await c.api("/api/estimate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "width": 832, "height": 480, "seconds": 1, "steps": 4})
            assert est["blocked"]
            st, r = await c.post("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v", "params": {"prompt": "x", "seconds": 1, "steps": 4}})
            assert st == 400 and not r["ok"]
            cat = await c.api("/api/catalog")
            assert all(vv["verdict"]["level"] == "no" for mm in cat["models"] for vv in mm["variants"])
    asyncio.run(main())


def test_engine_process_launch(env, monkeypatch):
    """Движок запускается как процесс по раскладке <install>/engine/{python_embeded,ComfyUI},
    с аргументами из engine.json, отвечает на /system_stats и останавливается."""
    eng = env / "install" / "engine"
    (eng / "python_embeded").mkdir(parents=True)
    os.symlink(sys.executable, eng / "python_embeded" / "python")
    (eng / "ComfyUI").mkdir()
    (eng / "ComfyUI" / "main.py").write_text((HERE / "fake_comfy.py").read_text("utf-8"), "utf-8")
    (env / "appdata" / "engine.json").write_text(json.dumps({"flavor": "cpu", "engine_dir": str(eng),
                                                             "extra_args": ["--cpu"], "env": {"GS_TEST_ENV": "1"}}))
    cfg = Config()
    cfg.set("output_dir", str(env / "out"))
    cfg.set("engine_port", 18188)
    e = Engine(cfg)
    assert e.available()
    cmd = e.command()
    assert cmd[0].endswith("python") and "--extra-model-paths-config" in cmd and cmd.count("--cpu") == 1
    assert "--output-directory" in cmd and str(env / "out") in cmd

    async def main():
        assert e.start()
        cl = ComfyClient(e.url)
        try:
            st = await cl.wait_ready(30, proc_alive=lambda: e.proc.poll() is None)
            assert "system" in st
        finally:
            await cl.close()
            e.stop()
        assert e.proc is None and e.status == "stopped"
    asyncio.run(main())
    assert (paths.logs_dir() / "engine.log").exists()


def test_download_order_and_pending(env):
    """Сначала качается модель, которой осталось меньше; /api/models/pending показывает докачиваемые."""
    async def main():
        async with Ctx() as c:
            await c.start(env)
            md = env / "models_order"
            c.app.dl.pause()  # не качаем по-настоящему — проверяем очередь
            cat = await c.api("/api/catalog")
            big = next(x for x in cat["models"] if x["id"] == "wan22_14b")
            small = next(x for x in cat["models"] if x["id"] == "flux2_klein_4b")
            r = await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": [
                {"model_id": big["id"], "variant_id": big["variants"][0]["id"], "extras": []},
                {"model_id": small["id"], "variant_id": small["variants"][0]["id"], "extras": []}]})
            order = c.app.dl.order
            small_files = set(c.app.mm.variant_files(small["id"], small["variants"][0]["id"]))
            first_big = next(i for i, f in enumerate(order) if f not in small_files)
            assert all(order.index(f) < first_big for f in small_files if f in order), order
            p = await c.api("/api/models/pending")
            ids = [m["id"] for m in p["models"]]
            assert small["id"] in ids and big["id"] in ids
            for f in list(c.app.dl.order):
                c.app.dl.cancel(f)
    asyncio.run(main())
