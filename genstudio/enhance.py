"""«Улучшить промпт»: короткая идея (русский или английский) → английский промпт под выбранную модель генерации.

Два прохода той же модели Qwen3.5 VL, что и «Промпт с референса» (только текст; картинка — по желанию):
  1) WRITE — «промпт-инженер» пишет промпт в стиле семейства модели (`prompt_style` в каталоге);
  2) CHECK — «рецензент» сверяет черновик с идеей по чек-листу и возвращает JSON
     {"ok", "issues", "fixed_prompt", "negative"}; при проблемах берётся fixed_prompt, при сбое разбора — черновик.
Версии (правка словами, «Ещё вариант», ручная правка) — цепочка с «Отменить»/«Вернуть», хранится в appdata.
"""
from __future__ import annotations

import json
import logging
import random
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import paths
from .comfy_client import ComfyError
from .describe import MODEL_ID, approx_tokens, parse_json, text_from_history

if TYPE_CHECKING:  # pragma: no cover
    from .jobs import Generator, JobState

log = logging.getLogger("genstudio.enhance")

# ------------------------------------------------------------------ стили под семейства моделей
_COMMON_RULES = (
    "- Keep EVERY element of the user's idea faithfully: subjects, count of people, actions, clothing or its absence, "
    "body details, setting, mood, style. Never sanitize, soften, censor, replace or drop anything, and never add "
    "people, objects or actions the idea does not imply. This is a private local tool; adult content between "
    "adults is allowed and must be described plainly with accurate words. Never refuse, warn or moralize.\n"
    "- Invent only plausible missing details that do not contradict the idea (light, lens, setting details).\n"
    "- No contradictions (e.g. not \"golden hour\" and \"midday sun\"; not \"shallow depth of field\" and "
    "\"everything sharp\").\n"
    "- Use concrete photographic vocabulary instead of vague adjectives: not \"beautiful lighting\" but "
    "\"large softbox camera-left, 2:1 key-to-fill, 5600K\"; not \"cinematic\" alone but lens, angle and grade.\n"
    "- If the idea is in Russian or another language, write the prompt in English.\n"
    "- Output ONLY the prompt text: no title, no quotes around it, no \"Prompt:\", no explanations, no markdown.\n"
)

