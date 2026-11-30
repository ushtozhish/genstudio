"""Скриншоты «Камеры» (1440 и 420, проверка обрезанного текста) + проверка геометрии 3D-вида: вершина оранжевого конуса
и корпус камеры — в точке рабочей камеры, ось конуса и объектив — вдоль её взгляда, цель — в центре кадра PIP.
Проверяется на всех пресетах, после облёта мышью/пальцем и во время проигрывания движения.
Запуск: dev-сервер на :8199 (tests/run_dev.py), затем python tests/screens_camera.py <папка>."""
import json, sys, re
from pathlib import Path
from playwright.sync_api import sync_playwright
src = open(Path(__file__).with_name("screens.py"), encoding="utf-8").read()
CHECK = re.search(r'CHECK = """(.*?)"""', src, re.S).group(1)
BASE = "http://127.0.0.1:8199"
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
problems = {}
geo_fail = []
GEO_N = [0]


def jsclick(pg, sel):
    """Клик из страницы: липкий подвал «Создать» может перекрывать чип у края прокрутки."""
    pg.locator(sel).first.evaluate("e => e.click()")


def geo(pg, label, pan=False):
    """Вершина конуса == камера, ось == взгляд PIP, цель в центре кадра (кроме панорамы)."""
    c = pg.evaluate("CAM.view ? CAM.view.check() : null")
    if c is None:
        geo_fail.append((label, "нет CAM.view")); return
    GEO_N[0] += 1
    bad = []
    if c["apexErr"] > 1e-4: bad.append(f"вершина конуса не в камере ({c['apexErr']:.4f} м)")
    if c["bodyErr"] > 1e-4: bad.append(f"корпус не в камере ({c['bodyErr']:.4f} м)")
    if c["axisDot"] < 0.9999: bad.append(f"ось конуса не по взгляду (cos {c['axisDot']:.5f})")
    if c["lensAhead"] < 0.99: bad.append(f"объектив не смотрит вперёд (cos {c['lensAhead']:.4f})")
    if not pan and c["targetDot"] < 0.9999: bad.append(f"камера смотрит мимо цели (cos {c['targetDot']:.5f})")
    if not pan and max(abs(v) for v in c["targetNdc"]) > 1e-3: bad.append(f"цель не в центре PIP {c['targetNdc']}")
    if bad: geo_fail.append((label, bad))
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--no-first-run", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
    for w, hgt, touch in ((1440, 1000, False), (420, 860, True)):
        ctx = b.new_context(viewport={"width": w, "height": hgt}, has_touch=touch, is_mobile=touch)
        pg = ctx.new_page()
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and errs.append(m.text))
        def shot(name, sel="#camWrap"):
            pg.evaluate(f"document.querySelector({json.dumps(sel)}).scrollIntoView({{block:'start'}})"); pg.wait_for_timeout(500)
            pg.screenshot(path=str(OUT / f"{name}_{w}.png"))
            bad = pg.evaluate(CHECK)
            if bad or errs:
                problems[f"{name}@{w}"] = {"layout": bad[:15], "js": errs[:5]}
            errs.clear()
        pg.goto(BASE + "/#create"); pg.wait_for_timeout(1800)
        pg.select_option("#modelSelect", "wan22_ti2v_5b"); pg.wait_for_timeout(600)       # видео-модель: проверяются и движения
        pg.evaluate("document.querySelector('#modeTabs button[data-mode=t2v]').click()"); pg.wait_for_timeout(600)  # режим без картинки-кадра
        pg.fill("#prompt", "девушка в красном платье на крыше вечером")
        pg.evaluate("document.querySelector('#camWrap').open = true"); pg.wait_for_timeout(1500)
        pg.evaluate("(() => { const c = F.camera; for (const k of Object.keys(c)) delete c[k]; Object.assign(c, {...CAM.info.default}); CAM.view && CAM.view.setState(c); camBuildControls(); camChanged(); })()")
        pg.wait_for_timeout(400)
        jsclick(pg, "#camEnabled"); pg.wait_for_timeout(600)
        shot("cam_person"); geo(pg, f"default@{w}")
        shot("cam_caption", "#prompt")
        # жест: перетаскивание (мышь или палец) меняет азимут
        before = pg.evaluate("F.camera.az")
        box = pg.locator(".cam-view canvas").bounding_box()
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        if touch:
            cdp = ctx.new_cdp_session(pg)
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": cx, "y": cy}]})
            for i in range(1, 8):
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": cx - 12 * i, "y": cy}]})
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            # щипок двумя пальцами — расстояние
            d0 = pg.evaluate("F.camera.dist")
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": cx - 20, "y": cy, "id": 1}, {"x": cx + 20, "y": cy, "id": 2}]})
            for i in range(1, 6):
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": cx - 20 - 10 * i, "y": cy, "id": 1}, {"x": cx + 20 + 10 * i, "y": cy, "id": 2}]})
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            pg.wait_for_timeout(300)
            print("pinch dist", d0, "->", pg.evaluate("F.camera.dist"))
        else:
            pg.mouse.move(cx, cy); pg.mouse.down(); pg.mouse.move(cx - 80, cy - 30, steps=8); pg.mouse.up()
            pg.mouse.move(cx, cy); pg.mouse.wheel(0, 300)
        pg.wait_for_timeout(400)
        print(w, "az", before, "->", pg.evaluate("F.camera.az")); geo(pg, f"после жеста@{w}")
        # все пресеты по очереди (кроме «что в кадре» — их тоже): после каждого — проверка геометрии
        for grp in ("Что в кадре", "Крупность", "Ракурс", "Сторона", "Объектив"):
            n = pg.locator(f".cam-group:has-text('{grp}') .chipbtn").count()
            for i in range(n):
                b_ = pg.locator(f".cam-group:has-text('{grp}') .chipbtn").nth(i)
                if b_.is_disabled():
                    geo_fail.append((f"{grp}: чип недоступен в t2v@{w}", b_.inner_text())); continue
                t_ = b_.inner_text(); b_.evaluate("e => e.click()"); pg.wait_for_timeout(650)
                geo(pg, f"{grp}: {t_}@{w}")
        pg.evaluate("(() => { const c = F.camera; const en = c.enabled; for (const k of Object.keys(c)) delete c[k]; Object.assign(c, {...CAM.info.default, enabled: en}); CAM.view && CAM.view.setState(c); camBuildControls(); camChanged(); })()")
        pg.wait_for_timeout(600)
        jsclick(pg, ".cam-group:has-text('Крупность') >> text=Крупный (CU)"); pg.wait_for_timeout(900)
        jsclick(pg, ".cam-group:has-text('Ракурс') >> text=снизу"); pg.wait_for_timeout(900)
        jsclick(pg, ".cam-group:has-text('Сторона') >> text=3/4 слева"); pg.wait_for_timeout(900)
        shot("cam_preset")
        jsclick(pg, ".cam-group:has-text('Что в кадре') >> text=Двое"); pg.wait_for_timeout(300)
        jsclick(pg, ".cam-group:has-text('Крупность') >> text=Общий (FS)"); pg.wait_for_timeout(900)
        shot("cam_two")
        jsclick(pg, ".cam-group:has-text('Что в кадре') >> text=Предмет"); pg.wait_for_timeout(300)
        jsclick(pg, ".cam-group:has-text('Ракурс') >> text=птичий полёт"); pg.wait_for_timeout(900)
        shot("cam_object")
        jsclick(pg, ".cam-video >> text=наезд"); pg.wait_for_timeout(500)
        jsclick(pg, "#camPlay")
        for k in range(5):
            pg.wait_for_timeout(250); geo(pg, f"проигрывание наезда t{k}@{w}")
        shot("cam_video", ".cam-video")
        pg.wait_for_timeout(3000)
        for mv in ("облёт влево", "кран вверх", "панорама влево"):
            loc = pg.locator(f".cam-video >> text={mv}")
            if loc.count():
                loc.first.click(); pg.wait_for_timeout(300); jsclick(pg, "#camPlay")
                for k in range(4):
                    pg.wait_for_timeout(300); geo(pg, f"{mv} t{k}@{w}", pan=mv.startswith("панорама"))
                pg.wait_for_timeout(2500)
        print(w, "caption:", pg.evaluate("document.querySelector('#camCaption').innerText"))
        ctx.close()
    b.close()
print(f"геометрия: проверок {GEO_N[0]}, ошибок {len(geo_fail)}")
for g in geo_fail[:20]: print("  GEO", g)
print(json.dumps(problems, ensure_ascii=False, indent=1) if problems else "OK: проблем не найдено")
sys.exit(1 if geo_fail or problems else 0)
