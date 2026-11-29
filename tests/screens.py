"""Скриншоты UI (headless Chromium через Playwright) + проверка, что текст кнопок не обрезан."""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8199"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/shots")
STEPS = sys.argv[3].split(",") if len(sys.argv) > 3 else ["wizard"]
OUT.mkdir(parents=True, exist_ok=True)
CHECK = """() => {
  const bad = [];
  for (const el of document.querySelectorAll('button, .btn, .badge, .tab, .pill, label, select, .seg button')) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || el.closest('.hidden')) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    if (el.scrollWidth > el.clientWidth + 2 && el.tagName !== 'SELECT') bad.push(['overflowX', el.textContent.trim().slice(0, 60), el.scrollWidth, el.clientWidth]);
    if (el.scrollHeight > el.clientHeight + 2 && cs.overflow !== 'visible') bad.push(['overflowY', el.textContent.trim().slice(0, 60)]);
    if (r.right > window.innerWidth + 1) bad.push(['offscreen', el.textContent.trim().slice(0, 60), Math.round(r.right), window.innerWidth]);
  }
  if (document.documentElement.scrollWidth > window.innerWidth + 1) bad.push(['page-hscroll', document.documentElement.scrollWidth]);
  return bad;
}"""

problems = {}
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--disable-background-networking", "--disable-sync", "--no-first-run"])
    for w, hgt in ((1440, 900), (420, 860)):
        pg = b.new_page(viewport={"width": w, "height": hgt})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        for step in STEPS:
            name, _, action = step.partition(":")
            url = BASE + "/#" + (action or name)
            pg.goto("about:blank")
            pg.goto(url)
            pg.wait_for_timeout(1800)
            if name.startswith("wizard"):
                n = int(name[6:] or 0)
                for _ in range(n):
                    if pg.is_disabled("#wzNext"):
                        break
                    pg.click("#wzNext")
                    pg.wait_for_timeout(900)
            if name == "generating":
                pg.fill("#prompt", "медленный проезд камеры по ночному городу, неон, дождь")
                pg.keyboard.press("Control+Enter"); pg.wait_for_timeout(2500)
            if name == "lightbox":
                pg.click("#pvZoom"); pg.wait_for_timeout(600)
            if name == "modal":
                pg.click("#customAdd"); pg.wait_for_timeout(600)
            if name == "bake":   # «Модели» → «Вшить LoRA в модель…»
                pg.click("#bakeOpen"); pg.wait_for_timeout(1200)
                if pg.locator(".bake-lora input[type=checkbox]").count():
                    pg.locator(".bake-lora input[type=checkbox]").first.check(); pg.wait_for_timeout(900)
            if name == "folder":
                pg.click("#extraAdd"); pg.wait_for_timeout(600)
            f = OUT / f"{name}_{w}.png"
            pg.screenshot(path=str(f), full_page=name not in ("generating",))
            bad = pg.evaluate(CHECK)
            if bad or errs:
                problems[f"{name}@{w}"] = {"layout": bad[:15], "js": errs[:5]}
            errs.clear()
        pg.close()
    b.close()
print(json.dumps(problems, ensure_ascii=False, indent=1) if problems else "OK: проблем не найдено")
