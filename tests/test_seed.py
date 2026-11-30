"""Случайный seed сквозь всю цепочку: UI шлёт -1 → jobs.py выбирает новое число на каждую задачу → оно же
стоит в RandomNoise (SamplerCustomAdvanced, FLUX.2 klein) и в истории/«Параметрах»; явный seed доходит как есть."""
import asyncio

from test_e2e import Ctx, sparse, wait_job


def test_random_seed_reaches_klein_sampler(env):

    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "GenStudio_Models"
            m = c.app.mm.model("flux2_klein_4b")
            files = c.app.mm.files()
            for fid in {fid for v in m["variants"] for fid in v["files"]}:
                f = files[fid]
                sparse(md / f["dir"] / f["filename"].split("/")[-1], int(f.get("size") or float(f["size_gb"]) * 1e9))
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            seeds = []
            for steps in (4, 4, 6):
                await c.api("/api/generate", {"model_id": "flux2_klein_4b", "mode_id": "t2i", "params": {
                    "prompt": "лиса в снегу", "width": 1024, "height": 1024, "photo": True, "steps": steps, "seed": -1}})
                j = await wait_job(c)
                assert j["status"] == "done", j
                g = c.fake.prompts[-1]
                noise = [n["inputs"]["noise_seed"] for n in g.values() if n["class_type"] == "RandomNoise"]
                assert len(noise) == 1 and any(n["class_type"] == "SamplerCustomAdvanced" for n in g.values())
                h = (await c.api("/api/history"))[0]["params"]
                assert h["seed"] == noise[0] and j["meta"]["seed"] == noise[0]      # «Параметры» = сэмплер
                sched = next(n for n in g.values() if n["class_type"] == "Flux2Scheduler")["inputs"]
                assert sched["steps"] == steps
                seeds.append(noise[0])
            assert len(set(seeds)) == 3, seeds                                       # каждый раз новый
            await c.api("/api/generate", {"model_id": "flux2_klein_4b", "mode_id": "t2i", "params": {
                "prompt": "лиса", "width": 1024, "height": 1024, "photo": True, "steps": 4, "seed": 777}})
            await wait_job(c)
            g = c.fake.prompts[-1]
            assert [n["inputs"]["noise_seed"] for n in g.values() if n["class_type"] == "RandomNoise"] == [777]
    asyncio.run(main())