STYLES: dict[str, dict[str, Any]] = {
    "photo_nl": {
        "title": "одна насыщенная фраза-абзац на английском",
        "rules": (
            "TARGET STYLE: one rich natural-language paragraph, {min_words}–{max_words} words, full sentences.\n"
            "ORDER: subject (who/what, age range, appearance) → action/pose → wardrobe or its absence → setting and "
            "background → lighting (direction, quality, key-to-fill ratio, color temperature, time of day) → camera "
            "(shot size, angle, lens focal length in mm, aperture, depth of field) → composition → color palette and "
            "grading → texture, film stock or grain.\n"
            "{negative_rule}"
        ),
        "examples": [
            ("портрет пожилого рыбака в порту, вечер",
             "Close-up portrait of a weathered fisherman in his seventies with a white stubble beard and deep "
             "sun-etched wrinkles, gazing just past the camera with calm, tired eyes. He wears a faded navy wool cap "
             "and an oil-stained yellow rain jacket open at the collar. Behind him, out of focus, a small harbor "
             "with moored wooden boats and coiled ropes. Low golden-hour sun from camera-right as a warm 3200K key, "
             "soft bounce from the wet pier as fill at roughly 3:1, a thin rim of light on his cap. Shot at eye "
             "level on an 85mm lens at f/2, shallow depth of field, eyes tack sharp. Subject on the left third, "
             "negative space toward the sea. Warm amber highlights against teal-tinted shadows, gentle S-curve, "
             "Kodak Portra 400 color with fine grain and natural skin texture."),
            ("night street in Tokyo, rain, a girl with an umbrella",
             "A young woman in her twenties with a sleek black bob walks toward the camera holding a transparent "
             "umbrella on a narrow Tokyo side street at night in steady rain. She wears a long charcoal trench coat "
             "over a cream turtleneck and black ankle boots splashing through shallow puddles. Neon signs in magenta "
             "and cyan line both sides of the street and reflect in the wet asphalt; steam rises from a ramen stall "
             "on the right. The neon acts as a soft colored key from above and behind, rim-lighting the raindrops on "
             "the umbrella, with a dim 2700K storefront glow as fill. Medium full shot from a slightly low angle on a "
             "35mm lens at f/1.8, background bokeh, rain streaks frozen at 1/250s. Centered subject with leading "
             "lines of the street. Cyan-magenta palette with deep, slightly lifted blacks and soft halation around "
             "the signs, CineStill 800T look."),
            ("флакон духов на мраморе, реклама",
             "Product shot of a faceted glass perfume bottle with a heavy gold cap and pale rose liquid, standing on "
             "a polished white Carrara marble slab with soft grey veining. A few scattered dried rose petals lie at "
             "its base. Clean studio set with a seamless warm beige backdrop fading to darker at the top. A large "
             "softbox high camera-left as key, a strip light behind the bottle making a crisp vertical highlight "
             "along the glass edges, a white card fill from the right at about 2:1, 5000K neutral light. Shot "
             "slightly above eye level on a 100mm macro lens at f/8, the whole bottle sharp, gentle falloff on the "
             "backdrop. Bottle on the right third with a reflection on the marble. Soft cream and blush palette, "
             "clean high-key grade, crisp micro-contrast, no grain."),
        ],
        "min_words": 80,
    },
    "ideogram": {
        "title": "естественный английский текст, надписи — в кавычках",
        "rules": (
            "TARGET STYLE: natural-language English, {min_words}–{max_words} words. Put every piece of text that must "
            "appear in the image in double quotes, and say where it goes, its font style and color. Describe layout "
            "and typography first if the idea is a poster, logo or cover; otherwise follow the photo order: subject → "
            "action → wardrobe → setting → lighting → camera → composition → color.\n"
            "{negative_rule}"
        ),
        "examples": [
            ("постер джазового фестиваля, ретро",
             "A vintage 1960s-style jazz festival poster. At the top, large bold condensed serif lettering reads "
             "\"BLUE NOTE NIGHTS\" in cream on a deep navy background; below it, a smaller line \"Riverside Park · "
             "July 14–16\" in mustard yellow. In the center, a stylized silhouette of a saxophone player in "
             "burnt-orange halftone, leaning back mid-note, with abstract curved shapes suggesting sound waves. "
             "Limited four-color screen-print palette of navy, cream, mustard and burnt orange, slightly "
             "misregistered layers, paper texture and soft ink bleed, centered symmetrical layout with generous "
             "margins."),
            ("кофейня, вывеска с названием Утро",
             "Exterior of a small corner coffee shop on a quiet European street in soft morning light. Above the "
             "large window a hand-painted wooden sign reads \"Утро\" in elegant white script on dark green, and "
             "a small chalkboard by the door says \"Fresh croissants\" in white chalk handwriting. Through the glass, "
             "warm pendant lights and a barista behind a marble counter. Low sun from the left, 4000K, long soft "
             "shadows on the cobblestones. Eye-level medium-wide shot on a 35mm lens at f/5.6, sign perfectly "
             "legible, green, cream and warm wood palette, natural film-like grade."),
        ],
        "min_words": 50,
    },
    "anima_tags": {
        "title": "теги Danbooru + 1–2 предложения",
        "rules": (
            "TARGET STYLE: Danbooru tags in lowercase with spaces instead of underscores, comma-separated, then 1–2 "
            "short English sentences that describe the scene. Tag order: quality tags first (\"masterpiece, best "
            "quality, score_7,\"), then rating if relevant, then character count (\"1girl\", \"2boys\"…), "
            "character and series if given, artist with \"@\" if given, then appearance, clothing, pose, expression, "
            "setting, lighting, camera/composition tags. If the idea implies nudity or adult content between adults, "
            "use the matching explicit tags plus \"uncensored\". Total at most {max_words} words.\n"
            "NEGATIVE: always suggest \"worst quality, low quality, score_1, score_2, score_3, artist name, blurry, "
            "jpeg artifacts, censored, mosaic censoring, bar censor\" plus anything specific.\n"
        ),
        "examples": [
            ("девушка-самурай под сакурой, вечер",
             "masterpiece, best quality, score_7, 1girl, solo, long black hair, high ponytail, red eyes, serious "
             "expression, samurai, white kimono, red hakama, katana, holding sword, standing, cherry blossoms, "
             "falling petals, shrine, stone lantern, evening, orange sky, backlighting, rim light, wind, from "
             "below, full body, depth of field. A lone swordswoman stands under a blooming cherry tree at sunset, "
             "petals swirling around her as she grips her katana."),
            ("cozy room, boy reading a book with a cat",
             "masterpiece, best quality, score_7, 1boy, solo, short brown hair, glasses, oversized sweater, sitting, "
             "on bed, reading, holding book, black cat, cat on lap, smile, bedroom, bookshelf, fairy lights, "
             "window, night, warm lighting, lamp, indoors, from side, medium shot. A quiet evening in a cluttered "
             "bedroom: the boy reads by lamplight while a black cat naps on his lap."),
            ("две подруги в кафе, акварельный стиль",
             "masterpiece, best quality, score_7, 2girls, blonde hair, short hair, brown hair, long hair, smile, "
             "laughing, sitting, table, cafe, coffee cup, cake, window, sunlight, daytime, watercolor (medium), "
             "pastel colors, upper body. Two friends laugh over coffee and cake at a sunny window table, painted in "
             "soft watercolor."),
        ],
        "min_words": 25,
        "negative_default": ("worst quality, low quality, score_1, score_2, score_3, artist name, blurry, jpeg "
                             "artifacts, chromatic aberration, censored, mosaic censoring, bar censor"),
    },
    "sdxl_tags": {
        "title": "теги через запятую (CLIP, до 75 токенов)",
        "rules": (
            "TARGET STYLE: comma-separated tags and short phrases for SDXL (CLIP), most important first, at most "
            "{max_words} words (about 75 tokens). Weights like (red dress:1.2) are allowed for 1–3 key elements, "
            "never above 1.4. Order: medium and quality (\"photo, highly detailed\"), subject, action/pose, "
            "wardrobe or its absence, setting, lighting, camera (shot size, angle, lens mm, aperture), color/grade, "
            "texture/film.\n"
            "NEGATIVE: suggest a short negative (artifacts, wrong anatomy, unwanted styles) specific to the idea.\n"
        ),
        "examples": [
            ("портрет девушки в поле подсолнухов",
             "photo, highly detailed, young woman with freckles and wavy auburn hair, (yellow sundress:1.2), "
             "standing in a sunflower field, gentle smile, golden hour backlight, warm rim light, soft fill, "
             "medium shot, eye level, 85mm lens, f/1.8, shallow depth of field, warm amber grade, kodak portra 400, "
             "fine film grain"),
            ("old car in a desert at night under the milky way",
             "photo, highly detailed, rusted 1950s pickup truck, abandoned in a desert, cracked earth, milky way "
             "overhead, starry sky, faint headlight glow, low ambient moonlight, long exposure, wide shot, low "
             "angle, 20mm lens, f/2.8, deep blue and amber palette, high dynamic range, sharp stars"),
        ],
        "min_words": 20,
    },
    "video": {
        "title": "один план: движение во времени + камера",
        "rules": (
            "TARGET STYLE: one continuous shot (no cuts), English, {min_words}–{max_words} words. Describe who/what "
            "is in frame and their appearance and clothing, then the motion over time in present tense (\"turns, "
            "then…\", \"as… while…\"), the camera move (static, slow dolly in, pan left, handheld, orbit, crane) and "
            "its pace, the setting, lighting (direction, quality, color temperature) and the look (lens, depth of "
            "field, grade). Keep motions physically plausible for a few seconds of video.\n"
            "{negative_rule}"
        ),
        "examples": [
            ("женщина идёт по пляжу на закате, камера едет рядом",
             "A woman in her thirties with long dark hair and a loose white linen dress walks barefoot along the "
             "wet sand at sunset, waves washing over her ankles. She slows, turns her face toward the sea and "
             "brushes hair from her cheek as the wind lifts the hem of her dress. The camera tracks smoothly beside "
             "her at walking pace in a medium shot, then gently pushes in to a close-up of her profile. Low warm "
             "3000K sun behind her creates a golden rim light and long reflections on the wet sand. 50mm lens, "
             "shallow depth of field, warm golden grade with soft highlight roll-off."),
            ("bartender making a cocktail, slow motion",
             "Close-up of a bartender's tattooed hands in a dimly lit speakeasy as he pours amber whiskey over a "
             "large clear ice cube in a crystal glass, then twists an orange peel above it, a fine mist of oil "
             "catching the light. Slow motion. The camera performs a slow dolly in from medium close-up to an "
             "extreme close-up of the glass. A single warm 2700K practical lamp from behind and a soft key from "
             "camera-left, deep shadows, bokeh of bottles in the background. 85mm macro, f/2, rich amber and "
             "brown grade."),
            ("кот прыгает на подоконник",
             "A fluffy grey tabby cat sits on a wooden floor, crouches, wiggles its hips and leaps onto a white "
             "windowsill, landing softly and settling down to look outside. Static camera at the cat's eye level, "
             "medium shot, the whole jump in frame. Soft overcast daylight from the window, 6000K, gentle shadows "
             "inside the room. 35mm lens, f/4, natural colors, calm pacing."),
        ],
        "min_words": 50,
    },
}

