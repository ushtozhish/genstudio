"""«Улучшить промпт»: стили под семейства моделей, системные промпты WRITE/CHECK, разбор проверки,
сквозной сценарий (идея → черновик → проверка → замена промпта → правка словами → отмена)."""
import asyncio
import json
import time

import aiohttp

from fake_comfy import PNG_1PX
from genstudio import enhance as EN
from genstudio import workflows as W
from test_describe import _put_qwen, _wait
from test_e2e import Ctx


def _style(mid, mode="t2i"):
    m = next(x for x in W.load_catalog()["models"] if x["id"] == mid)
    md = next((x for x in W.list_modes(mid) if x["id"] == mode), None)
    return EN.style_for(m, md)


def test_styles_per_family():
    assert all(m.get("prompt_style") for m in W.load_catalog()["models"] if m["kind"] in ("image", "video"))
    zt = _style("z_image_turbo")
    assert zt["family"] == "photo_nl" and not zt["negative"] and zt["max_words"] == 200
    assert _style("z_image")["negative"] and _style("qwen_image")["negative"]
    an = _style("anima")
    assert an["family"] == "anima_tags" and an["negative"]
    assert _style("sdxl")["family"] == "sdxl_tags" and _style("ideogram4")["family"] == "ideogram"
    v = _style("wan22_ti2v_5b", "t2v")
    assert v["family"] == "video" and v["is_video"] and v["max_words"] == 120
    for st in (zt, an, _style("sdxl"), v, _style("ideogram4")):
        sp = EN.write_system_prompt(st)
        assert st["model_name"] in sp and "Output ONLY the prompt text" in sp and "Never refuse" in sp
        assert sp.count("IDEA: ") >= 2 and sp.count("PROMPT: ") >= 2          # few-shot примеры своего семейства
        assert "{" not in sp.split("EXAMPLES")[0] or "{min_words}" not in sp   # подстановки выполнены
        cp = EN.check_system_prompt(st)
        assert '"fixed_prompt"' in cp and f"at most {st['max_words']} words" in cp
    assert "ignores negative prompts" in EN.write_system_prompt(zt)
    assert "separate negative prompt" in EN.write_system_prompt(_style("z_image"))
    assert "Danbooru" in EN.write_system_prompt(an) and "masterpiece, best quality" in EN.write_system_prompt(an)
    assert "(red dress:1.2)" in EN.write_system_prompt(_style("sdxl"))
    assert "camera move" in EN.write_system_prompt(v) and "motion and camera movement" in EN.check_system_prompt(v)
    assert "double quotes" in EN.write_system_prompt(_style("ideogram4"))
    assert 'Set "negative" to ""' in EN.check_system_prompt(zt)
    up = EN.write_user_prompt("девушка в красном", "A woman.", "сделай ночь", True)
    assert up.startswith("IDEA:\nдевушка в красном") and "CURRENT PROMPT:\nA woman." in up
    assert "CHANGE REQUEST" in up and "REFERENCE IMAGE: attached" in up and up.endswith("PROMPT:")


def test_clean_and_parse_check():
    assert EN.clean_prompt('Here is your prompt:\n"A red fox in snow."') == "A red fox in snow."
    assert EN.clean_prompt("<think>x</think>\n```\nPrompt: A cat.\n```") == "A cat."
    assert EN.clean_prompt("A cat on a sofa.\n\nNote: I added light.") == "A cat on a sofa."
    r = EN.parse_check('```json\n{"ok": false, "issues": ["no lens"], "fixed_prompt": "A cat, 50mm.", '
                       '"negative": ["blurry", "text"]}\n```', "A cat.")
    assert r == {"ok": False, "issues": ["no lens"], "prompt": "A cat, 50mm.", "negative": "blurry, text", "parsed": True}
    r = EN.parse_check('{"ok": true, "issues": [], "fixed_prompt": "Something else"}', "A cat.")
    assert r["prompt"] == "A cat." and r["ok"]                  # без проблем черновик не заменяется
    r = EN.parse_check("I refuse", "A cat.")
    assert r["prompt"] == "A cat." and not r["parsed"]
    r = EN.parse_check('{"issues": "too long", "fixed_prompt": "Short."}', "Long draft")
    assert r["issues"] == ["too long"] and r["prompt"] == "Short." and r["ok"] is False
    st = _style("z_image_turbo")
    lc = {x["id"]: x["ok"] for x in EN.local_checks("A cat " * 30, st)}
    assert lc == {"length": True, "no_meta": True, "english": True}
    lc = {x["id"]: x["ok"] for x in EN.local_checks("Prompt: кошка " * 150, st)}
    assert lc == {"length": False, "no_meta": False, "english": False}
    assert EN.local_checks('A sign reading "Утро"', _style("ideogram4"))[2]["ok"]   # надписи в кавычках можно


