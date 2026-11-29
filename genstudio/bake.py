"""«Вшить LoRA в модель»: проверки (место, ОЗУ, точность весов), прогноз времени, запуск через движок
(общая очередь генераций), перенос готового файла в папку моделей и регистрация как «свои веса»."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING

from . import hardware
from .models import GB

if TYPE_CHECKING:  # pragma: no cover
    from .jobs import Generator, JobState

log = logging.getLogger("genstudio.bake")

MERGED_DIR = "genstudio_merged"
OUT_SUBDIR = "GenStudio_bake"
SIDECAR_EXT = ".bake.json"
# прогноз длительности: чтение весов, вшивание + запись копии (ComfyUI делает это по тензорам), перенос
READ_GBPS = 0.5
WRITE_GBPS = 0.25
MOVE_GBPS = 0.3
OVERHEAD_S = 20.0
SLOT_TITLES = {"main": "", "high": "high noise", "low": "low noise"}
PREC_TITLES = {"fp16": "FP16", "bf16": "BF16", "fp32": "FP32", "fp8": "FP8", "int8": "INT8", "nvfp4": "NVFP4",
               "gguf": "GGUF"}


def _wf():
    from . import workflows
    return workflows


def safe_name(s: str, limit: int = 80) -> str:
    """Имя файла, допустимое в Windows (без <>:"/\\|?*, управляющих символов, точек и пробелов в конце)."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(s or "")).strip().strip(".").strip()
    s = re.sub(r"\s+", " ", s)[:limit].rstrip(" .")
    if not s or s.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                                            *(f"LPT{i}" for i in range(1, 10))}:
        s = "merged_" + (s or "model")
    return s


def sidecar_path(model_file: Path) -> Path:
    return model_file.with_name(model_file.name + SIDECAR_EXT)


def _same_disk(a: Path, b: Path) -> bool:
    def anchor(p: Path) -> Path:
        p = Path(p)
        while not p.exists() and p != p.parent:
            p = p.parent
        return p
    try:
        return os.stat(anchor(a)).st_dev == os.stat(anchor(b)).st_dev
    except OSError:
        return False


# ---------- точность весов результата ----------
# ComfyUI сохраняет веса в том типе, в котором держал их в памяти (на CPU — FP32, на старых картах BF16 → FP32/FP16).
# Чтобы вшитый файл был того же размера и формата, что исходный, приводим каждый тензор к типу исходного файла
# (поток по тензорам, без загрузки всей модели в память). Квантованные тензоры (INT8/FP8 со scale) не трогаем.
ST_SIZES = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2, "F8_E4M3": 1, "F8_E5M2": 1, "I64": 8, "I32": 4, "I16": 2,
            "I8": 1, "U8": 1, "BOOL": 1, "F8_E8M0": 1, "U16": 2, "U32": 4, "U64": 8}
ST_FLOATS = {"F32", "F16", "BF16", "F8_E4M3", "F8_E5M2"}
_PREFIXES = ("model.diffusion_model.", "diffusion_model.", "model.")


def st_header(path: str | Path) -> dict:
    with open(path, "rb") as f:
        n = int.from_bytes(f.read(8), "little")
        if n <= 0 or n > 512 * 1024 * 1024:
            raise ValueError("не safetensors")
        return json.loads(f.read(n))


def _norm_key(k: str) -> str:
    for p in _PREFIXES:
        if k.startswith(p):
            return k[len(p):]
    return k


def dtype_fixes(out_path: str | Path, base_path: str | Path) -> dict[str, str]:
    """{ключ результата: нужный dtype} для тензоров, тип которых отличается от исходного файла."""
    try:
        out_h, base_h = st_header(out_path), st_header(base_path)
    except (OSError, ValueError):
        return {}
    base = {_norm_key(k): v.get("dtype") for k, v in base_h.items() if k != "__metadata__"}
    res = {}
    for k, v in out_h.items():
        if k == "__metadata__":
            continue
        want = base.get(_norm_key(k))
        have = v.get("dtype")
        if want and have != want and want in ST_FLOATS and have in ST_FLOATS:
            res[k] = want
    return res


