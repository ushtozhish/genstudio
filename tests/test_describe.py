"""«Промпт с референса (JSON)»: схема по выбранным разделам, разбор/ремонт ответа, текст из /history,
склейка шардов в загрузчике, вердикты/выбор варианта, сквозной сценарий через фейковый ComfyUI."""
import asyncio
import json
import os
import struct
import time
from pathlib import Path

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from fake_comfy import PNG_1PX
from genstudio import describe as D
from genstudio import estimator as E
from genstudio import workflows as W
from genstudio.comfy_client import parse_binary_text
from genstudio.config import Config
from genstudio.downloader import Downloader, merge_safetensors
from genstudio.models import ModelManager
from test_e2e import Ctx

QWEN_KEYS = ["model.language_model.layers.0.linear_attn.A_log", "model.language_model.layers.0.input_layernorm.weight",
             "model.language_model.embed_tokens.weight", "model.visual.patch_embed.proj.weight",
             "model.visual.merger.linear_fc2.weight"]


# ---------------------------------------------------------------- схема и системный промпт
def test_sections_and_schema_subset():
    keys = [s["key"] for s in D.SECTIONS]
    assert len(keys) == len(set(keys)) and len(keys) >= 35
    groups = {g["id"] for g in D.GROUPS}
    assert all(s["group"] in groups for s in D.SECTIONS)
    must = {"lighting", "framing", "environment", "pose", "wardrobe", "color_palette", "color_grading",
            "facial_expression", "hair", "hairstyle", "subject"}
    assert must <= set(D.default_sections())
    assert {"negative", "prompt_text", "makeup", "motion"}.isdisjoint(D.default_sections())
    # подмножество: только выбранные + обязательный «Объект / сюжет», порядок схемы, неизвестные ключи отброшены
    sel = D.normalize_sections(["color_grading", "lighting", "bogus"])
    assert sel == ["subject", "lighting", "color_grading"]
    sch = D.schema_for(sel)
    assert list(sch) == sel and isinstance(sch["lighting"], dict)
    assert {"key", "fill", "rim", "direction", "quality", "ratio", "color_temperature_k"} <= set(sch["lighting"])
    assert {"contrast_curve", "black_level", "highlight_rolloff", "shadows_tint", "midtones_tint",
            "highlights_tint", "film_emulation", "grain"} <= set(sch["color_grading"])
    sp = D.system_prompt(sel, "brief")
    assert "no others: subject, lighting, color_grading." in sp
    assert '"wardrobe"' not in sp and '"pose"' not in sp      # невыбранные разделы в промпт не попадают
    assert "ONLY one valid JSON object" in sp and "English" in sp
    assert "Do not refuse" in sp and "nudity" in sp            # описание без цензуры и смягчений
    assert "BRIEF" in sp and "DETAILED" in D.system_prompt(sel, "detailed")
    assert "PREVIOUS ANSWER WAS NOT VALID JSON" in D.system_prompt(sel, "brief", strict=True)
    assert D.max_tokens(sel, "detailed") > D.max_tokens(sel, "brief")
    assert D.max_tokens(D.SECTION_KEYS, "detailed") <= 4096
    assert "по-русски" not in D.user_prompt("тёплый свет") and "тёплый свет" in D.user_prompt("тёплый свет")
    assert D.normalize_sections([]) == ["subject"]


# ---------------------------------------------------------------- разбор и ремонт JSON
def test_parse_and_repair():
    obj, how = D.parse_json('{"subject": {"summary": "a"}}')
    assert obj == {"subject": {"summary": "a"}} and how == "ok"
    obj, how = D.parse_json('Sure! Here it is:\n```json\n{"lighting": {"key": "softbox"}, }\n```\nHope it helps')
    assert obj == {"lighting": {"key": "softbox"}}
    obj, _ = D.parse_json('<think>\nhmm {not json}\n</think>\n{"a": 1, "b": [1, 2,],}')
    assert obj == {"a": 1, "b": [1, 2]}
    # ответ обрезан по max_length — закрываем строку и скобки
    obj, how = D.parse_json('{"subject": {"summary": "woman in red"}, "lighting": {"key": "large soft')
    assert how == "repaired" and obj["subject"]["summary"] == "woman in red" and obj["lighting"]["key"] == "large soft"
    obj, _ = D.parse_json('{"a": {"b": "x"}, "c": ')
    assert obj == {"a": {"b": "x"}}
    obj, _ = D.parse_json('{"q": "she said \\"hi\\" {not a brace}"}')
    assert obj == {"q": 'she said "hi" {not a brace}'}
    assert D.parse_json("no json here")[0] is None
    assert D.parse_json("[1, 2, 3]")[0] is None
    # фильтр разделов: лишние ключи модели выбрасываются, регистр ключей прощается
    got = D.filter_sections({"Lighting": {"key": "k"}, "subject": "s", "extra": 1, "pose": "p"}, ["lighting"])
    assert got == {"subject": "s", "Lighting" if False else "lighting": {"key": "k"}}
    assert list(got) == ["subject", "lighting"]
    assert json.loads(D.pretty(got)) == got and "\n  " in D.pretty(got)


