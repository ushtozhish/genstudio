"""Фейковый воркер переводчика (тот же протокол, что genstudio.translate_worker): без модели — маленький словарь,
остальное помечается «[ru] …» / «[en] …». Для скриншотов и ручной проверки «туда-обратно»."""
import json
import sys

RU = {"A woman stands on a rooftop at night.": "Женщина стоит на крыше ночью.",
      "Neon signs glow behind her.": "Позади неё светятся неоновые вывески.",
      "Rain falls softly": "Мягко падает дождь", "cinematic lighting": "кинематографичный свет"}
EN = {v: k for k, v in RU.items()}


def tr(t, repo):
    table = RU if repo.endswith("en-ru") else EN
    return table.get(t) or ("[ru] " if repo.endswith("en-ru") else "[en] ") + t


for line in sys.stdin:
    try:
        req = json.loads(line)
    except ValueError:
        continue
    if req.get("op") == "quit":
        break
    repo = req.get("repo") or "Helsinki-NLP/opus-mt-ru-en"
    if req.get("op") == "batch":
        out = {"id": req.get("id"), "ok": True, "texts": [tr(t, repo) for t in req.get("texts") or []]}
    else:
        out = {"id": req.get("id"), "ok": True, "text": tr(req.get("text") or "", repo)}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()