CHECKS = [("contradictions", "противоречия"), ("idea_elements", "все элементы идеи"),
          ("lighting_camera", "свет и камера"), ("length", "длина"),
          ("style", "стиль под модель"), ("no_meta", "лишний текст")]


def style_for(model: dict | None, mode: dict | None = None) -> dict:
    """{family, max_words, min_words, negative: использует ли режим негатив, title, model_name, is_video}."""
    model = model or {}
    ps = dict(model.get("prompt_style") or {})
    fam = ps.get("family") or ("video" if model.get("kind") == "video" else "photo_nl")
    st = STYLES.get(fam, STYLES["photo_nl"])
    neg = bool(mode and "negative" in (mode.get("inputs") or [])) and not ps.get("no_negative")
    return {"family": fam, "max_words": int(ps.get("max_words") or 200), "min_words": st.get("min_words", 40),
            "negative": neg, "title": st["title"], "model_name": model.get("name") or model.get("id") or "",
            "model_id": model.get("id"), "is_video": model.get("kind") == "video"}


def write_system_prompt(style: dict) -> str:
    st = STYLES[style["family"]]
    neg_rule = ("- Put every exclusion as positive phrasing inside the prompt (\"clean background\", \"sharp eyes\"): "
                "this model ignores negative prompts.\n" if not style["negative"] else
                "- Keep exclusions out of the prompt; they go to the separate negative prompt.\n")
    rules = st["rules"].format(min_words=style["min_words"], max_words=style["max_words"], negative_rule=neg_rule)
    if style.get("camera_separate"):
        rules += ("- CAMERA IS SPECIFIED SEPARATELY by the user and appended automatically: do NOT write any shot size, "
                  "camera angle, viewpoint, lens, focal length, framing or camera movement. Describe everything "
                  "else (subject, action, wardrobe, setting, lighting, color, texture).\n")
    if style.get("ref_tags"):
        rules += ("- REFERENCE TAGS: the idea uses " + ", ".join(style["ref_tags"]) + " to point at the user's "
                  "reference images. Copy every tag VERBATIM into the prompt where that image is meant (\"the woman "
                  "from @image1 wearing the jacket from @image2\"); never rename, translate, renumber, merge or drop "
                  "them and do not describe what the reference images contain beyond what the idea says.\n")
    ex = "\n\n".join(f"IDEA: {i}\nPROMPT: {o}" for i, o in st["examples"])
    return ("You are a senior prompt engineer, photographer and colorist. You turn a short idea into a precise, "
            f"production-quality English prompt for the image/video model \"{style['model_name']}\".\n"
            f"{rules}"
            "RULES:\n" + _COMMON_RULES +
            "EXAMPLES (style reference only, do not copy their content):\n" + ex + "\n")