def test_text_from_history_and_binary_text():
    # формат PreviewAny: {"ui": {"text": (value,)}} → outputs[node] = {"text": [value]}
    h = {"outputs": {"5": {"text": ['{"a": 1}']}, "9": {"images": []}}}
    assert D.text_from_history(h, "5") == '{"a": 1}'
    assert D.text_from_history(h) == '{"a": 1}'
    assert D.text_from_history({"outputs": {}}) is None
    node = b"7"
    msg = (3).to_bytes(4, "big") + len(node).to_bytes(4, "big") + node + "привет {".encode()
    ev = parse_binary_text(msg)
    assert ev == {"type": "_text", "data": {"node": "7", "text": "привет {"}}
    assert parse_binary_text((1).to_bytes(4, "big") + b"\x00" * 8) is None   # превью картинки — пропуск


def test_check_keys(tmp_path):
    assert D.check_keys(set(QWEN_KEYS)) == ""
    assert "визуальной" in D.check_keys({k for k in QWEN_KEYS if not k.startswith("model.visual.")})
    assert "Qwen3.5" in D.check_keys({"model.layers.0.self_attn.q_proj.weight"})


# ---------------------------------------------------------------- склейка шардов
def _st_bytes(tensors: dict, meta=None) -> bytes:
    h, data, off = {}, b"", 0
    for k, raw in tensors.items():
        h[k] = {"dtype": "U8", "shape": [len(raw)], "data_offsets": [off, off + len(raw)]}
        data += raw
        off += len(raw)
    if meta:
        h["__metadata__"] = meta
    hb = json.dumps(h).encode()
    return struct.pack("<Q", len(hb)) + hb + data


def _read_st(path: Path) -> dict:
    b = path.read_bytes()
    n = struct.unpack("<Q", b[:8])[0]
    h = json.loads(b[8:8 + n])
    base = 8 + n
    return {k: b[base + v["data_offsets"][0]: base + v["data_offsets"][1]] for k, v in h.items() if k != "__metadata__"}


def test_merge_safetensors(tmp_path):
    t1 = {QWEN_KEYS[0]: os.urandom(100), QWEN_KEYS[1]: os.urandom(7)}
    t2 = {QWEN_KEYS[3]: os.urandom(33), "mtp.fc.weight": os.urandom(5)}
    a, b = tmp_path / "a.safetensors", tmp_path / "b.safetensors"
    a.write_bytes(_st_bytes(t1, {"format": "pt"}))
    b.write_bytes(_st_bytes(t2))
    out = tmp_path / "m.safetensors"
    merge_safetensors([a, b], out)
    assert _read_st(out) == {**t1, **t2}
    n = struct.unpack("<Q", out.read_bytes()[:8])[0]
    assert n % 8 == 0 and set(D.header_keys(out)) == set(t1) | set(t2)
    b.write_bytes(_st_bytes({QWEN_KEYS[0]: b"x"}))   # дубликат ключа — ошибка, а не тихая порча
    try:
        merge_safetensors([a, b], out)
        raise AssertionError("ожидалась ошибка")
    except ValueError:
        pass


