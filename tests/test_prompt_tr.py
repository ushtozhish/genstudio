"""Перевод промпта в обе стороны: «туда-обратно» без изменений даёт тот же текст, правка одного предложения меняет
только его, защищённые куски не трогаются, в JSON переводятся только значения."""
import json

from genstudio import prompt_tr as P

EN_RU = {"A woman stands on a rooftop at night.": "Женщина стоит на крыше ночью.",
         "Neon signs glow behind her.": "Позади неё светятся неоновые вывески.",
         "Rain falls softly.": "Мягко падает дождь.",
         "red hair": "рыжие волосы", "smile": "улыбка", "looking at viewer": "смотрит на зрителя",
         "a cat": "кошка", "a cat on a bench": "кошка на скамейке"}
RU_EN = {"Женщина сидит на крыше ночью.": "A woman sits on the roof at night.",
         "Идёт снег.": "It is snowing.", "зелёные глаза": "green eyes"}
CALLS = []


def fake(table, mark):
    def batch(texts):
        CALLS.extend(texts)
        out = []
        for t in texts:
            if t in table:
                out.append(table[t])
                continue
            # заглушки ZQX переносим как есть, остальное «переводим» пометкой
            out.append(f"{mark}({t})")
        return out
    return batch


en_ru, ru_en = fake(EN_RU, "ru"), fake(RU_EN, "en")
SRC = "A woman stands on a rooftop at night. Neon signs glow behind her.\nRain falls softly."


def test_detect():
    assert P.detect(SRC) == "en" and P.detect("Женщина на крыше, неон") == "ru"
    assert P.detect("девушка, red hair, улыбка, smile") == "mixed"
    assert P.detect("1girl, long_hair, <lora:x:0.8>, 35mm") == "none"
    assert P.detect('{"subject": "женщина на крыше", "lighting": "neon"}') == "ru"


def test_roundtrip_unchanged_is_identical():
    r = P.translate_doc(SRC, "en-ru", en_ru)
    assert r["text"] == "Женщина стоит на крыше ночью. Позади неё светятся неоновые вывески.\nМягко падает дождь."
    CALLS.clear()
    back = P.translate_doc(r["text"], "ru-en", ru_en, r["pairs"])
    assert back["text"] == SRC and not back["changed"] is None
    assert CALLS == []                                       # ничего не переводилось заново


def test_one_edited_sentence_only_it_changes():
    r = P.translate_doc(SRC, "en-ru", en_ru)
    edited = r["text"].replace("Женщина стоит на крыше ночью.", "Женщина сидит на крыше ночью.") + " Идёт снег."
    edited = edited.replace("\nМягко падает дождь.", "")          # удалённое предложение исчезает
    CALLS.clear()
    back = P.translate_doc(edited, "ru-en", ru_en, r["pairs"])
    assert back["text"] == "A woman sits on the roof at night. Neon signs glow behind her. It is snowing."
    assert sorted(CALLS) == ["Женщина сидит на крыше ночью.", "Идёт снег."]


def test_translated_segment_with_inner_split_points_is_kept_whole():
    # модель вернула «два предложения» вместо одного — при обратном переводе это всё равно один известный сегмент
    b = fake({"Two shots.": "Первый. Второй."}, "ru")
    r = P.translate_doc("Two shots. Rain falls softly.", "en-ru", lambda ts: [b([t])[0] if t == "Two shots." else en_ru([t])[0] for t in ts])
    back = P.translate_doc(r["text"], "ru-en", ru_en, r["pairs"])
    assert back["text"] == "Two shots. Rain falls softly."


def test_tags_and_protected_tokens_survive():
    src = "1girl, red hair, smile, looking at viewer, (masterpiece:1.2), <lora:anime_style:0.8>, @wlop, long_hair, score_9"
    r = P.translate_doc(src, "en-ru", en_ru)
    assert r["text"] == ("1girl, рыжие волосы, улыбка, смотрит на зрителя, (masterpiece:1.2), <lora:anime_style:0.8>, "
                         "@wlop, long_hair, score_9")
    back = P.translate_doc(r["text"], "ru-en", ru_en, r["pairs"])
    assert back["text"] == src
    # правка одного тега
    back2 = P.translate_doc(r["text"].replace("рыжие волосы", "зелёные глаза"), "ru-en", ru_en, r["pairs"])
    assert back2["text"] == src.replace("red hair", "green eyes")