def test_enhance_e2e(env, monkeypatch):
    monkeypatch.setenv("GENSTUDIO_CI", "1")

    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "GenStudio_Models"
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            info = await c.api("/api/enhance/info?model_id=z_image&mode_id=t2i")
            assert not info["installed"] and info["download"]["variant_id"]
            st, _ = await c.post("/api/enhance/start", {"idea": "кот", "model_id": "z_image", "mode_id": "t2i"})
            assert st != 200
            _put_qwen(c.app, md, "qwen35_2b_abliterated")
            await c.api("/api/models/rescan", {})
            info = await c.api("/api/enhance/info?model_id=z_image&mode_id=t2i")
            assert info["installed"] and info["recommend"]["variant_id"] == "4b_free" and info["recommend"]["need_gb"] > 8
            assert info["style"]["family"] == "photo_nl" and info["style"]["negative"] and info["estimate"]["seconds"] > 0

            job = await c.api("/api/enhance/start", {"idea": "девушка в красном платье на крыше", "model_id": "z_image",
                                                     "mode_id": "t2i"})
            assert job["kind"] == "enhance" and job["meta"]["mode_title"].startswith("Улучшить промпт · Z-Image")
            seen = set()
            end = time.time() + 30
            while time.time() < end:
                j = await c.api("/api/job")
                seen.add(j["phase"].split("…")[0])
                if j["status"] in ("done", "error"):
                    break
                await asyncio.sleep(0.02)
            assert j["status"] == "done", j
            assert {"Пишу промпт", "Проверяю"} <= seen
            write, check = c.fake.prompts[-2], c.fake.prompts[-1]
            for p in (write, check):
                kinds = {n["class_type"] for n in p.values()}
                assert "LoadImage" not in kinds and "TextGenerateV2" in kinds
            tw = next(n for n in write.values() if n["class_type"] == "TextGenerateV2")["inputs"]
            assert "Z-Image" in tw["system_prompt"] and "девушка в красном платье" in tw["prompt"]
            res = j["extra"]["result"]
            v = res["versions"][0]
            assert v["draft"] == "A detailed photo of девушка в красном платье на крыше, shot on an 85mm lens at f/2."
            assert v["fixed"] and v["prompt"].endswith("Soft window light from the left, 5600K.")   # исправлено проверкой
            assert v["issues"] == ["lighting direction and color temperature missing"] and v["negative"] == "blurry, extra fingers"
            rid = res["id"]

            # --- правка словами → новая версия; отмена / возврат; ручная правка
            job = await c.api("/api/enhance/again", {"id": rid, "instruction": "сделай ночь"})
            j = await _wait(c, job["id"])
            res = j["extra"]["result"]
            assert res["current"] == 1 and "Changed: сделай ночь." in res["versions"][1]["prompt"]
            tw = next(n for n in c.fake.prompts[-2].values() if n["class_type"] == "TextGenerateV2")["inputs"]
            assert "CURRENT PROMPT:\nA detailed photo" in tw["prompt"]
            r = await c.api("/api/enhance/version", {"id": rid, "op": "undo"})
            assert r["current"] == 0
            r = await c.api("/api/enhance/version", {"id": rid, "op": "redo"})
            assert r["current"] == 1
            r = await c.api("/api/enhance/version", {"id": rid, "op": "manual", "text": "My own prompt."})
            assert r["current"] == 2 and r["versions"][2]["label"] == "вручную"
            job = await c.api("/api/enhance/again", {"id": rid})                      # «Ещё вариант»
            j = await _wait(c, job["id"])
            assert j["extra"]["result"]["versions"][-1]["label"] == "ещё вариант"
            assert (await c.api(f"/api/enhance/result?id={job['id']}"))["id"] == rid

            # --- без негатива (Turbo) и с картинкой; сбой проверки → черновик
            fd = aiohttp.FormData()
            fd.add_field("file", PNG_1PX, filename="ref.png", content_type="image/png")
            async with c.http.post(c.base + "/api/upload", data=fd) as rr:
                up = (await rr.json())["data"]
            job = await c.api("/api/enhance/start", {"idea": "FAKE_CHECK_BAD кот", "model_id": "z_image_turbo",
                                                     "mode_id": "t2i", "image": up["token"], "use_image": True})
            j = await _wait(c, job["id"])
            v = j["extra"]["result"]["versions"][0]
            assert not v["check_parsed"] and not v["fixed"] and v["negative"] == ""
            assert v["prompt"].endswith("Matches the reference.")
            assert any(n["class_type"] == "LoadImage" for n in c.fake.prompts[-2].values())
            # Anima: рекомендуемый негатив
            job = await c.api("/api/enhance/start", {"idea": "girl", "model_id": "anima", "mode_id": "t2i"})
            j = await _wait(c, job["id"])
            assert j["extra"]["result"]["style"]["family"] == "anima_tags"
    asyncio.run(main())
