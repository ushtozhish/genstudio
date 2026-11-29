"""Фейковый ComfyUI для тестов GenStudio: /prompt, /upload/image, /ws, /history, /view, /system_stats,
/object_info, /interrupt, /queue, /free. Можно запускать как ComfyUI/main.py (принимает те же аргументы)."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

from aiohttp import WSMsgType, web

PNG_1PX = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c4944415408d763f8cfc0f00f0003010100c9fe92ef0000000049454e44ae426082")


class Fake:
    def __init__(self, out_dir: Path, in_dir: Path, step_delay: float = 0.05, extra_yaml: str | None = None):
        self.out_dir, self.in_dir = out_dir, in_dir
        self.step_delay = step_delay
        self.extra_yaml = extra_yaml
        self.sockets: dict[str, web.WebSocketResponse] = {}
        self.history: dict[str, dict] = {}
        self.queue: list[str] = []
        self.interrupted: set[str] = set()
        self.running: str | None = None
        self.prompts: list[dict] = []
        self.counter = 0
        out_dir.mkdir(parents=True, exist_ok=True)
        in_dir.mkdir(parents=True, exist_ok=True)

    def known_models(self) -> set[str] | None:
        if not self.extra_yaml or not os.path.exists(self.extra_yaml):
            return None
        try:
            import yaml
        except ImportError:
            return None
        cfg = yaml.safe_load(open(self.extra_yaml, encoding="utf-8")) or {}
        names = set()
        for conf in cfg.values():
            if not isinstance(conf, dict):
                continue
            base = conf.get("base_path")
            for k, v in conf.items():
                if k in ("base_path", "is_default") or not isinstance(v, str):
                    continue
                for line in v.split("\n"):
                    if not line.strip():
                        continue
                    folder = os.path.join(base, line.strip()) if base else line.strip()
                    for root, _d, files in os.walk(folder):
                        for f in files:
                            names.add(os.path.relpath(os.path.join(root, f), folder))
        return names

    async def send(self, cid, typ, data):
        ws = self.sockets.get(cid)
        if ws is not None and not ws.closed:
            try:
                await ws.send_str(json.dumps({"type": typ, "data": data}))
            except ConnectionResetError:
                pass

    async def run_prompt(self, pid, prompt, cid):
        while self.running:
            await asyncio.sleep(0.02)
        if pid not in self.queue:
            return
        self.queue.remove(pid)
        self.running = pid
        try:
            await self.send(cid, "execution_start", {"prompt_id": pid, "timestamp": time.time()})
            saves = [n for n in prompt.values() if n.get("class_type") in ("ModelSave", "CheckpointSave")]
            if saves:
                # как настоящий ModelSave: без прогресса, пишет <output>/<prefix>_00001_.safetensors, outputs пустые
                await self.send(cid, "executing", {"node": "1", "prompt_id": pid})
                await asyncio.sleep(self.step_delay * 3)
                for n in saves:
                    pre = n["inputs"]["filename_prefix"]
                    d = self.out_dir / os.path.dirname(pre)
                    d.mkdir(parents=True, exist_ok=True)
                    cnt = 1
                    while (d / f"{os.path.basename(pre)}_{cnt:05d}_.safetensors").exists():
                        cnt += 1
                    hdr = json.dumps({"__metadata__": {"fake": "ModelSave", "class": n["class_type"]}}).encode()
                    (d / f"{os.path.basename(pre)}_{cnt:05d}_.safetensors").write_bytes(
                        len(hdr).to_bytes(8, "little") + hdr + b"\0" * 4096)
                self.history[pid] = {"prompt": [0, pid, prompt], "outputs": {},
                                     "status": {"status_str": "success", "completed": True, "messages": []}}
                await self.send(cid, "execution_success", {"prompt_id": pid})
                await self.send(cid, "executing", {"node": None, "prompt_id": pid})
                return
            tg = next(((nid, n) for nid, n in prompt.items() if n.get("class_type") == "TextGenerateV2"), None)
            if tg:
                await self.describe(pid, prompt, cid, tg)
                return
            steps, frames, prefix = 4, 1, "GenStudio/out"
            for nid, n in prompt.items():
                ins = n.get("inputs", {})
                if "steps" in ins and ins["steps"]:
                    steps = int(ins["steps"])
                if "frames" in ins and ins["frames"]:
                    frames = int(ins["frames"])
                if "filename_prefix" in ins:
                    prefix = ins["filename_prefix"]
            await self.send(cid, "executing", {"node": "1", "prompt_id": pid})
            await asyncio.sleep(self.step_delay * 2)
            for i in range(1, steps + 1):
                if pid in self.interrupted:
                    await self.send(cid, "execution_interrupted", {"prompt_id": pid, "node_id": "3"})
                    self.history[pid] = {"prompt": [0, pid, prompt], "outputs": {},
                                         "status": {"status_str": "error", "completed": False, "messages": []}}
                    return
                if prompt.get("_fail_at_step") == i:
                    pass
                await asyncio.sleep(self.step_delay)
                await self.send(cid, "progress", {"value": i, "max": steps, "prompt_id": pid, "node": "3"})
            if any(n.get("inputs", {}).get("text") == "OOM" for n in prompt.values()):
                await self.send(cid, "execution_error", {"prompt_id": pid, "node_id": "3", "node_type": "KSampler",
                                                         "exception_message": "CUDA out of memory. Tried to allocate 2.00 GiB"})
                self.history[pid] = {"prompt": [0, pid, prompt], "outputs": {},
                                     "status": {"status_str": "error", "completed": False,
                                                "messages": [["execution_error", {"exception_message": "CUDA out of memory"}]]}}
                return
            await asyncio.sleep(self.step_delay * 2)
            self.counter += 1
            sub = os.path.dirname(prefix)
            base = os.path.basename(prefix)
            is_video = frames > 1 or any(n.get("class_type") == "SaveVideo" for n in prompt.values())
            fn = f"{base}_{self.counter:05d}_.{'mp4' if is_video else 'png'}"
            d = self.out_dir / sub
            d.mkdir(parents=True, exist_ok=True)
            (d / fn).write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64 if is_video else PNG_1PX)
            out = {"images": [{"filename": fn, "subfolder": sub, "type": "output"}]}
            if is_video:
                out["animated"] = [True]
            await self.send(cid, "executed", {"node": "9", "output": out, "prompt_id": pid})
            self.history[pid] = {"prompt": [0, pid, prompt], "outputs": {"9": out},
                                 "status": {"status_str": "success", "completed": True, "messages": []}}
            await self.send(cid, "execution_success", {"prompt_id": pid})
            await self.send(cid, "executing", {"node": None, "prompt_id": pid})
        finally:
            self.running = None

    async def describe(self, pid, prompt, cid, tg):
        """Как TextGenerateV2 + PreviewAny: прогресс по токенам, потоковый текст (бинарное событие TEXT=3),
        текст в history.outputs[<PreviewAny>]["text"] = [строка]. Ответ строится по ключам из системного промпта;
        «FAKE_BAD_JSON» в запросе — первый ответ не JSON, «FAKE_NEVER_JSON» — оба ответа не JSON."""
        import re as _re
        nid, n = tg
        ins = n["inputs"]
        sysp = str(ins.get("system_prompt") or "")
        user = str(ins.get("prompt") or "")
        m = _re.search(r"in this order and no others: ([^\n]+?)\.\n", sysp)
        keys = [k.strip() for k in (m.group(1).split(",") if m else ["subject"])]
        strict = "PREVIOUS ANSWER WAS NOT VALID JSON" in sysp
        obj = {k: ({"summary": f"fake {k}"} if k not in ("negative", "prompt_text") else
                   (["blurry", "extra fingers"] if k == "negative" else "A fake prompt.")) for k in keys}
        obj["unexpected_key"] = "should be dropped"
        enh_text = None
        if sysp.startswith("You are a senior prompt engineer"):   # «Улучшить промпт», проход WRITE
            idea = user.split("IDEA:\n", 1)[1].split("\n\n", 1)[0]
            enh_text = "Prompt: A detailed photo of " + idea + ", shot on an 85mm lens at f/2."
            if "CHANGE REQUEST" in user:
                instr = user.split("CHANGE REQUEST", 1)[1].split(":\n", 1)[1].split("\n\nPROMPT:", 1)[0]
                enh_text += " Changed: " + instr + "."
            if "REFERENCE IMAGE: attached" in user:
                enh_text += " Matches the reference."
        elif sysp.startswith("You are a strict prompt reviewer"):   # проход CHECK
            idea = user.split("IDEA:\n", 1)[1].split("\n\nDRAFT:\n", 1)[0]
            draft = user.split("DRAFT:\n", 1)[1]
            enh_text = ("Sorry, I cannot produce JSON." if "FAKE_CHECK_BAD" in idea else
                        json.dumps({"ok": False, "issues": ["lighting direction and color temperature missing"],
                                    "fixed_prompt": draft + " Soft window light from the left, 5600K.",
                                    "negative": "blurry, extra fingers"}))
        if enh_text is not None:
            text = enh_text
        elif user.startswith("TRANSLATE SECTIONS:"):   # «По-русски»
            cur = json.loads(user.split("TRANSLATE SECTIONS:\n", 1)[1])
            obj = {k: f"по-русски: {k}" for k in cur}
            keys = list(obj)
        elif user.startswith("CURRENT JSON:"):
            # «Правка словами»: тот же объект; меняется subject.summary (+ hair.color для «волосы»),
            # «FAKE_DRASTIC» — меняет все значения и добавляет раздел
            cur_txt = user.split("CURRENT JSON:\n", 1)[1].split("\n\nSECTION TO EDIT: ", 1)[0].split(
                "\n\nEDIT INSTRUCTION:\n", 1)[0]
            instr = user.split("EDIT INSTRUCTION:\n", 1)[1].split("\n\nReturn", 1)[0]
            sec = user.split("SECTION TO EDIT: ", 1)[1].split("\n", 1)[0] if "SECTION TO EDIT: " in user else None
            obj = json.loads(cur_txt)
            if sec:   # правка одного пункта; «FAKE_DEP» — заодно меняется зависимый пункт (последний другой)
                obj[sec] = {"summary": "edited: " + instr}
                if "FAKE_DEP" in instr:
                    other = [k for k in obj if k != sec][-1]
                    obj[other] = {"summary": "updated to match " + sec}
            elif "FAKE_DRASTIC" in instr:
                obj = {k: {"summary": "totally different"} for k in obj}
                obj["extra_section"] = {"x": 1}
            else:
                obj.setdefault("subject", {})["summary"] = "edited: " + instr
                if "волос" in instr and isinstance(obj.get("hair"), dict):
                    obj["hair"]["summary"] = "jet black hair"
            keys = list(obj)
        if enh_text is not None:
            pass
        elif "FAKE_NEVER_JSON" in user or ("FAKE_BAD_JSON" in user and not strict):
            text = "I think this photo shows a woman in warm light, but I will not use JSON."
        else:
            text = "```json\n" + json.dumps(obj, indent=2) + ",\n```"   # ограда + висячая запятая — чинит парсер
        out_node = next((k for k, v in prompt.items() if v.get("class_type") == "PreviewAny"), "99")
        steps = 6
        await self.send(cid, "executing", {"node": nid, "prompt_id": pid})
        for i in range(1, steps + 1):
            if pid in self.interrupted:
                await self.send(cid, "execution_interrupted", {"prompt_id": pid, "node_id": nid})
                self.history[pid] = {"prompt": [0, pid, prompt], "outputs": {},
                                     "status": {"status_str": "error", "completed": False, "messages": []}}
                return
            await asyncio.sleep(self.step_delay)
            await self.send(cid, "progress", {"value": i, "max": int(ins.get("max_length") or 100),
                                              "prompt_id": pid, "node": nid})
            ws = self.sockets.get(cid)
            if ws is not None and not ws.closed:
                part = text[: len(text) * i // steps].encode()
                nb = str(nid).encode()
                await ws.send_bytes((3).to_bytes(4, "big") + len(nb).to_bytes(4, "big") + nb + part)
        out = {"text": [text]}
        await self.send(cid, "executed", {"node": out_node, "output": out, "prompt_id": pid})
        self.history[pid] = {"prompt": [0, pid, prompt], "outputs": {out_node: out},
                             "status": {"status_str": "success", "completed": True, "messages": []}}
        await self.send(cid, "execution_success", {"prompt_id": pid})
        await self.send(cid, "executing", {"node": None, "prompt_id": pid})

    def app(self) -> web.Application:
        app = web.Application(client_max_size=1024 ** 3)
        r = web.RouteTableDef()

        @r.get("/system_stats")
        async def stats(req):
            return web.json_response({"system": {"comfyui_version": "0.46.0", "python_version": sys.version},
                                      "devices": [{"name": "cpu", "type": "cpu", "vram_total": 0}]})

        @r.get("/object_info")
        async def oi(req):
            return web.json_response({"KSampler": {}, "SaveVideo": {}, "LoadImage": {}})

        @r.get("/object_info/{node}")
        async def oi1(req):
            return web.json_response({req.match_info["node"]: {}})

        @r.post("/upload/image")
        async def up(req):
            post = await req.post()
            f = post["image"]
            (self.in_dir / f.filename).write_bytes(f.file.read())
            return web.json_response({"name": f.filename, "subfolder": "", "type": "input"})

        @r.post("/prompt")
        async def prompt(req):
            body = await req.json()
            p = body["prompt"]
            self.prompts.append(p)
            known = self.known_models()
            errors = {}
            for nid, n in p.items():
                if n.get("class_type", "").endswith("Loader") or "Loader" in n.get("class_type", ""):
                    for k, v in n.get("inputs", {}).items():
                        if k.endswith("_name") and isinstance(v, str) and known is not None and v not in known:
                            errors[nid] = {"errors": [{"type": "value_not_in_list", "message": "Value not in list",
                                                       "details": f"{k}: '{v}' not in list", "extra_info": {}}],
                                           "dependent_outputs": ["9"], "class_type": n["class_type"]}
                if n.get("class_type") == "BrokenNode":
                    errors[nid] = {"errors": [{"type": "required_input_missing", "message": "Required input is missing",
                                               "details": "x", "extra_info": {}}], "dependent_outputs": ["9"],
                                   "class_type": "BrokenNode"}
            if errors:
                return web.json_response({"error": {"type": "prompt_outputs_failed_validation",
                                                    "message": "Prompt outputs failed validation", "details": ""},
                                          "node_errors": errors}, status=400)
            pid = body.get("prompt_id") or str(uuid.uuid4())
            self.queue.append(pid)
            asyncio.get_running_loop().call_later(0.05, lambda: asyncio.ensure_future(
                self.run_prompt(pid, p, body.get("client_id"))))
            return web.json_response({"prompt_id": pid, "number": len(self.prompts), "node_errors": {}})

        @r.get("/history/{pid}")
        async def hist(req):
            pid = req.match_info["pid"]
            return web.json_response({pid: self.history[pid]} if pid in self.history else {})

        @r.get("/view")
        async def view(req):
            q = req.query
            p = (self.out_dir / q.get("subfolder", "") / q["filename"])
            if not p.exists():
                raise web.HTTPNotFound()
            return web.FileResponse(p)

        @r.post("/interrupt")
        async def interrupt(req):
            try:
                b = await req.json()
            except Exception:
                b = {}
            pid = b.get("prompt_id") or self.running
            if pid and (pid == self.running or not b.get("prompt_id")):
                self.interrupted.add(pid)
            return web.Response(status=200)

        @r.post("/queue")
        async def queue(req):
            b = await req.json()
            for pid in b.get("delete", []):
                if pid in self.queue:
                    self.queue.remove(pid)
            return web.Response(status=200)

        @r.post("/free")
        async def free(req):
            return web.Response(status=200)

        @r.get("/ws")
        async def ws(req):
            w = web.WebSocketResponse()
            await w.prepare(req)
            cid = req.query.get("clientId") or uuid.uuid4().hex
            self.sockets[cid] = w
            await w.send_str(json.dumps({"type": "status", "data": {"status": {"exec_info": {"queue_remaining": 0}}, "sid": cid}}))
            async for msg in w:
                if msg.type == WSMsgType.ERROR:
                    break
            self.sockets.pop(cid, None)
            return w

        app.add_routes(r)
        return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8188)
    ap.add_argument("--output-directory", default=str(Path.cwd() / "output"))
    ap.add_argument("--input-directory", default=None)
    ap.add_argument("--extra-model-paths-config", default=None)
    ap.add_argument("--step-delay", type=float, default=0.05)
    ap.add_argument("--disable-auto-launch", action="store_true")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("-s", action="store_true")
    args, _ = ap.parse_known_args()
    out = Path(args.output_directory)
    inp = Path(args.input_directory) if args.input_directory else out.parent / "fake_input"
    print("fake ComfyUI starting", flush=True)
    f = Fake(out, inp, args.step_delay, args.extra_model_paths_config)
    web.run_app(f.app(), host=args.listen, port=args.port, print=lambda *a: print("To see the GUI go to: http://", flush=True))


if __name__ == "__main__":
    main()