def restore_dtypes(src: Path, dest: Path, fixes: dict[str, str], progress=None) -> None:
    """Переписать src → dest, приведя тензоры из fixes к нужному типу (поток, по одному тензору)."""
    import torch  # есть в python_embeded ComfyUI
    from safetensors import safe_open
    tmap = {"F32": torch.float32, "F16": torch.float16, "BF16": torch.bfloat16,
            "F8_E4M3": torch.float8_e4m3fn, "F8_E5M2": torch.float8_e5m2}
    hdr = st_header(src)
    meta = hdr.pop("__metadata__", None)
    keys = sorted(hdr, key=lambda k: hdr[k]["data_offsets"][0])
    new_h: dict = {}
    off = 0
    for k in keys:
        dt = fixes.get(k, hdr[k]["dtype"])
        n = ST_SIZES[dt]
        for d in hdr[k]["shape"]:
            n *= d
        new_h[k] = {"dtype": dt, "shape": hdr[k]["shape"], "data_offsets": [off, off + n]}
        off += n
    if meta:
        new_h = {"__metadata__": meta, **new_h}
    hb = json.dumps(new_h, separators=(",", ":")).encode()
    hb += b" " * (-len(hb) % 8)
    tmp = dest.with_name(dest.name + ".part")
    done = 0
    with open(src, "rb") as raw:
        data_start = 8 + int.from_bytes(raw.read(8), "little")
    with safe_open(str(src), "pt") as f, open(src, "rb") as raw, open(tmp, "wb") as out:
        out.write(len(hb).to_bytes(8, "little"))
        out.write(hb)
        for k in keys:
            if k in fixes:
                t = f.get_tensor(k).to(tmap[fixes[k]]).contiguous()
                b = t.view(torch.uint8).numpy().tobytes() if t.numel() else b""
            else:   # без изменений — копируем байты как есть
                a, z = hdr[k]["data_offsets"]
                raw.seek(data_start + a)
                b = raw.read(z - a)
            out.write(b)
            done += len(b)
            if progress:
                progress(done, off)
    os.replace(tmp, dest)


