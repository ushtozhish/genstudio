"""«Вшить LoRA в модель» и «Докачать нужную модель»: API GenStudio + фейковый ComfyUI (ModelSave пишет файл)."""
import asyncio
import json
from pathlib import Path

from test_e2e import Ctx, sparse, st_file, wait_job


def _put_variant(app, md: Path, model_id: str, variant_id: str, extras=()):
    files = app.mm.files()
    v = app.mm.variant(model_id, variant_id)
    fids = list(v["files"]) + [f for e in app.mm.model(model_id).get("extras") or [] if e["id"] in extras
                               for f in e["files"]]
    for fid in fids:
        f = files[fid]
        sparse(md / f["dir"] / Path(f["filename"]).name, int(float(f.get("size_gb") or 1) * 1e9))
    return fids


def _lora(md: Path, name: str, for_model: str | None, title: str):
    p = md / "loras" / "civitai" / name
    st_file(p, ["lora_unet_x.lora_down.weight"])
    if for_model is not None:
        Path(str(p) + ".civitai.json").write_text(json.dumps(
            {"source": "civitai", "for_model": for_model, "name": title, "base": "x", "trained_words": ["tw"]},
            ensure_ascii=False), "utf-8")
    return f"civitai/{name}"


def test_bake_flow(env, monkeypatch):
    monkeypatch.setenv("GENSTUDIO_CI", "1")
    from genstudio import bake as bake_mod
    monkeypatch.setattr(bake_mod.hardware, "free_space_gb", lambda p: 900.0)

    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "GenStudio_Models"
            _put_variant(c.app, md, "wan22_ti2v_5b", "fp16")
            _put_variant(c.app, md, "wan22_14b", "fp8")
            l_wan = _lora(md, "wan_film.safetensors", "wan22_ti2v_5b", "Film Look")
            l_qwen = _lora(md, "qwen_style.safetensors", "qwen_image", "Qwen Style")
            l_unk = _lora(md, "mystery.safetensors", None, "")
            l_14 = _lora(md, "wan14_motion.safetensors", "wan22_14b", "Motion 14B")
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})

            # --- варианты для вшивания
            opts = await c.api("/api/bake/options")
            om = {m["id"]: m for m in opts["models"]}
            assert om["wan22_ti2v_5b"]["supported"] and om["wan22_14b"]["lora_target"]
            parts = {p["id"]: p for p in om["wan22_ti2v_5b"]["variants"][0]["parts"]}
            assert parts["main"]["installed"] and not parts["fun_control"]["installed"]

            # --- LoRA: для какой модели, докачка базовой модели
            loras = {x["file"]: x for x in await c.api("/api/loras")}
            assert loras[l_wan]["for_model_installed"] is True
            q = loras[l_qwen]
            assert q["for_model_installed"] is False and q["for_model_name"]
            dl = q["for_model_download"]
            hw = c.app.hw()
            assert dl["variant_id"] == c.app.mm.best_variant(c.app.mm.model("qwen_image"), hw)
            assert dl["need_gb"] > 1
            assert "for_model" not in loras[l_unk] or not loras[l_unk].get("for_model")

            # --- план: предупреждения и прогноз
            plan = await c.api("/api/bake/plan", {"model_id": "wan22_ti2v_5b", "variant_id": "fp16",
                                                  "loras": [{"file": l_wan, "strength": 0.8},
                                                            {"file": l_qwen, "strength": 0.5}]})
            assert plan["blocked"] is None and plan["slots"] == ["main"]
            assert plan["est_seconds"] > 30 and plan["size_gb"] > 5
            assert any("Qwen" in w or "qwen" in w.lower() for w in plan["warnings"]), plan["warnings"]
            assert plan["modes"] == ["t2v", "t2i", "i2v"]
            p8 = await c.api("/api/bake/plan", {"model_id": "wan22_14b", "variant_id": "fp8", "part_id": "t2v",
                                                "loras": [{"file": l_14, "strength": 1, "target": "low"}]})
            assert p8["slots"] == ["low"] and any("FP8" in w for w in p8["warnings"]), p8
            st, j = await c.post("/api/bake/plan", {"model_id": "ltx23", "loras": [{"file": l_wan}]})
            assert j["data"]["blocked"]

            # --- вшивание Wan 5B
            job = await c.api("/api/bake/start", {"model_id": "wan22_ti2v_5b", "variant_id": "fp16",
                                                  "loras": [{"file": l_wan, "strength": 0.8}], "name": "Мой фильм: v1"})
            assert job["kind"] == "bake"
            j = await wait_job(c)
            assert j["status"] == "done", j
            dest = md / "diffusion_models" / "genstudio_merged" / "Мой фильм_ v1.safetensors"
            assert dest.exists(), list((md / "diffusion_models").rglob("*"))
            side = json.loads((dest.parent / (dest.name + ".bake.json")).read_text("utf-8"))
            assert side["loras"][0]["strength"] == 0.8 and side["base_model_id"] == "wan22_ti2v_5b"
            assert not list((c.out / "GenStudio_bake").glob("*")), "временный файл в папке вывода не убран"
            g = c.fake.prompts[-1]
            unet = next(n for n in g.values() if n["class_type"] == "UNETLoader")
            assert unet["inputs"]["weight_dtype"] == "default"
            assert any(n["class_type"] == "LoraLoaderModelOnly" and n["inputs"]["strength_model"] == 0.8 for n in g.values())
            assert any(n["class_type"] == "ModelSave" for n in g.values())

            inst = await c.api("/api/models/installed")
            wi = next(x for x in inst if x["id"] == "wan22_ti2v_5b")
            cm = next(x for x in wi["custom"] if x["id"] == j["extra"]["custom_id"])
            assert cm["comfy_name"].replace("\\", "/") == "genstudio_merged/" + dest.name
            assert cm["modes"] == ["t2v", "t2i", "i2v"] and cm["baked"]["loras"][0]["file"] == l_wan

            # --- генерация своими весами
            gj = await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v",
                                               "params": {"prompt": "x", "seconds": 1, "steps": 2, "custom_id": cm["id"]}})
            await wait_job(c)
            g = c.fake.prompts[-1]
            assert next(n for n in g.values() if n["class_type"] == "UNETLoader")["inputs"]["unet_name"] == cm["comfy_name"]
            st, r = await c.post("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "flf",
                                                   "params": {"prompt": "x", "custom_id": cm["id"]}})
            assert st == 400 and "только для режимов" in r["error"]

            # --- Wan 14B: LoRA только в low noise → high остаётся файлом каталога
            await c.api("/api/bake/start", {"model_id": "wan22_14b", "variant_id": "fp8", "part_id": "i2v",
                                            "loras": [{"file": l_14, "strength": 0.7, "target": "low"}]})
            j2 = await wait_job(c)
            assert j2["status"] == "done", j2
            rec = c.app.mm.custom_model(j2["extra"]["custom_id"])
            assert rec["path"] == c.app.cfg.get("installed")["wan22_i2v_high_14b_fp8"]["path"]
            assert rec["path_low"].endswith("_low.safetensors") and Path(rec["path_low"]).exists()
            assert rec["modes"] == ["i2v", "flf"]
            cp = c.app.mm.custom_params("wan22_14b", rec["id"])
            assert cp["model_file_low"].replace("\\", "/").startswith("genstudio_merged/") and cp["variant"] == "fp8"

            # --- в очереди после генерации: bake не идёт параллельно
            await c.api("/api/generate", {"model_id": "wan22_ti2v_5b", "mode_id": "t2v",
                                          "params": {"prompt": "x", "seconds": 1, "steps": 6}})
            q = await c.api("/api/bake/start", {"model_id": "wan22_ti2v_5b",
                                                "loras": [{"file": l_wan, "strength": 1.0}], "name": "очередь"})
            assert q["queued"] and q["position"] == 1
            for _ in range(200):
                jj = await c.api("/api/job")
                if jj["kind"] == "bake" and jj["status"] == "done":
                    break
                await asyncio.sleep(0.1)
            assert jj["kind"] == "bake" and jj["status"] == "done", jj

            # --- удаление своих весов вместе с файлом
            r = await c.api("/api/custom_models/remove", {"id": cm["id"], "delete_files": True})
            assert r["deleted"] and not dest.exists()
            r = await c.api("/api/custom_models/remove", {"id": rec["id"], "delete_files": True})
            assert Path(rec["path"]).exists(), "файл каталога удалять нельзя"
            assert not Path(rec["path_low"]).exists()

            # --- «Скачать модель для LoRA»
            r = await c.api("/api/models/download_base", {"model_id": "qwen_image"})
            assert r["variant_id"] == dl["variant_id"]
            assert set(c.app.mm.variant_files("qwen_image", dl["variant_id"])) <= set(c.app.dl.order)
            assert (c.app.cfg.get("selected_variants") or {}).get("qwen_image") == dl["variant_id"]
            for f in list(c.app.dl.order):
                c.app.dl.cancel(f)
    asyncio.run(main())