def test_download_parts_merge(env):
    """Модель из двух шардов: HEAD каждого, обрыв второго с докачкой Range, склейка в один файл, установка."""
    parts = [_st_bytes({QWEN_KEYS[0]: os.urandom(700_000), QWEN_KEYS[1]: os.urandom(300_001)}),
             _st_bytes({QWEN_KEYS[3]: os.urandom(900_000), QWEN_KEYS[4]: os.urandom(123)})]
    gets = []

    async def main():
        app = web.Application()

        def handler(i):
            async def h(req):
                data = parts[i]
                if req.method == "HEAD":
                    return web.Response(headers={"Content-Length": str(len(data)), "ETag": f'"etag{i}"'})
                rng = req.headers.get("Range")
                gets.append((i, rng))
                start = int(rng.split("=")[1].split("-")[0]) if rng else 0
                body = data[start:]
                resp = web.StreamResponse(status=206 if rng else 200, headers={"Content-Length": str(len(body))})
                await resp.prepare(req)
                if i == 1 and not rng:
                    await resp.write(body[:len(body) // 2])
                    req.transport.close()
                    return resp
                await resp.write(body)
                await resp.write_eof()
                return resp
            return h
        for i in (0, 1):
            app.router.add_route("*", f"/r/resolve/main/model-0000{i + 1}-of-00002.safetensors", handler(i))
        srv = TestServer(app)
        await srv.start_server()
        base = str(srv.make_url("")).rstrip("/")
        cfg = Config()
        cfg.set("models_dir", str(env / "models"))
        mm = ModelManager(cfg)
        urls = [f"{base}/r/resolve/main/model-0000{i}-of-00002.safetensors" for i in (1, 2)]
        mm._catalog = {"version": 1, "updated": "2026-11-29",
                       "files": {"q": {"url": urls[0], "parts": urls, "dir": "text_encoders",
                                       "filename": "merged_q.safetensors", "size_gb": sum(map(len, parts)) / 1e9}},
                       "models": [{"id": "m", "name": "M", "kind": "describe", "variants": [{"id": "v", "files": ["q"]}]}]}
        mm.ensure_dirs()
        dl = Downloader(cfg, mm)
        await dl.start()
        try:
            dl.add(["q"])
            end = time.time() + 30
            while time.time() < end and dl.items["q"].status not in ("done", "error"):
                await asyncio.sleep(0.05)
            it = dl.items["q"]
            assert it.status == "done", it.error
            dest = env / "models" / "text_encoders" / "merged_q.safetensors"
            want = {**_read_st_bytes(parts[0]), **_read_st_bytes(parts[1])}
            assert _read_st(dest) == want
            assert not list(dest.parent.glob("*.shard*")) and not dest.with_name(dest.name + ".part").exists()
            assert (1, None) in gets and any(i == 1 and r for i, r in gets)     # второй шард докачан Range
            rec = cfg.get("installed")["q"]
            assert rec["etag"] == "etag0" and mm.variant_installed("m", "v")
        finally:
            await dl.stop()
            await srv.close()
    asyncio.run(main())


def _read_st_bytes(b: bytes) -> dict:
    n = struct.unpack("<Q", b[:8])[0]
    h = json.loads(b[8:8 + n])
    return {k: b[8 + n + v["data_offsets"][0]: 8 + n + v["data_offsets"][1]] for k, v in h.items()}


# ---------------------------------------------------------------- каталог и вердикты
def test_catalog_describe_model():
    cat = W.load_catalog()
    m = next(x for x in cat["models"] if x["id"] == W.DESCRIBE_MODEL)
    assert m["kind"] == "describe" and m["modes"] == [] and W.list_modes(m["id"]) == []
    ids = [v["id"] for v in m["variants"]]
    assert {"2b_free", "4b_free", "9b_free", "2b", "4b", "9b"} == set(ids)
    free = [v for v in m["variants"] if v.get("uncensored")]
    assert {v["id"] for v in free} == {"2b_free", "4b_free", "9b_free"} and all("без цензуры" in v["title"] for v in free)
    f4 = cat["files"]["qwen35_4b_abliterated"]
    assert len(f4["parts"]) == 2 and f4["url"] == f4["parts"][0] and f4["filename"].endswith(".safetensors")
    assert len(cat["files"]["qwen35_9b_abliterated"]["parts"]) == 4
    assert "parts" not in cat["files"]["qwen35_2b_abliterated"]
    assert all(cat["files"][f]["dir"] == "text_encoders" for v in m["variants"] for f in v["files"])
    assert all("huggingface.co/huihui-ai/" in u for u in f4["parts"])
    hw_2080 = dict(gpu_name="NVIDIA GeForce RTX 2080 SUPER", vram_gb=8, ram_gb=32, arch="sm_75", vendor="nvidia")
    assert E.pick_describe_variant(m, hw_2080)[0] == "2b_free"
    assert E.pick_describe_variant(m, dict(cpu_only=True, ram_gb=16, cpu_cores=6))[0] == "2b_free"
    assert E.pick_describe_variant(m, dict(gpu_name="NVIDIA GeForce RTX 3060", vram_gb=12, ram_gb=32, arch="sm_86",
                                           vendor="nvidia"))[0] == "4b_free"
    assert E.pick_describe_variant(m, dict(gpu_name="NVIDIA GeForce RTX 4090", vram_gb=24, ram_gb=64, arch="sm_89",
                                           vendor="nvidia"))[0] == "9b_free"
    v4 = next(v for v in m["variants"] if v["id"] == "4b_free")
    r = E.describe_estimate(v4, hw_2080, 1500)
    assert r["fits"] == "offload" and r["seconds"] > 60
    r = E.describe_estimate(v4, dict(cpu_only=True, ram_gb=8, cpu_cores=4))
    assert r["fits"] == "no"


# ---------------------------------------------------------------- сквозной сценарий
def _put_qwen(app, md: Path, fid: str, keys=QWEN_KEYS):
    f = app.mm.files()[fid]
    p = md / f["dir"] / Path(f["filename"]).name
    p.parent.mkdir(parents=True, exist_ok=True)
    hb = json.dumps({k: {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]} for k in keys}).encode()
    with open(p, "wb") as fh:
        fh.write(struct.pack("<Q", len(hb)) + hb)
        fh.truncate(int(float(f["size_gb"]) * 1e9))
    return p


async def _wait(c, jid, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        j = await c.api("/api/job")
        if j and j["id"] == jid and j["status"] in ("done", "error", "stopped"):
            return j
        await asyncio.sleep(0.05)
    raise AssertionError("describe timeout")


def test_describe_e2e(env, monkeypatch):
    monkeypatch.setenv("GENSTUDIO_CI", "1")

    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "GenStudio_Models"
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            info = await c.api("/api/describe/info")
            assert info["installed"] is False and info["download"]["variant_id"] == "2b_free"   # 2080 Super 8 ГБ
            assert info["download"]["need_gb"] > 4 and len(info["groups"]) == 6
            assert {s["key"] for s in info["sections"] if s["on"]} == set(info["selected"])
            st, j = await c.post("/api/describe/start", {"image": "nope.png"})
            assert st != 200 and not j["ok"]
            # модель не в генерации: в «Создать» её нет
            assert all(m["id"] != D.MODEL_ID for m in await c.api("/api/models/installed"))

            _put_qwen(c.app, md, "qwen35_2b_abliterated")
            await c.api("/api/models/rescan", {})
            info = await c.api("/api/describe/info")
            assert info["installed"] and info["variant"] == "2b_free", info
            assert all(m["id"] != D.MODEL_ID for m in await c.api("/api/models/installed"))

            fd = aiohttp.FormData()
            fd.add_field("file", PNG_1PX, filename="референс.png", content_type="image/png")
            async with c.http.post(c.base + "/api/upload", data=fd) as r:
                up = (await r.json())["data"]
            sel = ["lighting", "color_grading", "hair"]
            job = await c.api("/api/describe/start", {"image": up["token"], "detail": "brief", "sections": sel,
                                                      "notes": "обрати внимание на свет", "name": "референс.png"})
            assert job["kind"] == "describe" and job["meta"]["mode_title"].startswith("Промпт с референса")
            seen_partial = False
            end = time.time() + 30
            while time.time() < end:
                j = await c.api("/api/job")
                if j["extra"].get("partial"):
                    seen_partial = True
                if j["status"] in ("done", "error"):
                    break
                await asyncio.sleep(0.02)
            assert j["status"] == "done", j
            assert seen_partial          # потоковый текст модели виден во время работы
            res = j["extra"]["result"]
            obj = json.loads(res["json"])
            assert list(obj) == ["subject", "hair", "lighting", "color_grading"]      # порядок схемы, лишний ключ выброшен
            assert res["ok"] and res["attempts"] == 1 and res["detail"] == "brief"
            p = c.fake.prompts[-1]
            kinds = {n["class_type"] for n in p.values()}
            assert {"LoadImage", "ImageScaleToTotalPixels", "CLIPLoader", "TextGenerateV2", "PreviewAny"} <= kinds
            tg = next(n for n in p.values() if n["class_type"] == "TextGenerateV2")
            assert "обрати внимание на свет" in tg["inputs"]["prompt"] and '"wardrobe"' not in tg["inputs"]["system_prompt"]
            assert next(n for n in p.values() if n["class_type"] == "CLIPLoader")["inputs"]["clip_name"] \
                == "huihui_qwen3.5_2b_abliterated_bf16.safetensors"
            assert (await c.api(f"/api/describe/result?id={j['id']}"))["json"] == res["json"]
            info = await c.api("/api/describe/info")
            assert info["selected"] == ["subject", "hair", "lighting", "color_grading"] and info["detail"] == "brief"

            # --- сохранение .json рядом с результатами
            sv = await c.api("/api/describe/save", {"text": res["json"], "name": "референс.png"})
            sp = Path(sv["path"])
            assert sp.exists() and sp.parent == c.out / D.OUT_SUBDIR and json.loads(sp.read_text("utf-8")) == obj

            # --- первый ответ не JSON → автоматический повтор со строгой инструкцией
            job = await c.api("/api/describe/start", {"image": up["token"], "sections": sel, "notes": "FAKE_BAD_JSON"})
            j = await _wait(c, job["id"])
            assert j["status"] == "done" and j["extra"]["result"]["attempts"] == 2 and j["extra"]["result"]["ok"]
            assert "PREVIOUS ANSWER WAS NOT VALID JSON" in json.dumps(c.fake.prompts[-1])
            # --- дважды не JSON → текст как есть с пояснением
            job = await c.api("/api/describe/start", {"image": up["token"], "sections": sel, "notes": "FAKE_NEVER_JSON"})
            j = await _wait(c, job["id"])
            r2 = j["extra"]["result"]
            assert j["status"] == "done" and not r2["ok"] and r2["json"] is None and "will not use JSON" in r2["raw"]
            assert r2["note"]

            # --- «Описать» картинку из «Задач»: путь к результату генерации, очередь с генерацией
            pic = c.out / "GenStudio" / "gen_00001_.png"
            pic.parent.mkdir(parents=True, exist_ok=True)
            pic.write_bytes(PNG_1PX)
            from genstudio import paths
            hist_entry = c.app.history.add({"model_id": "x", "mode_id": "t2i", "params": {}, "files": {},
                                            "outputs": [{"path": str(pic), "name": pic.name, "kind": "image"}]})
            assert hist_entry
            job = await c.api("/api/describe/start", {"path": str(pic), "sections": sel})
            j = await _wait(c, job["id"])
            assert j["status"] == "done" and (paths.inputs_dir() / j["extra"]["image"]).exists()
            st, jj = await c.post("/api/describe/start", {"path": str(env / "secret.png")})
            assert st != 200

            # --- в очереди с генерацией: никогда не параллельно
            c.fake.step_delay = 0.1
            fd = aiohttp.FormData()
            fd.add_field("file", PNG_1PX, filename="r2.png", content_type="image/png")
            c.app.gen.queue = []
            from genstudio.jobs import JobState
            busy = JobState({"model_id": "x", "mode_id": "y", "params": {}})
            busy.status = "sampling"
            c.app.gen.job = busy
            q = await c.api("/api/describe/start", {"image": up["token"], "sections": sel})
            assert q["queued"] and c.app.gen.queue[0]["req"]["kind"] == "describe"
            busy.status = "done"
            c.app.gen.kick()
            j = await c.api("/api/job")
            assert j["kind"] == "describe"
            j = await _wait(c, j["id"])
            assert j["status"] == "done"

            # --- веса без визуальной части — понятная ошибка до запуска
            _put_qwen(c.app, md, "qwen35_2b_abliterated", keys=QWEN_KEYS[:3])
            job = await c.api("/api/describe/start", {"image": up["token"], "sections": sel})
            j = await _wait(c, job["id"])
            assert j["status"] == "error" and "визуальной части" in j["error"]
    asyncio.run(main())


# ---------------------------------------------------------------- «Правка дизайн-скрипта словами»
def test_deep_diff_and_summary():
    old = {"subject": {"summary": "woman"}, "wardrobe": {"garments": [{"item": "dress", "color": "red"}]},
           "color_palette": {"dominant_colors": [{"name": "red", "hex": "#C0392B"}, {"name": "beige", "hex": "#E8D9C0"}]},
           "prompt_text": "a woman in a red dress"}
    new = json.loads(json.dumps(old))
    new["wardrobe"]["garments"][0]["color"] = "black"
    new["color_palette"]["dominant_colors"][0] = {"name": "black", "hex": "#111111"}
    new["prompt_text"] = "a woman in a black dress"
    d = D.deep_diff(old, new)
    assert [x["path"] for x in d] == ["wardrobe.garments[0].color", "color_palette.dominant_colors[0].name",
                                      "color_palette.dominant_colors[0].hex", "prompt_text"]
    assert d[0] == {"path": "wardrobe.garments[0].color", "kind": "changed", "old": "red", "new": "black"}
    s = D.diff_summary(old, new)
    assert not s["drastic"] and s["total_leaves"] == 8 and s["ratio"] == 0.5
    # добавленный элемент списка / удалённый ключ
    new2 = json.loads(json.dumps(old))
    new2["color_palette"]["dominant_colors"].append({"name": "gold", "hex": "#D4AF37"})
    del new2["subject"]["summary"]
    kinds = {x["path"]: x["kind"] for x in D.deep_diff(old, new2)}
    assert kinds["color_palette.dominant_colors[2].name"] == "added" and kinds["subject.summary"] == "removed"
    # подозрительная правка: добавлен раздел или изменено больше половины значений
    assert D.diff_summary(old, {**old, "extra": {"a": 1}})["drastic"]
    assert D.diff_summary(old, {k: "x" for k in old})["drastic"]
    assert D.deep_diff(old, old) == []


def test_edit_prompt_builder():
    cur = D.pretty({"subject": {"summary": "woman"}, "hair": {"color": "brown"}})
    sp = D.edit_system_prompt(["subject", "hair"])
    assert "same top-level keys in the same order: subject, hair." in sp
    assert "dependent field" in sp and "verbatim" in sp and "Do not refuse" in sp and "ONLY the complete" in sp
    assert "PREVIOUS ANSWER WAS NOT VALID JSON" in D.edit_system_prompt(["subject"], strict=True)
    up = D.edit_user_prompt(cur, "волосы — чёрные")
    assert up.startswith("CURRENT JSON:\n{") and "EDIT INSTRUCTION:\nволосы — чёрные" in up
    assert D.approx_tokens(cur) > 5
    assert D.json_error('{"a": 1}') == "" and "строка 2" in D.json_error('{\n"a": }') and "объект" in D.json_error("[1]")


def test_describe_edit_e2e(env, monkeypatch):
    monkeypatch.setenv("GENSTUDIO_CI", "1")

    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "GenStudio_Models"
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            _put_qwen(c.app, md, "qwen35_2b_abliterated")
            await c.api("/api/models/rescan", {})
            fd = aiohttp.FormData()
            fd.add_field("file", PNG_1PX, filename="ref.png", content_type="image/png")
            async with c.http.post(c.base + "/api/upload", data=fd) as r:
                up = (await r.json())["data"]
            sel = ["lighting", "hair", "wardrobe"]
            job = await c.api("/api/describe/start", {"image": up["token"], "sections": sel})
            j = await _wait(c, job["id"])
            res = j["extra"]["result"]
            rid = res["id"]
            assert rid == j["id"] and res["current"] == 0 and res["versions"][0]["label"] == "с фото"
            assert res["edit_estimate"]["seconds"] > 0 and res["edit_estimate"]["prompt_tokens"] > 100

            # --- правка словами (по-русски): только текст, без картинки
            job = await c.api("/api/describe/edit", {"id": rid, "instruction": "волосы — чёрные"})
            assert job["kind"] == "describe_edit" and job["meta"]["mode_title"] == "Правка дизайн-скрипта"
            j = await _wait(c, job["id"])
            assert j["status"] == "done", j
            p = c.fake.prompts[-1]
            kinds = {n["class_type"] for n in p.values()}
            assert "LoadImage" not in kinds and "TextGenerateV2" in kinds and "PreviewAny" in kinds
            tg = next(n for n in p.values() if n["class_type"] == "TextGenerateV2")["inputs"]
            assert "images.image1" not in tg and tg["prompt"].startswith("CURRENT JSON:")
            res = j["extra"]["result"]
            assert res["current"] == 1 and len(res["versions"]) == 2
            v2 = res["versions"][1]
            assert v2["label"] == "волосы — чёрные" and v2["kind"] == "edit" and not v2["pending"]
            assert set(v2["changed"]) == {"subject.summary", "hair.summary"}
            assert json.loads(res["json"])["hair"]["summary"] == "jet black hair"
            assert j["extra"]["edit"]["changed"] == v2["changed"]
            # карточка правки в «Задачах» открывает ту же цепочку
            assert (await c.api(f"/api/describe/result?id={j['id']}"))["id"] == rid

            # --- подозрительная правка → «Оставить» / «Отменить»
            job = await c.api("/api/describe/edit", {"id": rid, "instruction": "FAKE_DRASTIC"})
            j = await _wait(c, job["id"])
            r3 = j["extra"]["result"]
            assert r3["versions"][2]["pending"] and r3["versions"][2]["diff"]["added_sections"] == ["extra_section"]
            r = await c.api("/api/describe/version", {"id": rid, "op": "discard"})
            assert len(r["versions"]) == 2 and r["current"] == 1

            # --- отменить / вернуть / перейти
            r = await c.api("/api/describe/version", {"id": rid, "op": "undo"})
            assert r["current"] == 0 and r["json"] == r["versions"][0]["json"]
            r = await c.api("/api/describe/version", {"id": rid, "op": "redo"})
            assert r["current"] == 1
            r = await c.api("/api/describe/version", {"id": rid, "op": "goto", "index": 0})
            assert r["current"] == 0

            # --- ручная правка: ошибка с местом, затем верная — новая версия «вручную» (обрезает «Вернуть»)
            st, bad = await c.post("/api/describe/version", {"id": rid, "op": "manual", "text": '{\n "subject": }'})
            assert st != 200 and "строка 2" in bad["error"]
            obj = json.loads(r["json"])
            obj["lighting"]["summary"] = "golden hour backlight"
            r = await c.api("/api/describe/version", {"id": rid, "op": "manual", "text": json.dumps(obj)})
            assert len(r["versions"]) == 2 and r["current"] == 1
            assert r["versions"][1]["label"] == "вручную" and r["versions"][1]["changed"] == ["lighting.summary"]
            st, _ = await c.post("/api/describe/version", {"id": rid, "op": "goto", "index": 7})
            assert st != 200

            # --- ответ не JSON дважды → правка не применяется, версия прежняя
            job = await c.api("/api/describe/edit", {"id": rid, "instruction": "FAKE_NEVER_JSON"})
            j = await _wait(c, job["id"])
            assert j["status"] == "done" and not j["extra"]["edit"]["ok"]
            assert len((await c.api(f"/api/describe/result?id={rid}"))["versions"]) == 2

            # --- цепочка переживает перезапуск приложения
            from genstudio.describe import Describer
            d2 = Describer(c.app.cfg, c.app.mm, c.app.hw)
            assert len(d2.get(rid)["versions"]) == 2 and d2.get(job["id"])["id"] == rid
            st, _ = await c.post("/api/describe/edit", {"id": rid, "instruction": " "})
            assert st != 200
    asyncio.run(main())


def test_section_fragment_helpers():
    f = D.section_fragment("hair", {"color": "black", "length": "long"})
    assert f.startswith('"hair": {') and f.endswith("}") and '\n  "color": "black"' in f
    assert D.parse_fragment("hair", f) == ({"color": "black", "length": "long"}, "")
    assert D.parse_fragment("hair", '{"color": "red"}') == ({"color": "red"}, "")           # только значение
    v, e = D.parse_fragment("hair", '"hair": {\n  "color": \n}')
    assert v is None and e.startswith("строка 3")
    assert "один пункт" in D.parse_fragment("hair", '"pose": {"a": 1}')[1]
    assert list(D.order_sections({"color_grading": 1, "subject": 2, "zzz": 3, "hair": 4})) == \
        ["subject", "hair", "color_grading", "zzz"]
    sp = D.edit_system_prompt(["subject", "hair"], section="hair")
    assert 'SCOPE: the instruction is about the section "hair" only' in sp
    assert "SECTION TO EDIT: hair" in D.edit_user_prompt("{}", "чёрные", "hair")
    assert "Russian" in D.gloss_system_prompt() and D.gloss_user_prompt("{}").startswith("TRANSLATE SECTIONS:")


def test_section_rows_e2e(env, monkeypatch):
    monkeypatch.setenv("GENSTUDIO_CI", "1")

    async def main():
        async with Ctx() as c:
            await c.start(env)
            c.app.dl.pause()
            md = env / "GenStudio_Models"
            await c.api("/api/setup/finish", {"models_dir": str(md), "output_dir": str(c.out), "downloads": []})
            _put_qwen(c.app, md, "qwen35_2b_abliterated")
            await c.api("/api/models/rescan", {})
            fd = aiohttp.FormData()
            fd.add_field("file", PNG_1PX, filename="ref.png", content_type="image/png")
            async with c.http.post(c.base + "/api/upload", data=fd) as r:
                up = (await r.json())["data"]
            job = await c.api("/api/describe/start", {"image": up["token"],
                                                      "sections": ["color_grading", "hair", "wardrobe", "lighting"]})
            res = (await _wait(c, job["id"]))["extra"]["result"]
            rid = res["id"]
            assert list(json.loads(res["json"])) == ["subject", "hair", "wardrobe", "lighting", "color_grading"]

            # --- ручная правка пункта: проверка (200 + error), ошибка, верная → «вручную: Волосы»
            chk = await c.api("/api/describe/version", {"id": rid, "op": "check_section", "key": "hair",
                                                        "text": '"hair": {\n "summary": \n}'})
            assert chk["error"].startswith("JSON с ошибкой — строка 3, столбец 1")
            assert (await c.api("/api/describe/version", {"id": rid, "op": "check_section", "key": "hair",
                                                          "text": '"hair": {"summary": "x"}'}))["error"] == ""
            st, bad = await c.post("/api/describe/version", {"id": rid, "op": "manual_section", "key": "hair",
                                                             "text": '"hair": {'})
            assert st != 200
            r = await c.api("/api/describe/version", {"id": rid, "op": "manual_section", "key": "hair",
                                                      "text": '"hair": {"summary": "platinum bob"}'})
            v = r["versions"][r["current"]]
            assert v["label"] == "вручную: Волосы" and v["sections_changed"] == ["hair"] and v["scope"] == "hair"

            # --- ИИ правит один пункт + зависимый пункт
            job = await c.api("/api/describe/edit", {"id": rid, "section": "wardrobe", "instruction": "платье чёрное FAKE_DEP"})
            assert job["meta"]["prompt"].startswith("Правка «Одежда модели»")
            j = await _wait(c, job["id"])
            assert j["extra"]["section"] == "wardrobe"
            tg = next(n for n in c.fake.prompts[-1].values() if n["class_type"] == "TextGenerateV2")["inputs"]
            assert "SECTION TO EDIT: wardrobe" in tg["prompt"] and 'section "wardrobe" only' in tg["system_prompt"]
            r = j["extra"]["result"]
            v = r["versions"][r["current"]]
            assert v["label"].startswith("Одежда модели: ") and v["scope"] == "wardrobe"
            assert v["dependent"] == ["color_grading"] and set(v["sections_changed"]) == {"wardrobe", "color_grading"}
            assert j["extra"]["edit"]["dependent"] == ["color_grading"] and not v["pending"]

            # --- убрать пункт
            r = await c.api("/api/describe/version", {"id": rid, "op": "remove", "key": "lighting"})
            assert "lighting" not in json.loads(r["json"]) and r["versions"][r["current"]]["label"] == "убран пункт: Освещённость"

            # --- добавить пункт по исходной картинке (с изображением) → новая версия
            job = await c.api("/api/describe/add", {"id": rid, "sections": ["lighting", "pose"]})
            j = await _wait(c, job["id"])
            assert j["status"] == "done", j
            p = c.fake.prompts[-1]
            assert any(n["class_type"] == "LoadImage" for n in p.values())
            r = j["extra"]["result"]
            obj = json.loads(r["json"])
            assert list(obj) == ["subject", "pose", "hair", "wardrobe", "lighting", "color_grading"]
            assert r["versions"][r["current"]]["label"] == "добавлен пункт: Поза модели, Освещённость"
            assert obj["hair"]["summary"] == "platinum bob"        # прежние пункты не тронуты
            st, _ = await c.post("/api/describe/add", {"id": rid, "sections": ["hair"]})
            assert st != 200

            # --- «По-русски»: перевод пунктов текущей версии, кэш
            job = await c.api("/api/describe/gloss", {"id": rid})
            j = await _wait(c, job["id"])
            r = j["extra"]["result"]
            g = r["versions"][r["current"]]["gloss"]
            assert set(g) == set(obj) and g["hair"] == "по-русски: hair"
            again = await c.api("/api/describe/gloss", {"id": rid})
            assert again["cached"] and (await c.api(f"/api/describe/result?id={j['id']}"))["id"] == rid
    asyncio.run(main())