class Baker:
    def __init__(self, cfg, mm, hw_provider):
        self.cfg = cfg
        self.mm = mm
        self.hw_provider = hw_provider

    # ---------- LoRA: для какой модели ----------
    def lora_index(self) -> dict[str, dict]:
        return {x["file"]: x for x in self.mm.list_loras()}

    def lora_match(self, lora: dict, model_id: str) -> str:
        fm = lora.get("for_model") or ""
        if not fm:
            return "unknown"
        return "this" if fm == model_id else "other"

    # ---------- что можно вшивать ----------
    def options(self) -> dict:
        wf = _wf()
        models = []
        for m in self.mm.catalog().get("models", []):
            if not m.get("variants") or not self.mm.installed_variant(m["id"]) or m.get("kind") == "describe":
                continue
            variants = []
            for v in m["variants"]:
                info = wf.bake_info(m["id"], v["id"])
                parts = []
                for p in info.get("parts") or []:
                    fids = list(p["files"].values())
                    inst = all(self.mm.is_installed(f) for f in fids)
                    parts.append({"id": p["id"], "title": p["title"], "modes": p["modes"], "installed": inst,
                                  "precision": p.get("precision"), "slots": list(p["files"].keys()),
                                  "size_gb": round(sum(self._file_size(f) for f in fids) / GB, 2)})
                if not any(p["installed"] for p in parts) and info.get("supported"):
                    continue   # вариант не скачан
                variants.append({"id": v["id"], "title": v.get("title", v["id"]), "parts": parts,
                                 "precision": info.get("precision"), "supported": info.get("supported"),
                                 "reason": info.get("reason") or ""})
            info0 = wf.bake_info(m["id"], self.mm.installed_variant(m["id"]))
            models.append({"id": m["id"], "name": m.get("name", m["id"]), "kind": m.get("kind"),
                           "installed_variant": self.mm.installed_variant(m["id"]),
                           "supported": bool(info0.get("supported")), "reason": info0.get("reason") or "",
                           "lora_target": bool(info0.get("lora_target")), "lora_clip": bool(info0.get("lora_clip")),
                           "full_variant": info0.get("full_variant"), "variants": variants})
        return {"models": models, "models_dir": str(self.cfg.models_dir or "")}

    def _file_size(self, fid: str) -> int:
        rec = (self.cfg.get("installed") or {}).get(fid) or {}
        p = rec.get("path")
        if p:
            try:
                return Path(p).stat().st_size
            except OSError:
                pass
        return self.mm.file_bytes(fid)

    # ---------- план и проверки ----------
    def plan(self, b: dict) -> dict:
        """Проверки перед вшиванием. Возвращает {blocked, warnings, slots, size_gb, est_seconds, ...}."""
        wf = _wf()
        mid = b.get("model_id") or ""
        model = self.mm.model(mid)
        res: dict = {"blocked": None, "warnings": [], "notes": [], "slots": [], "model_id": mid}
        if not model:
            res["blocked"] = "Выберите модель"
            return res
        vid = b.get("variant_id") or self.mm.installed_variant(mid)
        info = wf.bake_info(mid, vid)
        res.update({"variant_id": info.get("variant") or vid, "model_name": model.get("name", mid),
                    "lora_target": bool(info.get("lora_target"))})
        if not info.get("supported"):
            res["blocked"] = info.get("reason") or "Эту модель нельзя изменять"
            return res
        parts = info["parts"]
        part = next((p for p in parts if p["id"] == b.get("part_id")), None) or \
            next((p for p in parts if all(self.mm.is_installed(f) for f in p["files"].values())), parts[0])
        res.update({"part_id": part["id"], "part_title": part["title"], "modes": part["modes"],
                    "dir": "checkpoints" if part["loader"] != "unet" else part.get("dir", "diffusion_models"),
                    "precision": part.get("precision")})
        variant = self.mm.variant(mid, res["variant_id"]) or {}
        vtitle = variant.get("title", res["variant_id"])
        res["variant_title"] = vtitle
        missing = [f for f in part["files"].values() if not self.mm.is_installed(f)]
        if missing:
            names = [Path((self.mm.files().get(f) or {}).get("filename", f)).name for f in missing]
            res["blocked"] = "Не скачаны файлы модели: " + ", ".join(names) + ". Скачайте их на вкладке «Модели»."
            return res
        # точность весов
        prec = part.get("precision") or "fp16"
        full = info.get("full_variant")
        full_txt = ""
        if full and full["id"] != res["variant_id"]:
            have = self.mm.variant_installed(mid, full["id"])
            full_txt = f" Лучше вшивать в вариант «{full['title']}»" + ("" if have else " (его можно скачать на вкладке «Модели»)") + "."
        if prec == "gguf":
            res["blocked"] = ("GGUF-веса нельзя изменить: это сжатый формат, который ComfyUI умеет только читать, "
                              "сохранить вшитую LoRA в него невозможно." + (full_txt or " Выберите вариант FP16/BF16 или FP8."))
            return res
        if prec == "fp8":
            res["warnings"].append("Веса в FP8: после вшивания LoRA они снова округляются до FP8 — небольшая потеря "
                                   "качества по сравнению с LoRA при генерации." + (full_txt or ""))
        elif prec in ("int8", "nvfp4"):
            res["warnings"].append(f"Веса квантованы ({PREC_TITLES[prec]}): ComfyUI распакует их, добавит LoRA и снова "
                                   "сожмёт — потеря точности заметнее, чем у FP8." +
                                   (full_txt or " Варианта в полной точности у этой модели в каталоге нет."))
        # LoRA
        loras = [dict(x) for x in (b.get("loras") or []) if x.get("file")]
        if not loras:
            res["blocked"] = "Выберите хотя бы одну LoRA"
            return res
        idx = self.lora_index()
        cat_names = {m["id"]: m.get("name", m["id"]) for m in self.mm.catalog().get("models", [])}
        titles = []
        for lo in loras:
            meta = idx.get(lo["file"])
            if not meta:
                res["blocked"] = f"LoRA не найдена: {lo['file']} (нажмите «Обновить список»)"
                return res
            lo["title"] = meta.get("title") or meta.get("name") or lo["file"]
            titles.append(lo["title"])
            match = self.lora_match(meta, mid)
            lo["match"] = match
            if match == "other":
                res["warnings"].append(f"LoRA «{lo['title']}» сделана для модели «{cat_names.get(meta['for_model'], meta['for_model'])}», "
                                       f"а не для «{model.get('name', mid)}» — результат, скорее всего, будет испорчен.")
            elif match == "unknown":
                res["notes"].append(f"Для LoRA «{lo['title']}» неизвестно, для какой модели она сделана — убедитесь, "
                                    "что она от этой модели.")
            if not info.get("lora_target"):
                lo["target"] = "both"
        res["loras"] = loras
        base_name = f"{model.get('name', mid)} + " + " + ".join(titles)
        res["default_name"] = base_name[:120]
        res["name"] = ((b.get("name") or "").strip() or base_name)[:120]
        # какие части реально меняются
        try:
            _p, saves = wf.build_bake(mid, res["variant_id"], part["id"], loras, self.mm.installed_files_map(),
                                      "probe")
        except Exception as e:  # noqa: BLE001
            res["blocked"] = str(e)
            return res
        slots = [s for s in ("main", "high", "low") if s in saves]
        res["slots"] = slots
        sizes = {s: self._file_size(part["files"][s]) for s in slots}
        inst_recs = self.cfg.get("installed") or {}
        res["base_paths"] = {s: (inst_recs.get(part["files"][s]) or {}).get("path") for s in slots}
        res["slot_sizes_gb"] = {s: round(v / GB, 2) for s, v in sizes.items()}
        total = sum(sizes.values())
        biggest = max(sizes.values())
        res["size_gb"] = round(total / GB, 2)
        if "high" in part["files"] and len(slots) == 1:
            other = "low" if slots[0] == "high" else "high"
            res["notes"].append(f"В {SLOT_TITLES[other]}-модель не попадает ни одна LoRA — она останется как есть "
                                "(файл не копируется).")
        # место на диске
        md = self.cfg.models_dir
        if not md:
            res["blocked"] = "Сначала выберите папку моделей (Настройки)"
            return res
        dest_dir = Path(md) / res["dir"] / MERGED_DIR
        out_dir = Path(self.cfg.output_dir)
        same = _same_disk(dest_dir if dest_dir.exists() else Path(md), out_dir)
        free_models = hardware.free_space_gb(md)
        free_out = hardware.free_space_gb(out_dir)
        res.update({"dest_dir": str(dest_dir), "free_models_gb": free_models, "free_output_gb": free_out,
                    "same_disk": same})
        need_models = total / GB + 1.0
        if free_models is not None and free_models < need_models:
            res["blocked"] = (f"Не хватает места на диске с папкой моделей: нужно ≈{need_models:.0f} ГБ, "
                              f"свободно {free_models:g} ГБ.")
            return res
        if not same and free_out is not None and free_out < biggest / GB + 1.0:
            res["blocked"] = (f"Не хватает места на диске с папкой результатов (туда движок сначала пишет файл): "
                              f"нужно ≈{biggest / GB + 1:.0f} ГБ, свободно {free_out:g} ГБ.")
            return res
        # движок может записать промежуточный файл в более «широком» типе (FP16/FP32), потом он приводится к исходному
        tmp_need = biggest / GB * (2 if prec in ("fp16", "bf16") else 4)
        tmp_free = free_models if same else free_out
        if tmp_free is not None and tmp_free < (need_models if same else 0) + tmp_need:
            res["notes"].append(f"Движок может временно записать файл крупнее исходного (до ≈{tmp_need:.0f} ГБ) — "
                                "если места не хватит, вшивание остановится с ошибкой.")
        # ОЗУ
        ram = float((self.hw_provider() or {}).get("ram_gb") or hardware.ram_gb() or 0)
        res["ram_gb"] = ram
        need_ram = biggest / GB + 4
        res["need_ram_gb"] = round(need_ram, 1)
        if ram and ram < need_ram:
            res["warnings"].append(f"Мало оперативной памяти: у вас {ram:g} ГБ, а нужно не меньше ≈{need_ram:.0f} ГБ "
                                   f"(модель {biggest / GB:.1f} ГБ + 4 ГБ). Будет очень медленно (файл подкачки) или "
                                   "движок упадёт. Закройте другие программы.")
        elif ram and ram < biggest / GB * 2 + 4:
            res["notes"].append(f"При записи ComfyUI держит в памяти и исходные веса, и готовую копию (до ≈"
                                f"{biggest / GB * 2 + 4:.0f} ГБ), у вас {ram:g} ГБ — может включиться файл подкачки, "
                                "тогда будет медленнее.")
        # прогноз длительности
        secs = 0.0
        for s in slots:
            g = sizes[s] / GB
            secs += OVERHEAD_S + g / READ_GBPS + g / WRITE_GBPS + (0 if same else g / MOVE_GBPS)
        res["est_seconds"] = round(secs)
        res["est_note"] = "зависит от скорости диска: на HDD — в 3–5 раз дольше"
        # имя файла
        res["file_stem"] = safe_name(res["name"])
        res["dest_files"] = {s: str(self._dest(dest_dir, res["file_stem"], s, slots)) for s in slots}
        return res

    def _dest(self, dest_dir: Path, stem: str, slot: str, slots: list[str]) -> Path:
        suffix = "" if slot == "main" else f"_{slot}"
        n = 1
        while True:
            tail = "" if n == 1 else f" ({n})"
            p = dest_dir / f"{stem}{tail}{suffix}.safetensors"
            # для пары high/low подбираем общий номер, чтобы имена совпадали
            if not any((dest_dir / f"{stem}{tail}{'' if s == 'main' else '_' + s}.safetensors").exists() for s in slots):
                return p
            n += 1

    # ---------- выполнение (вызывается из Generator, общая очередь) ----------
    async def run(self, gen: "Generator", j: "JobState") -> None:
        wf = _wf()
        req = j.req
        plan = await asyncio.get_running_loop().run_in_executor(None, self.plan, req)
        if plan.get("blocked"):
            raise RuntimeError(plan["blocked"])
        j.extra.update({"name": plan["name"], "model_id": plan["model_id"], "size_gb": plan["size_gb"]})
        j.estimate = float(plan.get("est_seconds") or 0) or None
        j.eta = j.estimate
        j.status, j.phase = "starting_engine", "Запуск движка…"
        gen.on_change()
        client = await gen.ensure_engine()
        out_root = Path(self.cfg.output_dir)
        installed = self.mm.installed_files_map()
        prefix = f"{OUT_SUBDIR}/{j.id}"
        moved: dict[str, Path] = {}
        slots = plan["slots"]
        total_bytes = sum(plan["slot_sizes_gb"][s] for s in slots) * GB
        done_bytes = 0.0
        try:
            for i, slot in enumerate(slots):
                prompt, saves = wf.build_bake(plan["model_id"], plan["variant_id"], plan["part_id"], plan["loras"],
                                              installed, prefix, only_slots=[slot])
                label = f" ({SLOT_TITLES[slot]}, {i + 1} из {len(slots)})" if slot != "main" else ""
                events: asyncio.Queue = asyncio.Queue()
                ws_task = asyncio.create_task(gen._pump_ws(client, events))
                await asyncio.sleep(0.05)
                watch = None
                slot_bytes = plan["slot_sizes_gb"][slot] * GB
                try:
                    j.prompt_id = await client.queue_prompt(prompt)
                    j.status, j.phase = "queued", "В очереди движка…" + label
                    gen.on_change()
                    watch = asyncio.create_task(self._watch_file(gen, j, out_root, saves[slot], slot_bytes, label,
                                                                 done_bytes, total_bytes))
                    ok = await gen._follow(j, client, events)
                finally:
                    ws_task.cancel()
                    if watch:
                        watch.cancel()
                if not ok:
                    self._cleanup_output(out_root, prefix)
                    self._remove(moved.values())
                    return
                src = self._find_output(out_root, saves[slot])
                if not src:
                    raise RuntimeError("Движок не сохранил файл модели (ModelSave). Подробности — в журнале движка.")
                dest = Path(plan["dest_files"][slot])
                dest.parent.mkdir(parents=True, exist_ok=True)
                loop = asyncio.get_running_loop()
                base_path = plan["base_paths"][slot]
                fixes = await loop.run_in_executor(None, dtype_fixes, src, base_path)
                if fixes:
                    j.status, j.phase = "saving", "Приведение точности весов к исходной…" + label
                    gen.on_change()

                    def prog(done, total, _l=label):
                        j.phase = f"Приведение точности к исходной: {done / GB:.1f} из {total / GB:.1f} ГБ" + _l
                        gen.on_change()
                    await loop.run_in_executor(None, restore_dtypes, src, dest, fixes, prog)
                    src.unlink(missing_ok=True)
                else:
                    j.status, j.phase = "saving", "Перенос в папку моделей…" + label
                    gen.on_change()
                    await loop.run_in_executor(None, shutil.move, str(src), str(dest))
                moved[slot] = dest
                done_bytes += slot_bytes
            rec = self._register(plan, moved)
            j.extra.update({"custom_id": rec["id"], "files": [str(p) for p in moved.values()]})
            j.status, j.phase = "done", f"Готово: свои веса «{plan['name']}» добавлены"
            j.t_end = time.time()
            j.eta = 0
            try:
                await client.free()
            except Exception:  # noqa: BLE001
                pass
        except BaseException:
            self._cleanup_output(out_root, prefix)
            self._remove(moved.values())
            raise
        finally:
            gen.on_change()

    async def _watch_file(self, gen, j, out_root: Path, prefix: str, slot_bytes: float, label: str,
                          done_before: float, total: float) -> None:
        """Прогресс записи: файл появляется в папке вывода и растёт."""
        t_seen = None
        while True:
            await asyncio.sleep(0.5)
            f = self._find_output(out_root, prefix, any_size=True)
            if not f:
                continue
            try:
                size = f.stat().st_size
            except OSError:
                continue
            now = time.time()
            if t_seen is None:
                t_seen = (now, size)
            j.status = "saving"
            j.phase = f"Запись файла: {size / GB:.1f} из {slot_bytes / GB:.1f} ГБ" + label
            el = now - t_seen[0]
            rate = (size - t_seen[1]) / el if el > 1 else None
            if rate and rate > 0:
                j.eta = max(0.0, (slot_bytes - size) / rate + (total - done_before - slot_bytes) / (WRITE_GBPS * GB))
            gen.on_change()

    @staticmethod
    def _find_output(out_root: Path, prefix: str, any_size: bool = False) -> Path | None:
        folder = out_root / os.path.dirname(prefix)
        base = os.path.basename(prefix)
        if not folder.is_dir():
            return None
        cands = [p for p in folder.iterdir() if p.name.startswith(base + "_") and p.suffix == ".safetensors"]
        if not cands:
            return None
        return max(cands, key=lambda p: p.stat().st_mtime)

    @staticmethod
    def _cleanup_output(out_root: Path, prefix: str) -> None:
        folder = out_root / os.path.dirname(prefix)
        base = os.path.basename(prefix)
        if folder.is_dir():
            for p in folder.iterdir():
                if p.name.startswith(base + "_"):
                    try:
                        p.unlink()
                    except OSError:
                        pass

    @staticmethod
    def _remove(files) -> None:
        for p in list(files):
            try:
                Path(p).unlink()
                sidecar_path(Path(p)).unlink(missing_ok=True)
            except OSError:
                pass

    def _register(self, plan: dict, moved: dict[str, Path]) -> dict:
        part_files = (next(p for p in _wf().bake_info(plan["model_id"], plan["variant_id"])["parts"]
                           if p["id"] == plan["part_id"]))["files"]
        inst = self.cfg.get("installed") or {}

        def path_for(slot):
            if slot in moved:
                return str(moved[slot])
            return (inst.get(part_files[slot]) or {}).get("path")   # часть без LoRA — исходный файл каталога

        baked = {"loras": [{"file": lo["file"], "title": lo.get("title"), "strength": float(lo.get("strength", 1.0)),
                            "target": lo.get("target", "both")} for lo in plan["loras"]],
                 "variant": plan["variant_id"], "variant_title": plan.get("variant_title"),
                 "part": plan["part_id"], "part_title": plan.get("part_title"), "precision": plan.get("precision"),
                 "created_at": time.time(),
                 "base_files": {s: Path((inst.get(f) or {}).get("path") or f).name for s, f in part_files.items()}}
        extra = {"variant": plan["variant_id"], "part": plan["part_id"], "modes": plan.get("modes") or [],
                 "baked": baked, "merged_files": [str(p) for p in moved.values()]}
        main_slot = "high" if "high" in part_files else "main"
        if "low" in part_files:
            extra["path_low"] = path_for("low")
        rec = self.mm.add_custom_model(path_for(main_slot), plan["model_id"], plan["name"], plan["dir"], extra=extra)
        for slot, p in moved.items():
            try:
                sidecar_path(p).write_text(json.dumps({"app": "GenStudio", "kind": "baked_lora", "slot": slot,
                                                       "name": plan["name"], "base_model_id": plan["model_id"],
                                                       "custom_id": rec["id"], **baked}, ensure_ascii=False, indent=1),
                                           "utf-8")
            except OSError:
                log.warning("не удалось записать описание %s", p)
        return rec