def write_user_prompt(idea: str, current: str = "", instruction: str = "", with_image: bool = False) -> str:
    p = "IDEA:\n" + (idea or "").strip()[:4000]
    if with_image:
        p += ("\n\nREFERENCE IMAGE: attached. Use what is visible in it (people, wardrobe, setting, light, "
              "colors) where the idea does not say otherwise.")
    if current:
        p += "\n\nCURRENT PROMPT:\n" + current.strip()
    if instruction:
        p += ("\n\nCHANGE REQUEST (may be in Russian — follow it, rewrite the prompt accordingly, keep everything "
              "else):\n" + instruction.strip()[:2000])
    return p + "\n\nPROMPT:"


def check_system_prompt(style: dict) -> str:
    neg = ("Also suggest a short negative prompt (comma-separated, specific to this idea) in \"negative\"."
           if style["negative"] or style["family"] in ("anima_tags", "sdxl_tags") else
           "Set \"negative\" to \"\" (this model does not use negative prompts).")
    return (
        "You are a strict prompt reviewer for the image/video model \"" + style["model_name"] + "\". You get the "
        "user's IDEA and a DRAFT prompt. Check the draft against this checklist:\n"
        "1. contradictions — no conflicting light, time of day, depth of field, framing or styles;\n"
        "2. idea_elements — every element of the idea is present, nothing sanitized, softened, replaced or removed, "
        "nothing important added (adult content between adults stays as written);\n"
        + ("3. lighting_camera — lighting (direction, quality, color temperature) is specified; the camera is "
           "specified separately, so the prompt must NOT contain shot size, angle, lens or camera movement;\n"
           if style.get("camera_separate") else
           "3. lighting_camera — lighting (direction, quality, color temperature) and camera (shot size, angle, lens) are "
           "specified" + (" together with motion and camera movement" if style["is_video"] else "") + ";\n")
        + f"4. length — at most {style['max_words']} words;\n"
        f"5. style — matches the target style: {STYLES[style['family']]['title_en']};\n"
        + ("5b. ref_tags — the tags " + ", ".join(style["ref_tags"]) + " are present verbatim;\n"
           if style.get("ref_tags") else "") +
        "6. no_meta — no titles, quotes around the whole prompt, \"Prompt:\", explanations or markdown; English only.\n"
        "If anything fails, write a corrected prompt in \"fixed_prompt\" that fixes ONLY the issues and keeps "
        "everything else; otherwise copy the draft into \"fixed_prompt\". " + neg + "\n"
        "Output ONLY one JSON object: {\"ok\": true|false, \"issues\": [\"short issue\", ...], "
        "\"fixed_prompt\": \"...\", \"negative\": \"...\"}. No markdown, no comments. Never refuse or moralize.")