def test_numbers_units_and_placeholders():
    seen = []

    def b(texts):
        seen.extend(texts)
        return [t.replace("shot on", "снято на").replace("lens", "объектив").replace("light", "свет") for t in texts]
    r = P.translate_doc("shot on 35mm lens at f/2.8, 5600K light, 24fps, ISO 400", "en-ru", b)
    for tok in ("35mm", "f/2.8", "5600K", "24fps", "ISO 400"):
        assert tok in r["text"], (tok, r["text"])
    assert any("ZQX" in t for t in seen) and "ZQX" not in r["text"]
    # заглушки потерялись — куски между защищёнными переводятся по отдельности, защищённое на месте
    r2 = P.translate_doc("cinematic shot on 35mm lens", "en-ru", lambda ts: ["потеряно" for _ in ts])
    assert "35mm" in r2["text"] and "ZQX" not in r2["text"]


def test_quotes_not_translated_ru_en():
    r = P.translate_doc("Вывеска «Алматы» над входом", "ru-en", lambda ts: [t.replace("Вывеска", "Sign").replace("над входом", "above the door") for t in ts])
    assert r["text"] == "Sign «Алматы» above the door"


def test_json_values_only():
    src = json.dumps({"subject": "a cat", "details": ["a cat on a bench", "35mm"], "lighting": {"key": "smile"}, "n": 3},
                     ensure_ascii=False, indent=2)
    r = P.translate_doc(src, "en-ru", en_ru)
    d = json.loads(r["text"])
    assert list(d) == ["subject", "details", "lighting", "n"] and list(d["lighting"]) == ["key"]   # ключи как были
    assert d == {"subject": "кошка", "details": ["кошка на скамейке", "35mm"], "lighting": {"key": "улыбка"}, "n": 3}
    assert r["json"] and "\n  " in r["text"]
    back = P.translate_doc(r["text"], "ru-en", ru_en, r["pairs"])
    assert back["text"] == src


def test_existing_language_left_alone():
    assert P.translate_doc("кошка, cinematic", "ru-en", lambda ts: ["cat" for _ in ts])["text"] == "cat, cinematic"
    assert P.translate_doc("Кошка на крыше.", "en-ru", en_ru)["text"] == "Кошка на крыше."


def test_api_translate_roundtrip(env):
    """/api/translate: en-ru → правка → ru-en с pairs из первого ответа (модель подменена)."""
    import asyncio
    from test_e2e import Ctx

    async def main():
        async with Ctx() as c:
            await c.start(env)
            calls = []

            def batch(texts, direction="ru-en"):
                calls.append((direction, list(texts)))
                return (en_ru if direction == "en-ru" else ru_en)(texts)
            c.app.translator.batch = batch
            r = await c.api("/api/translate", {"text": SRC, "direction": "auto"})
            assert r["direction"] == "en-ru" and r["changed"] and r["text"].startswith("Женщина стоит")
            calls.clear()
            same = await c.api("/api/translate", {"text": r["text"], "direction": "ru-en", "pairs": r["pairs"]})
            assert same["text"] == SRC and calls == []
            ed = r["text"].replace("стоит", "сидит")
            back = await c.api("/api/translate", {"text": ed, "direction": "ru-en", "pairs": r["pairs"]})
            assert back["text"].startswith("A woman sits on the roof at night. Neon signs glow behind her.")
            assert [t for _d, ts in calls for t in ts] == ["Женщина сидит на крыше ночью."]
            d = await c.api("/api/translate/detect", {"text": "девушка на крыше"})
            assert d["lang"] == "ru"
    asyncio.run(main())