def test_bake_blocks_gguf_and_space(env, monkeypatch):
    monkeypatch.setenv("GENSTUDIO_CI", "1")
    from genstudio import bake as bake_mod
    from genstudio import workflows as wf

    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "M"
            _put_variant(c.app, md, "wan22_ti2v_5b", "fp16")
            l = _lora(md, "a.safetensors", "wan22_ti2v_5b", "A")
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            monkeypatch.setattr(bake_mod.hardware, "free_space_gb", lambda p: 3.0)
            plan = await c.api("/api/bake/plan", {"model_id": "wan22_ti2v_5b", "loras": [{"file": l}]})
            assert plan["blocked"] and "места" in plan["blocked"]
            st, r = await c.post("/api/bake/start", {"model_id": "wan22_ti2v_5b", "loras": [{"file": l}]})
            assert st == 400
            # GGUF: точность определяется по имени файла
            assert wf._precision_of("wan2.2_ti2v_5B_Q8_0.gguf") == "gguf"
            monkeypatch.setattr(bake_mod.hardware, "free_space_gb", lambda p: 900.0)
            orig = wf._bake_parts_raw
            monkeypatch.setattr(wf, "_precision_of", lambda n: "gguf")
            plan = await c.api("/api/bake/plan", {"model_id": "wan22_ti2v_5b", "loras": [{"file": l}]})
            assert plan["blocked"] and "GGUF" in plan["blocked"]
            assert orig
    asyncio.run(main())