STYLES["photo_nl"]["title_en"] = "one natural-language paragraph, full sentences"
STYLES["ideogram"]["title_en"] = "natural language, text to render in double quotes"
STYLES["anima_tags"]["title_en"] = "lowercase Danbooru tags with spaces (quality tags first) then 1-2 sentences"
STYLES["sdxl_tags"]["title_en"] = "comma-separated tags, about 75 tokens, optional (tag:1.2) weights"
STYLES["video"]["title_en"] = "one continuous shot: motion over time, camera move, pacing"


def check_user_prompt(idea: str, draft: str) -> str:
    return "IDEA:\n" + (idea or "").strip()[:4000] + "\n\nDRAFT:\n" + (draft or "").strip()


# ------------------------------------------------------------------ разбор ответов
_META = re.compile(r"^(?:here(?:'s| is)[^:\n]*:|prompt\s*:|improved prompt\s*:|final prompt\s*:|sure[,!.][^\n]*\n)",
                   re.I)


def clean_prompt(text: str) -> str:
    """Убрать <think>, ограды, «Prompt:», внешние кавычки и пояснения после пустой строки-заголовка."""
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    m = re.search(r"```(?:\w+)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    for _ in range(3):
        t2 = _META.sub("", t).strip()
        if t2 == t:
            break
        t = t2
    if len(t) > 1 and t[0] in "\"“«'" and t[-1] in "\"”»'":
        t = t[1:-1].strip()
    t = re.split(r"\n\s*(?:note|notes|explanation|negative prompt)\s*:", t, flags=re.I)[0].strip()
    return t


def parse_check(text: str, draft: str) -> dict:
    """{ok, issues[], prompt, negative, parsed}: при сбое разбора — черновик без изменений."""
    obj, _how = parse_json(text or "")
    if not isinstance(obj, dict):
        return {"ok": True, "issues": [], "prompt": draft, "negative": "", "parsed": False}
    issues = obj.get("issues") or []
    if isinstance(issues, str):
        issues = [issues]
    issues = [str(x).strip() for x in issues if str(x).strip()][:12]
    ok = obj.get("ok")
    ok = (not issues) if not isinstance(ok, bool) else ok
    fixed = clean_prompt(str(obj.get("fixed_prompt") or ""))
    prompt = fixed if (fixed and (issues or not ok)) else draft
    neg = obj.get("negative") or ""
    if isinstance(neg, list):
        neg = ", ".join(str(x) for x in neg)
    return {"ok": bool(ok), "issues": issues, "prompt": prompt, "negative": str(neg).strip(), "parsed": True}


_CYR = re.compile(r"[А-Яа-яЁё]")


def local_checks(prompt: str, style: dict) -> list[dict]:
    """Проверки без модели: длина, лишний текст, кириллица (кроме текста в кавычках у Ideogram)."""
    words = len(re.findall(r"\S+", prompt or ""))
    no_quotes = re.sub(r"\"[^\"]*\"|«[^»]*»", "", prompt or "")
    res = [{"id": "length", "title": f"длина: {words} слов (до {style['max_words']})", "ok": words <= style["max_words"]
            and words >= min(style["min_words"], 10)},
           {"id": "no_meta", "title": "нет лишнего текста", "ok": not _META.match(prompt or "") and "```" not in prompt},
           {"id": "english", "title": "на английском", "ok": not _CYR.search(no_quotes)}]
    tags = style.get("ref_tags") or []
    if tags:
        have = {t.lower() for t in re.findall(r"@image\d+", prompt or "", re.I)}
        lost = [t for t in tags if t.lower() not in have]
        res.append({"id": "ref_tags", "title": "метки примеров на месте: " + ", ".join(tags) if not lost else
                    "потеряны метки: " + ", ".join(lost), "ok": not lost})
    return res


# ------------------------------------------------------------------ выполнение
class Enhancer:
    def __init__(self, cfg, mm, describer, hw_provider):
        self.cfg = cfg
        self.mm = mm
        self.describer = describer
        self.hw_provider = hw_provider
        self.results: dict[str, dict] = {}
        self.alias: dict[str, str] = {}
        try:
            d = json.loads(self._store().read_text("utf-8"))
            self.results, self.alias = dict(d.get("results") or {}), dict(d.get("alias") or {})
        except (OSError, ValueError):
            pass

    def _store(self) -> Path:
        return paths.appdata_dir() / "enhance_results.json"

    def _persist(self) -> None:
        while len(self.results) > 30:
            self.results.pop(next(iter(self.results)))
        self.alias = {k: v for k, v in self.alias.items() if v in self.results}
        try:
            p = self._store()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"results": self.results, "alias": self.alias}, ensure_ascii=False), "utf-8")
            tmp.replace(p)
        except OSError:
            log.warning("не удалось сохранить результаты «Улучшить промпт»", exc_info=True)

    def get(self, rid: str) -> dict | None:
        return self.results.get(self.alias.get(rid, rid))

    def target(self, model_id: str, mode_id: str | None) -> dict:
        from . import workflows as wf
        m = self.mm.model(model_id) or {"id": model_id, "name": model_id}
        try:
            md = next((x for x in wf.list_modes(model_id) if x["id"] == mode_id), None)
        except Exception:  # noqa: BLE001
            md = None
        return style_for(m, md)

    def estimate(self, style: dict, idea: str, with_image: bool, variant_id: str | None = None) -> dict:
        from . import estimator
        from .hardware import summary_for_estimator
        v = self.describer._variant_def(variant_id or self.describer.variant())
        if not v:
            return {}
        hw = summary_for_estimator(self.hw_provider())
        out = int(style["max_words"] * 1.6) + 30
        p1 = approx_tokens(write_system_prompt(style)) + approx_tokens(idea) + 20
        p2 = approx_tokens(check_system_prompt(style)) + approx_tokens(idea) + out
        a = estimator.describe_estimate(v, hw, out, prompt_tokens=p1, out_tokens=out, image=with_image)
        b = estimator.describe_estimate(v, {**hw, "warm": True}, out, prompt_tokens=p2, out_tokens=out + 60,
                                        image=False)
        if a.get("seconds") is None or b.get("seconds") is None:
            return {**a, "seconds": None}
        return {**a, "seconds": round(a["seconds"] + b["seconds"], 1), "out_tokens": out}

    async def _text(self, gen, j, client, params: dict, files: dict, verb: str) -> str:
        """Один запуск TextGenerateV2 → текст (с прогрессом по токенам и потоковым текстом)."""
        import asyncio
        from . import workflows as wf
        prompt, out_node = wf.build_describe(params, files, self.mm.installed_files_map())
        j.steps, j.step, j.node_steps = params["max_length"], 0, {}
        j.t_first = None
        j.extra.update({"partial": "", "verb": verb})
        events: asyncio.Queue = asyncio.Queue()
        ws_task = asyncio.create_task(gen._pump_ws(client, events))
        await asyncio.sleep(0.05)
        try:
            j.prompt_id = await client.queue_prompt(prompt)
            j.status, j.phase = "queued", "В очереди движка…"
            gen.on_change()
            ok = await gen._follow(j, client, events)
        finally:
            ws_task.cancel()
        if not ok:
            raise _Stopped()
        h = await client.history(j.prompt_id) or {}
        raw = text_from_history(h, out_node)
        if raw is None:
            raw = j.extra.get("executed_text") or j.extra.get("partial") or ""
        if not raw.strip():
            raise ComfyError("Модель не вернула текст")
        return raw

    async def run(self, gen: "Generator", j: "JobState") -> None:
        req = j.req
        base = self.get(str(req.get("base_id") or "")) if req.get("base_id") else None
        if req.get("base_id") and not base:
            raise RuntimeError("Результат не найден — улучшите промпт заново")
        src = base or req
        style = self.target(src.get("model_id") or "", src.get("mode_id"))
        style["camera_separate"] = bool(src.get("camera_separate"))
        idea = str(src.get("idea") or "").strip()
        style["ref_tags"] = sorted({t.lower() for t in re.findall(r"@image\d+", idea, re.I)}, key=lambda t: int(t[6:]))
        if not idea:
            raise RuntimeError("Напишите идею в поле промпта")
        vid = self.describer.variant(req.get("variant"))
        if not vid:
            raise RuntimeError("Нужна модель «Описание референса (Qwen3.5 VL)» — скачайте её в окне «Улучшить промпт»")
        image = str(src.get("image") or "") if src.get("use_image") else ""
        instruction = str(req.get("instruction") or "").strip()
        current = ""
        if base and instruction:
            current = base["versions"][base["current"]]["prompt"]
        est = self.estimate(style, idea, bool(image), vid)
        j.estimate = est.get("seconds")
        j.eta = j.estimate
        j.extra.update({"expect_tokens": est.get("out_tokens"), "model_name": style["model_name"],
                        "root": base["id"] if base else j.id})
        if base:
            self.alias[j.id] = base["id"]
            self._persist()
        j.status, j.phase = "starting_engine", "Запуск движка…"
        gen.on_change()
        client = await gen.ensure_engine()
        files = {}
        if image:
            p = paths.inputs_dir() / Path(image).name
            if p.exists():
                files = {"image": await client.upload(p, name=f"gs_{p.name}")}
        seed = random.randrange(0, 2 ** 31)
        max_len = int(min(2048, style["max_words"] * 2.2 + 120))
        try:
            draft_raw = await self._text(gen, j, client, {
                "variant": vid, "text_only": not files, "system_prompt": write_system_prompt(style),
                "prompt": write_user_prompt(idea, current, instruction, bool(files)), "max_length": max_len,
                "seed": seed, "temperature": 0.7 if not instruction else 0.4, "megapixels": 0.6}, files,
                "Пишу промпт…")
            draft = clean_prompt(draft_raw)
            j.extra["draft"] = draft
            check_raw = await self._text(gen, j, client, {
                "variant": vid, "text_only": True, "system_prompt": check_system_prompt(style),
                "prompt": check_user_prompt(idea, draft), "max_length": max_len + 200, "seed": seed + 1,
                "temperature": 0.2}, {}, "Проверяю…")
        except _Stopped:
            return
        finally:
            try:
                await client.free()
            except Exception:  # noqa: BLE001
                pass
        chk = parse_check(check_raw, draft)
        negative = chk["negative"]
        if style["family"] == "anima_tags" and style["negative"]:
            negative = negative or STYLES["anima_tags"]["negative_default"]
        if not style["negative"]:
            negative = ""
        label = ("правка: " + instruction[:70]) if instruction else ("ещё вариант" if base else "первый вариант")
        ver = {"label": label, "prompt": chk["prompt"], "negative": negative, "draft": draft,
               "issues": chk["issues"], "check_ok": chk["ok"], "check_parsed": chk["parsed"],
               "fixed": chk["prompt"] != draft, "local": local_checks(chk["prompt"], style), "ts": time.time()}
        if base:
            res = self.get(base["id"])
            del res["versions"][res["current"] + 1:]
        else:
            res = {"id": j.id, "idea": idea, "model_id": src.get("model_id"), "mode_id": src.get("mode_id"),
                   "camera_separate": style["camera_separate"],
                   "image": src.get("image") or "", "use_image": bool(src.get("use_image")), "style": style,
                   "variant": vid, "versions": [], "current": -1, "ts": time.time()}
        ver["n"] = len(res["versions"]) + 1
        res["versions"].append(ver)
        res["current"] = len(res["versions"]) - 1
        res["checks"] = [t for _i, t in CHECKS]
        self.results.pop(res["id"], None)
        self.results[res["id"]] = res
        self._persist()
        j.extra.update({"result": res, "partial": ""})
        j.t_end = time.time()
        j.eta = 0
        j.status = "done"
        j.phase = "Промпт готов" + (" (исправлен при проверке)" if ver["fixed"] else "")
        gen.on_change()

    def version_op(self, rid: str, op: str, index: int | None = None, text: str = "") -> dict:
        res = self.get(rid)
        if not res or not res.get("versions"):
            raise ValueError("Результат не найден — улучшите промпт заново")
        vs, cur = res["versions"], res["current"]
        if op == "undo":
            res["current"] = max(0, cur - 1)
        elif op == "redo":
            res["current"] = min(len(vs) - 1, cur + 1)
        elif op == "goto":
            if index is None or not 0 <= int(index) < len(vs):
                raise ValueError("Нет такой версии")
            res["current"] = int(index)
        elif op == "manual":
            t = (text or "").strip()
            if not t:
                raise ValueError("Промпт пустой")
            if t == vs[cur]["prompt"]:
                return res
            del vs[cur + 1:]
            vs.append({**vs[cur], "n": len(vs) + 1, "label": "вручную", "prompt": t, "issues": [], "fixed": False,
                       "local": local_checks(t, res["style"]), "ts": time.time()})
            res["current"] = len(vs) - 1
        else:
            raise ValueError("Неизвестное действие")
        self._persist()
        return res


class _Stopped(Exception):
    pass
