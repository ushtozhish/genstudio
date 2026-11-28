from genstudio.translator import has_cyrillic, split_segments, translate_text, chunk_for_model


def fake_batch(texts):
    return [f"<{t}>" for t in texts]


def test_detect():
    assert has_cyrillic("Привет") and not has_cyrillic("hello 123")


def test_quotes_kept():
    out = translate_text('Вывеска «Алматы» над входом и надпись "Кафе"', fake_batch)
    assert "«Алматы»" in out and '"Кафе"' in out
    assert out.startswith("<Вывеска") and "ZQX" not in out


def test_english_untouched():
    assert translate_text("a cat, cinematic light", fake_batch) == "a cat, cinematic light"


def test_lines_and_mixed():
    out = translate_text("Кот на крыше\n\ncinematic, 35mm", fake_batch)
    lines = out.split("\n")
    assert lines[0] == "<Кот на крыше>" and lines[1] == "" and lines[2] == "cinematic, 35mm"


def test_segments_flags():
    segs = split_segments("город «Астана» ночью")
    assert [t for _, t in segs] == [True, False, True]


def test_long_chunks():
    long = ("Длинное предложение без точек " * 40).strip()
    parts = chunk_for_model(long)
    assert all(len(p) <= 400 for p in parts) and "".join(parts).replace(" ", "") == long.replace(" ", "")


def test_placeholder_path_keeps_sentence_whole():
    seen = []
    def batch(texts):
        seen.extend(texts)
        return [t.replace("Вывеска", "Sign").replace("над входом", "above the door") for t in texts]
    out = translate_text("Вывеска «Алматы» над входом", batch)
    assert out == "Sign «Алматы» above the door"
    assert any("ZQX0" in t for t in seen)


def test_placeholder_lost_falls_back():
    out = translate_text("Вывеска «Алматы» над входом", lambda ts: ["lost" for _ in ts])
    assert "«Алматы»" in out
