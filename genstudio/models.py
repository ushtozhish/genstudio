"""Каталог моделей, статус установленных файлов, вердикты под железо, LoRA и свои веса."""
from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from . import modelpaths, paths
from .config import Config

log = logging.getLogger("genstudio.models")

GB = 1024 ** 3


def _wf():
    from . import workflows  # пишет агент WF
    return workflows


def _est():
    from . import estimator  # пишет агент WF
    return estimator


def file_size_bytes(f: dict) -> int | None:
    if f.get("size"):
        try:
            return int(f["size"])
        except (TypeError, ValueError):
            pass
    if f.get("size_gb"):
        return int(float(f["size_gb"]) * 1e9)  # десятичные ГБ, как на Hugging Face
    return None


def size_matches(f: dict, actual: int) -> bool | None:
    """True/False — совпадение размера; None — размер в каталоге неизвестен."""
    if f.get("size"):
        try:
            return int(f["size"]) == actual
        except (TypeError, ValueError):
            pass
    if f.get("size_gb"):
        # size_gb в каталоге — десятичные гигабайты (как на Hugging Face): 10.0 = 10·10⁹ байт
        exp = float(f["size_gb"]) * 1e9
        return abs(actual - exp) <= max(0.03 * exp, 0.06e9)
    return None


class ModelManager:
    def __init__(self, cfg: Config):
        self.last_found: list[dict] = []
        self.cfg = cfg
        self._catalog: dict | None = None

    # ---------- каталог ----------
    def catalog(self, reload: bool = False) -> dict:
        if self._catalog is None or reload:
            local = _wf().load_catalog()
            cat = local
            rc = paths.remote_catalog_cache()
            if self.cfg.get("catalog_url") and rc.exists():
                try:
                    remote = json.loads(rc.read_text("utf-8"))
                    if str(remote.get("updated", "")) >= str(local.get("updated", "")) and remote.get("models"):
                        cat = remote
                except (OSError, ValueError):
                    pass
            self._catalog = cat
        return self._catalog

    def files(self) -> dict[str, dict]:
        return self.catalog().get("files", {})

    def model(self, model_id: str) -> dict | None:
        for m in self.catalog().get("models", []):
            if m.get("id") == model_id:
                return m
        return None

    def variant(self, model_id: str, variant_id: str | None) -> dict | None:
        m = self.model(model_id)
        if not m:
            return None
        vs = m.get("variants") or []
        for v in vs:
            if v.get("id") == variant_id:
                return v
        return vs[0] if vs else None

    def file_url(self, file_id: str) -> str | None:
        return (self.files().get(file_id) or {}).get("url") or None

    # ---------- папки ----------
    def target_path(self, file_id: str) -> Path | None:
        f = self.files().get(file_id)
        md = self.cfg.models_dir
        if not f or not md:
            return None
        return md / f.get("dir", "diffusion_models") / Path(f["filename"]).name

    def registered_folders(self) -> dict[str, list[str]]:
        res: dict[str, list[str]] = {}
        md = self.cfg.models_dir
        if md:
            for d in modelpaths.STANDARD_DIRS:
                res.setdefault(d, []).append(str(md / d))
        for ex in self.cfg.get("extra_model_dirs") or []:
            for t, folders in (ex.get("types") or {}).items():
                res.setdefault(t, []).extend(folders)
        for t, folders in (self.cfg.get("attached_dirs") or {}).items():
            res.setdefault(t, []).extend(folders)
        return res

    def ensure_dirs(self) -> None:
        md = self.cfg.models_dir
        if md:
            for d in modelpaths.STANDARD_DIRS:
                (md / d).mkdir(parents=True, exist_ok=True)

    def write_extra_paths(self) -> bool:
        md = self.cfg.models_dir
        text = modelpaths.build_yaml(str(md) if md else None, self.cfg.get("extra_model_dirs") or [],
                                     self.cfg.get("attached_dirs") or {})
        return modelpaths.write_yaml(paths.extra_paths_yaml(), text)

    def comfy_name(self, path: str | Path, dir_type: str) -> str | None:
        """Имя файла так, как его покажет ComfyUI (относительно зарегистрированной папки типа)."""
        p = os.path.normcase(os.path.abspath(str(path)))
        best = None
        for folder in self.registered_folders().get(dir_type, []):
            f = os.path.normcase(os.path.abspath(folder))
            if p.startswith(f.rstrip("\\/") + os.sep):
                rel = os.path.relpath(os.path.abspath(str(path)), os.path.abspath(folder))
                if best is None or len(rel) < len(best):
                    best = rel
        return best

    def attach_folder(self, dir_type: str, folder: str) -> bool:
        folder = str(Path(folder).resolve())
        def fn(d):
            ad = d.setdefault("attached_dirs", {})
            lst = ad.setdefault(dir_type, [])
            if folder in lst:
                return False
            lst.append(folder)
            return True
        return self.cfg.mutate(fn)

    # ---------- установленные файлы ----------
    def reconcile(self) -> None:
        """Проверка установленных файлов на диске + поиск файлов каталога в основной папке."""
        files = self.files()
        def fn(d):
            inst = d.setdefault("installed", {})
            for fid in list(inst):
                p = inst[fid].get("path")
                if not p or not Path(p).exists():
                    inst.pop(fid)
            md = d.get("models_dir")
            if md:
                for fid, f in files.items():
                    if fid in inst:
                        continue
                    p = Path(md) / f.get("dir", "diffusion_models") / Path(f["filename"]).name
                    if p.exists():
                        size = p.stat().st_size
                        if os.environ.get("GENSTUDIO_CI") == "1" or size_matches(f, size) is not False:
                            inst[fid] = {"path": str(p), "source": "found", "size": size,
                                         "installed_at": time.time()}
            d["custom_models"] = [c for c in d.get("custom_models", []) if Path(c.get("path", "")).exists()
                                  and (not c.get("path_low") or Path(c["path_low"]).exists())]
        self.cfg.mutate(fn)
        self.last_found = self._adopt_loose_files()

    def _adopt_loose_files(self) -> list[dict]:
        """Файлы каталога, лежащие в папке моделей не в своей подпапке (например, прямо в корне),
        переносятся в нужную подпапку той же папки (на том же диске это мгновенно, без копирования)."""
        md = self.cfg.models_dir
        if not md or not Path(md).is_dir():
            return []
        files = self.files()
        by_name: dict[str, list[str]] = {}
        for fid, f in files.items():
            by_name.setdefault(Path(f["filename"]).name.lower(), []).append(fid)
        inst = self.cfg.get("installed") or {}
        found: list[dict] = []
        root = Path(md)
        stack = [(root, 0)]
        while stack:
            folder, depth = stack.pop()
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if depth < 3 and not e.name.startswith((".", "$")) and e.name.lower() != "translator":
                            stack.append((Path(e.path), depth + 1))
                        continue
                    fids = by_name.get(e.name.lower())
                    if not fids:
                        continue
                    size = e.stat().st_size
                    for fid in fids:
                        f = files[fid]
                        target = root / f.get("dir", "diffusion_models") / Path(f["filename"]).name
                        src = Path(e.path)
                        if fid in inst or src == target:
                            continue
                        if os.environ.get("GENSTUDIO_CI") != "1" and size_matches(f, size) is False:
                            continue
                        rec = {"file": e.name, "file_id": fid, "dir": f.get("dir", "diffusion_models"),
                               "size_gb": round(size / 1024**3, 2), "from": str(src), "to": str(target)}
                        if target.exists():
                            rec["action"] = "duplicate"
                        else:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            try:
                                os.replace(src, target)  # тот же диск — мгновенно
                                rec["action"] = "moved"
                            except OSError as ex:
                                rec["action"] = "error"
                                rec["error"] = str(ex)
                                continue
                            self.mark_installed(fid, target, "found")
                            inst = self.cfg.get("installed") or {}
                        found.append(rec)
                        break
                except OSError:
                    continue
        if found:
            log.info("разложены файлы моделей: %s", [(r["file"], r["action"]) for r in found])
        return found

    def is_installed(self, file_id: str) -> bool:
        rec = (self.cfg.get("installed") or {}).get(file_id)
        return bool(rec and rec.get("path") and Path(rec["path"]).exists())

    def mark_installed(self, file_id: str, path: str | Path, source: str, meta: dict | None = None) -> None:
        p = Path(path)
        rec = {"path": str(p), "source": source, "size": p.stat().st_size if p.exists() else None,
               "installed_at": time.time()}
        rec.update(meta or {})
        def fn(d):
            d.setdefault("installed", {})[file_id] = rec
            d.setdefault("updates", {}).setdefault("files", {}).pop(file_id, None)
        self.cfg.mutate(fn)
        self.write_library()

    def installed_files_map(self) -> dict[str, str]:
        res = {}
        files = self.files()
        for fid, rec in (self.cfg.get("installed") or {}).items():
            f = files.get(fid)
            if not f or not rec.get("path"):
                continue
            name = self.comfy_name(rec["path"], f.get("dir", "diffusion_models"))
            res[fid] = name or Path(rec["path"]).name
        return res

    def file_bytes(self, file_id: str) -> int:
        f = self.files().get(file_id) or {}
        size = file_size_bytes(f) if (f.get("size") or f.get("size_gb")) else None
        if not size and f.get("est_size_gb"):
            size = int(float(f["est_size_gb"]) * 1e9)
        return int(size or 5e9)

    def remaining_bytes(self, file_id: str) -> int:
        return 0 if self.is_installed(file_id) else self.file_bytes(file_id)

    def variant_files(self, model_id: str, variant_id: str | None) -> list[str]:
        v = self.variant(model_id, variant_id)
        return list(v.get("files") or []) if v else []

    def variant_installed(self, model_id: str, variant_id: str | None) -> bool:
        fids = self.variant_files(model_id, variant_id)
        return bool(fids) and all(self.is_installed(f) for f in fids)

    def installed_variant(self, model_id: str) -> str | None:
        m = self.model(model_id)
        if not m:
            return None
        sel = (self.cfg.get("selected_variants") or {}).get(model_id)
        order = [v.get("id") for v in m.get("variants") or []]
        if sel in order:
            order.remove(sel)
            order.insert(0, sel)
        for vid in order:
            if self.variant_installed(model_id, vid):
                return vid
        return None

    def files_used_elsewhere(self, model_id: str, variant_id: str) -> set[str]:
        """Файлы, нужные другим установленным моделям/вариантам (общие VAE/энкодеры)."""
        used = set()
        for m in self.catalog().get("models", []):
            for v in m.get("variants") or []:
                if m["id"] == model_id:
                    continue  # варианты одной модели часто делят файлы — удаляем модель целиком
                if self.variant_installed(m["id"], v.get("id")):
                    used.update(v.get("files") or [])
        return used

    # ---------- вердикты (всегда от текущего железа) ----------
    RANK = {"ok": 0, "offload": 1, "slow": 2, "no": 3}
    TEXT = {"ok": "Пойдёт", "offload": "Пойдёт медленно, с выгрузкой", "slow": "Очень медленно (процессор)",
            "no": "Не пойдёт"}

    def variant_size_gb(self, variant: dict) -> float:
        return sum((file_size_bytes(self.files().get(f, {})) or 0) for f in variant.get("files") or []) / GB

    def verdict(self, model: dict, variant: dict, hw: dict) -> dict:
        gpu = hw.get("gpu") or {}
        cap = hw.get("capability") or {}
        ram = hw.get("ram_gb") or 0
        size_gb = self.variant_size_gb(variant)
        def out(level, reason=""):
            return {"level": level, "text": self.TEXT[level], "reason": reason}
        if cap.get("level") == "no":
            return out("no", cap.get("reason", ""))
        if model.get("kind") == "describe":
            return self._describe_verdict(variant, hw, out)
        if not gpu or hw.get("engine_flavor") == "cpu":
            if ram * 0.8 >= size_gb + 6:
                return out("slow", "нет подходящей видеокарты — расчёт на процессоре")
            return out("no", f"для работы на процессоре нужно ≈{size_gb + 6:.0f} ГБ ОЗУ, у вас {ram:g} ГБ")
        vendor = gpu.get("vendor") or "nvidia"
        vram = gpu.get("vram_gb") or (ram if gpu.get("unified") else 0) or 0
        vendors = variant.get("vendors")
        if vendors and vendor not in vendors:
            return out("no", f"этот вариант весов не работает на видеокартах {vendor.upper()}")
        arch = gpu.get("arch")
        arch_ok = variant.get("arch_ok")
        if vendor == "nvidia" and arch_ok and arch and arch not in arch_ok:
            return out("no", f"формат весов не поддерживается архитектурой {gpu.get('arch_name') or arch}")
        est = self._estimator_fit(model, variant, hw)
        if est is not None:
            level, why = est
            if vendor in ("amd", "intel") and level != "no":
                why = "; ".join(x for x in (why, "на AMD/Intel заметно медленнее, чем на NVIDIA") if x)
            return out(level, why)
        min_v = float(variant.get("min_vram_gb") or 0)
        rec_v = float(variant.get("rec_vram_gb") or min_v)
        reasons = []
        level = "ok"
        if gpu.get("unified"):
            if ram * 0.85 < size_gb + 6:
                return out("no", f"не хватает общей памяти ({ram:g} ГБ)")
        else:
            if vram < rec_v:
                level = "offload"
                reasons.append(f"рекомендуется {rec_v:g} ГБ видеопамяти, у вас {vram:g} ГБ — часть модели будет в ОЗУ")
            if vram < min_v:
                if vram + ram * 0.7 >= size_gb * 1.15 + 4:
                    level = "offload"
                    reasons = [f"минимум {min_v:g} ГБ видеопамяти, у вас {vram:g} ГБ — сильная выгрузка в ОЗУ"]
                else:
                    return out("no", f"минимум {min_v:g} ГБ видеопамяти, у вас {vram:g} ГБ, ОЗУ тоже не хватит")
            if vram + ram < size_gb + 6:
                return out("no", f"видеопамять + ОЗУ ({vram + ram:g} ГБ) меньше, чем нужно модели (≈{size_gb + 6:.0f} ГБ)")
        if vendor in ("amd", "intel"):
            reasons.append("на AMD/Intel заметно медленнее, чем на NVIDIA")
        return out(level, "; ".join(reasons))

    def _describe_verdict(self, variant: dict, hw: dict, out):
        """«Описание референса»: по оценщику генерации текста (вся модель в видеопамяти / подкачка / процессор)."""
        try:
            from .hardware import summary_for_estimator
            r = _est().describe_estimate(variant, summary_for_estimator(hw), 1500)
        except Exception:  # noqa: BLE001
            return out("ok", "")
        sec = r.get("seconds")
        tail = f"≈ {sec / 60:.0f} мин на описание" if sec and sec >= 90 else (f"≈ {sec:.0f} с на описание" if sec else "")
        gpu = hw.get("gpu") or {}
        if r["fits"] == "no":
            return out("no", r.get("reason", ""))
        if not gpu or hw.get("engine_flavor") == "cpu" or (summary_for_estimator(hw).get("cpu_only")):
            return out("slow", "; ".join(x for x in (r.get("reason", ""), tail) if x))
        return out(r["fits"], "; ".join(x for x in (r.get("reason", ""), tail) if x))

    def _estimator_fit(self, model: dict, variant: dict, hw: dict):
        """Вердикт по оценщику (учитывает, какие файлы реально в памяти одновременно): (level, reason) или None."""
        try:
            from .hardware import summary_for_estimator
            modes = _wf().list_modes(model["id"])
            md = next((m for m in modes if m.get("is_video")), None) or (modes[0] if modes else None)
            if not md:
                return None
            d = md.get("defaults") or {}
            w, h = (md.get("presets") or {}).get("480p") or (d.get("width", 832), d.get("height", 480))
            frames = _wf().frames_for(model["id"], 1) if md.get("is_video") else 1
            r = _est().estimate(model["id"], md["id"], int(w), int(h), frames, int(d.get("steps") or 20),
                                summary_for_estimator(hw), {}, variant_id=variant.get("id"), cfg=d.get("cfg"))
        except Exception:  # noqa: BLE001
            return None
        fits = r.get("fits")
        if fits not in ("ok", "offload", "no"):
            return None
        return fits, r.get("reason") or ""

    def best_variant(self, model: dict, hw: dict) -> str | None:
        if model.get("kind") == "describe":
            try:
                from .hardware import summary_for_estimator
                return _est().pick_describe_variant(model, summary_for_estimator(hw))[0]
            except Exception:  # noqa: BLE001
                log.exception("выбор варианта описания")
        try:
            from .hardware import summary_for_estimator
            pv = getattr(_est(), "pick_variant", None)
            if pv:
                r = pv(model, summary_for_estimator(hw))
                vid = r[0] if isinstance(r, (tuple, list)) else (r.get("id") if isinstance(r, dict) else r)
                if vid and any(v.get("id") == vid for v in model.get("variants") or []):
                    v = next(v for v in model["variants"] if v.get("id") == vid)
                    if self.verdict(model, v, hw)["level"] != "no":
                        return vid
        except Exception:  # noqa: BLE001
            pass
        best, best_r = None, 9
        for v in model.get("variants") or []:
            r = self.RANK[self.verdict(model, v, hw)["level"]]
            if r < best_r:
                best, best_r = v.get("id"), r
        return best

    # ---------- библиотека в папке моделей (переносимость между ПК) ----------
    LIB_NAME = "genstudio_library.json"

    def write_library(self) -> None:
        md = self.cfg.models_dir
        if not md or not md.exists():
            return
        lib = {"app": "GenStudio", "version": 1, "files": {}, "custom_models": []}
        for fid, rec in (self.cfg.get("installed") or {}).items():
            try:
                rel = os.path.relpath(rec["path"], md)
            except ValueError:
                continue
            if rel.startswith(".."):
                continue
            lib["files"][fid] = {"rel": rel.replace("\\", "/"), **{k: rec.get(k) for k in ("etag", "commit", "size", "url")}}
        for c in self.cfg.get("custom_models") or []:
            try:
                rel = os.path.relpath(c["path"], md)
            except ValueError:
                continue
            if not rel.startswith(".."):
                item = {**c, "rel": rel.replace("\\", "/")}
                def _rel(x):
                    try:
                        r = os.path.relpath(x, md)
                    except ValueError:
                        return None
                    return None if r.startswith("..") else r.replace("\\", "/")
                if c.get("path_low"):
                    item["rel_low"] = _rel(c["path_low"])
                if c.get("merged_files"):
                    item["rel_merged"] = [r for r in (_rel(x) for x in c["merged_files"]) if r]
                lib["custom_models"].append(item)
        try:
            tmp = md / (self.LIB_NAME + ".tmp")
            tmp.write_text(json.dumps(lib, ensure_ascii=False, indent=1), "utf-8")
            os.replace(tmp, md / self.LIB_NAME)
        except OSError:
            pass

    @classmethod
    def read_library(cls, folder: str | Path) -> dict | None:
        f = Path(folder) / cls.LIB_NAME
        try:
            d = json.loads(f.read_text("utf-8"))
            return d if d.get("app") == "GenStudio" else None
        except (OSError, ValueError):
            return None

    def adopt_library(self, folder: str | Path) -> dict:
        """Подхватить существующую папку GenStudio_Models (например, с внешнего диска с другого ПК)."""
        folder = Path(folder).resolve()
        lib = self.read_library(folder) or {"files": {}, "custom_models": []}
        self.cfg.set("models_dir", str(folder))
        files = self.files()
        def fn(d):
            inst = d.setdefault("installed", {})
            for fid, rec in (lib.get("files") or {}).items():
                p = folder / rec["rel"]
                if fid in files and p.exists():
                    inst[fid] = {"path": str(p), "source": "library", "installed_at": time.time(),
                                 **{k: rec.get(k) for k in ("etag", "commit", "size", "url")}}
            have = {c.get("id") for c in d.get("custom_models", [])}
            for c in lib.get("custom_models") or []:
                p = folder / c["rel"]
                if p.exists() and c.get("id") not in have:
                    rl, rm = c.get("rel_low"), c.get("rel_merged")
                    c = {k: v for k, v in c.items() if k not in ("rel", "rel_low", "rel_merged")}
                    c["path"] = str(p)
                    if c.get("path_low"):
                        if not rl or not (folder / rl).exists():
                            continue
                        c["path_low"] = str(folder / rl)
                    if c.get("merged_files"):
                        c["merged_files"] = [str(folder / x) for x in rm or []]
                    d.setdefault("custom_models", []).append(c)
        self.cfg.mutate(fn)
        self.ensure_dirs()
        self.reconcile()
        self.write_extra_paths()
        self.write_library()
        n = sum(1 for f in files if self.is_installed(f))
        return {"models_dir": str(folder), "files": n, "had_library": bool(lib.get("files"))}

    @staticmethod
    def find_existing_libraries(disks: list[dict]) -> list[dict]:
        res = []
        for d in disks:
            for name in ("GenStudio_Models", "GenStudio Models"):
                p = Path(d["mount"]) / name
                try:
                    if p.is_dir():
                        lib = ModelManager.read_library(p)
                        res.append({"path": str(p), "files": len((lib or {}).get("files") or {}),
                                    "free_gb": d.get("free_gb")})
                except OSError:
                    pass
        return res

    # ---------- LoRA и свои веса ----------
    def list_loras(self) -> list[dict]:
        seen = set()
        res = []
        for folder in self.registered_folders().get("loras", []):
            fp = Path(folder)
            if not fp.is_dir():
                continue
            for root, _dirs, fnames in os.walk(fp):
                for fn in fnames:
                    if not fn.lower().endswith(modelpaths.MODEL_EXTS):
                        continue
                    full = Path(root) / fn
                    rel = os.path.relpath(full, fp)
                    if rel in seen:
                        continue
                    seen.add(rel)
                    try:
                        size = full.stat().st_size
                    except OSError:
                        size = 0
                    item = {"file": rel, "name": Path(fn).stem, "path": str(full),
                            "size_gb": round(size / GB, 2)}
                    from .civitai import read_sidecar
                    info = read_sidecar(full)
                    if info:
                        item.update({"title": info.get("name") or item["name"], "trained_words": info.get("trained_words") or [],
                                     "for_model": info.get("for_model") or "", "base": info.get("base") or "",
                                     "page": info.get("page") or "", "preview": info.get("preview") or ""})
                    res.append(item)
        res.sort(key=lambda x: x["name"].lower())
        return res

    def add_custom_model(self, path: str, base_model_id: str, name: str = "", dir_type: str = "diffusion_models",
                         extra: dict | None = None) -> dict:
        """extra (для вшитых LoRA): path_low (Wan 14B), variant, part, modes, baked, merged_files."""
        p = Path(path).resolve()
        rec = {"id": "custom_" + uuid.uuid4().hex[:8], "name": name or p.stem, "path": str(p),
               "base_model_id": base_model_id, "dir": dir_type, "added_at": time.time()}
        for k, v in (extra or {}).items():
            rec[k] = str(Path(v).resolve()) if k == "path_low" and v else v
        self.cfg.mutate(lambda d: d.setdefault("custom_models", []).append(rec))
        self.write_library()
        return rec

    def custom_model(self, cid: str) -> dict | None:
        return next((c for c in self.cfg.get("custom_models") or [] if c.get("id") == cid), None)

    def remove_custom_model(self, cid: str, delete_files: bool = False) -> list[str]:
        """Отключить свои веса; delete_files — удалить с диска файлы, созданные вшиванием LoRA
        (только из папок genstudio_merged внутри папки моделей; файлы каталога и чужие — никогда)."""
        rec = self.custom_model(cid)
        removed: list[str] = []
        if rec and delete_files:
            md = self.cfg.models_dir
            for f in rec.get("merged_files") or []:
                fp = Path(f)
                try:
                    inside = md and fp.resolve().parent.name == "genstudio_merged" and \
                        os.path.normcase(str(fp.resolve())).startswith(os.path.normcase(str(Path(md).resolve())) + os.sep)
                    if inside and fp.exists():
                        fp.unlink()
                        removed.append(str(fp))
                        side = fp.with_name(fp.name + ".bake.json")
                        if side.exists():
                            side.unlink()
                except OSError as e:
                    log.warning("не удалось удалить %s: %s", fp, e)
        self.cfg.mutate(lambda d: d.__setitem__("custom_models", [c for c in d.get("custom_models", []) if c.get("id") != cid]))
        self.write_library()
        return removed

    def custom_models_for(self, model_id: str) -> list[dict]:
        res = []
        for c in self.cfg.get("custom_models") or []:
            if c.get("base_model_id") == model_id and Path(c["path"]).exists():
                c = dict(c)
                c["comfy_name"] = self.comfy_name(c["path"], c.get("dir", "diffusion_models")) or Path(c["path"]).name
                if c.get("path_low"):
                    if not Path(c["path_low"]).exists():
                        continue
                    c["comfy_name_low"] = self.comfy_name(c["path_low"], c.get("dir", "diffusion_models")) or \
                        Path(c["path_low"]).name
                res.append(c)
        return res

    def custom_params(self, model_id: str, cid: str) -> dict:
        """Параметры генерации для своих весов: model_file (+ model_file_low, variant); пусто — не найдено."""
        c = next((x for x in self.custom_models_for(model_id) if x["id"] == cid), None)
        if not c:
            return {}
        p = {"model_file": c["comfy_name"]}
        if c.get("comfy_name_low"):
            p["model_file_low"] = c["comfy_name_low"]
        if c.get("variant") and self.variant_installed(model_id, c["variant"]):
            p["variant"] = c["variant"]
        return p

    # ---------- для экрана «Создать» ----------
    def installed_models(self) -> list[dict]:
        res = []
        for m in self.catalog().get("models", []):
            if not m.get("variants") or m.get("supported") is False or m.get("kind") == "describe":
                continue
            vid = self.installed_variant(m["id"])
            if not vid:
                continue
            try:
                modes = _wf().list_modes(m["id"])
            except Exception as e:  # noqa: BLE001
                modes = []
                err = str(e)
            else:
                err = ""
            v = self.variant(m["id"], vid) or {}
            res.append({"id": m["id"], "name": m.get("name", m["id"]), "kind": m.get("kind"),
                        "prompt_lang": m.get("prompt_lang", "multi"), "prompt_lang_note": m.get("prompt_lang_note", ""),
                        "variant": vid, "variant_title": v.get("title", vid), "modes": modes,
                        "custom": self.custom_models_for(m["id"]), "error": err,
                        "censorship": m.get("censorship") or {}})
        return res


def slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]+", "_", s)[:80]
