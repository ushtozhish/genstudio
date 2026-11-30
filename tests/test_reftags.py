"""Метки примеров «@imageN»: замена под модель/режим, перенумерация, защита при переводе, «Улучшить промпт»,
сквозной сценарий: 2 примера → метки → генерация → в графе «image 1 / image 2»."""
import asyncio
import json

from genstudio import enhance as EN
from genstudio import prompt_tr as P
from genstudio import reftags as R
from genstudio import workflows as W

CAT = {m["id"]: m for m in json.load(open(W.__file__.replace("workflows.py", "catalog.json"), encoding="utf-8"))["models"]}


def mode(mid, md):
    return next(x for x in W.list_modes(mid) if x["id"] == md)


def test_rewrite_per_model():
    p = "the woman from @image1 wearing the jacket from @image2"
    two = {"ref_image_1": "a.png", "ref_image_2": "b.png"}
    for mid in ("flux2_dev", "flux2_klein_4b", "flux2_klein_9b"):
        assert R.rewrite(p, CAT[mid], mode(mid, "ref"), two) == "the woman from image 1 wearing the jacket from image 2"
    # пустой слот — метка убирается
    assert R.rewrite(p, CAT["flux2_klein_4b"], mode("flux2_klein_4b", "ref"), {"ref_image_1": "a"}) == \
        "the woman from image 1 wearing the jacket from"
    # Krea 2 style reference: метки убираются, пробелы/запятые аккуратно
    assert R.rewrite("a fox in the snow, in the style of @image1.", CAT["krea2_turbo"], mode("krea2_turbo", "ref")) == \
        "a fox in the snow, in the style of."
    assert R.rewrite("@image1 slowly comes alive", CAT["wan22_ti2v_5b"], mode("wan22_ti2v_5b", "i2v")) == \
        "the first frame slowly comes alive"
    assert R.rewrite("from @image1 to @image2", CAT["wan22_14b"], mode("wan22_14b", "flf")) == \
        "from the first frame to the last frame"
    assert R.rewrite("pose like @image1", CAT["z_image_turbo"], mode("z_image_turbo", "control")) == \
        "pose like the reference image"
    assert R.rewrite("pose like @image1, neon", CAT["sdxl"], mode("sdxl", "t2i")) == "pose like, neon"
    assert R.rewrite("no tags  here", CAT["sdxl"], mode("sdxl", "t2i")) == "no tags  here"   # без меток — как есть
    # у каждой модели/режима с ref_tag в каталоге — формат покрывает все слоты
    for mid, m in CAT.items():
        for md_id, fmt in (m.get("ref_tag") or {}).items():
            sl = R.slots(mode(mid, md_id))
            assert sl, (mid, md_id)
            if isinstance(fmt, list):
                assert len(fmt) == len(sl), (mid, md_id)


def test_renumber():
    t = "a @image1 b @image2 c (@image3), @image3"
    assert R.renumber(t, {1: None, 2: 1, 3: 2}) == "a b @image1 c (@image2), @image2"
    assert R.renumber("swap @image1 and @image2", {1: 2, 2: 1}) == "swap @image2 and @image1"
    assert R.renumber("@image1, cat", {1: None}) == "cat"


def test_translation_keeps_tags():
    seen = []

    def b(ts):
        seen.extend(ts)
        return [t.replace("женщина с", "the woman from").replace("в куртке с", "in the jacket from") for t in ts]
    r = P.translate_doc("женщина с @image1 в куртке с @image2", "ru-en", b)
    assert r["text"] == "the woman from @image1 in the jacket from @image2"
    assert all("@image" not in t for t in seen)                     # модель меток не видит (заглушки)
    back = P.translate_doc(r["text"], "en-ru", lambda ts: ts, r["pairs"])
    assert back["text"] == "женщина с @image1 в куртке с @image2"


def test_enhancer_keeps_tags():
    style = {"family": "photo_nl", "model_name": "FLUX.2 klein", "negative": False, "min_words": 10, "max_words": 200,
             "is_video": False, "ref_tags": ["@image1", "@image2"]}
    assert "@image1, @image2" in EN.write_system_prompt(style) and "VERBATIM" in EN.write_system_prompt(style)
    assert "ref_tags" in EN.check_system_prompt(style)
    ok = {c["id"]: c["ok"] for c in EN.local_checks("the woman from @image1 in the jacket from @image2, soft light", style)}
    bad = {c["id"]: c["ok"] for c in EN.local_checks("the woman in the jacket, soft light", style)}
    assert ok["ref_tags"] and not bad["ref_tags"]


def test_e2e_two_refs_tags_in_graph(env):
    from test_e2e import Ctx, sparse, wait_job, PNG_1PX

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
            toks = []
            import aiohttp
            for name in ("girl.png", "jacket.png"):
                fd = aiohttp.FormData(); fd.add_field("file", PNG_1PX + name.encode(), filename=name)
                async with c.http.post(c.base + "/api/upload", data=fd) as r:
                    toks.append((await r.json())["data"]["token"])
            raw = "the girl from @image1 wearing the jacket from @image2, studio light"
            params = {"prompt": raw, "width": 1024, "height": 1024, "photo": True, "steps": 4, "seed": 1}
            fin = await c.api("/api/prompt/final", {"model_id": "flux2_klein_4b", "mode_id": "ref", "params": params,
                                                    "files": {"ref_image_1": toks[0], "ref_image_2": toks[1]}})
            assert fin["prompt"] == "the girl from image 1 wearing the jacket from image 2, studio light"
            await c.api("/api/generate", {"model_id": "flux2_klein_4b", "mode_id": "ref", "params": params,
                                          "files": {"ref_image_1": toks[0], "ref_image_2": toks[1]}})
            j = await wait_job(c)
            assert j["status"] == "done", j
            g = c.fake.prompts[-1]
            texts = [n["inputs"]["text"] for n in g.values() if n["class_type"] == "CLIPTextEncode"]
            assert fin["prompt"] in texts, texts
            assert sum(1 for n in g.values() if n["class_type"] == "ReferenceLatent") >= 2
            h = (await c.api("/api/history"))[0]["params"]
            assert h["prompt_user"] == raw and h["prompt"] == fin["prompt"]      # в истории — и то и другое
            assert j["meta"]["prompt"] == raw
    asyncio.run(main())
