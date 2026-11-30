"""Порт «Превиз Омни» (артефакт claude.ai) во вкладку «Сцена» GenStudio.

Источник — tools/previz_src/previz_omni.html (как опубликован, без правок). Скрипт делает:
  genstudio/ui/previz/index.html — разметка и стили превиза + наши стили; без Google Fonts и CDN;
  genstudio/ui/previz/app.js     — код превиза с небольшими заплатками (ниже, каждая проверяется);
Рядом лежат рукописные boot.js (three.js r187 из vendor/ → window.THREE, затем host.js и app.js) и host.js
(замена window.claude.use: db → /api/scene/*, mcp host:previz-files → /api/scene/files/*, downloads → рабочая папка,
comments → нет). Обновили превиз — положите новый previz_omni.html и запустите: python tools/port_previz.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "tools" / "previz_src" / "previz_omni.html"
OUT = ROOT / "genstudio" / "ui" / "previz"

# (что, на что, пояснение) — строка должна встретиться ровно один раз
APP_PATCHES = [
    ("renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});",
     "renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true}); "
     "renderer.outputColorSpace=THREE.LinearSRGBColorSpace;",
     "r187: вывод как в r128 (без sRGB-преобразования), цвета превиза не меняются"),
    ("new THREE.HemisphereLight('#cdd9e2','#545a5f',0.6)", "new THREE.HemisphereLight('#cdd9e2','#545a5f',0.6*Math.PI)",
     "r155+: физические единицы света — яркость как в r128"),
    ("sunL=new THREE.DirectionalLight('#ffe0b2',1.5);", "sunL=new THREE.DirectionalLight('#ffe0b2',1.5*Math.PI);",
     "то же для солнца"),
    ("function save(){clearTimeout(saveTimer);saveTimer=setTimeout(()=>{try{localStorage.setItem(KEY,JSON.stringify(S));}catch(e){}},250);}",
     "function save(){clearTimeout(saveTimer);saveTimer=setTimeout(()=>{try{localStorage.setItem(KEY,JSON.stringify(S));}catch(e){}},250);"
     "window.__gsChanged&&window.__gsChanged();}",
     "автосохранение блока в проект (host.js)"),
    ("say(`Сцена сохранена ${stamp(now)}. Напишите в чат, что поменяли.`);", "say(`Сцена сохранена ${stamp(now)}.`);",
     "нет чата"),
    ("'<p class=\"empty\">Блоков пока нет. Напишите сценарий в чате — Claude разложит его здесь на блоки до 10 с.</p>'",
     "'<p class=\"empty\">Блоков пока нет — нажмите «+ Блок» и напишите текст блока (до 10 с).</p>'",
     "нет Claude"),
    ("· ${c.from==='claude'?'Claude':'вы'}`", "`", "без «Claude/вы»"),
    ("function buildMesh(o){",
     "function buildMesh(o){\n"
     "  if(o.kind==='person'&&window.GSPose){const g=new THREE.Group(), b=window.GSPose.mesh(o); g.add(b); g.userData.body=b; b.userData.rig={gs:true}; return g;}",
     "персонаж — позируемый манекен GenStudio (posekit.js)"),
    ("function poseRig(b,o){",
     "function gsSeat(o){const so=o.pose&&o.pose.sit&&obj(o.pose.sit); return so?{seatY:(so.dz||0)+so.h-(o.dz||0)}:{};}\n"
     "function poseRig(b,o){\n  if(b.userData.rig&&b.userData.rig.gs){window.GSPose.update(b,o,gsSeat(o));return;}",
     "поза манекена из o.pose (сиденье — o.pose.sit)"),
    ("function rigPose(o,t,k,ph){",
     "function rigPose(o,t,k,ph){\n  if(o.kind==='person'&&window.GSPose) return window.GSPose.rigP(o,gsSeat(o));",
     "суставы персонажа (поза → слова, карта позы) — из манекена"),
    ("    const sig=[o.kind,o.w,o.d,o.h,o.color].join('|');",
     "    const sig=[o.kind,o.w,o.d,o.h,o.color,o.pose?o.pose.sex+':'+o.pose.build:''].join('|');",
     "смена пола/телосложения пересобирает фигуру"),
    ("    ${person?`<div class=\"f\"><span>Поза</span>",
     "    ${person&&!window.GSPose?`<div class=\"f\"><span>Поза</span>",
     "старые «Поза / Наклон / Рост в позе» скрыты — поза задаётся манекеном"),
    ("function camState(c,t){\n  c=camBase(c,t);",
     "function camState(c,t){\n  if(window.__GS_STILLS) t=c.t0;\n  c=camBase(c,t);",
     "кадры: камера неподвижна — её начальное положение (старые проекты с движением открываются)"),
    ("function render3D(){\n  const c=viewCam(); if(!c) return;",
     "function render3D(){\n  const c=viewCam(); if(!c) return;\n"
     "  if(window.__GS_STILLS&&!S.montage&&Math.abs(S.T-(c.t0+0.001))>1e-6) S.T=c.t0+0.001;",
     "кадры: сцена — в момент выбранного кадра"),
    ("${txt('Название шота','name',c.name)}", "${txt('Название кадра','name',c.name)}", "шот → кадр"),
    ("<h3>Шот · действие для промта</h3>", "<h3>Кадр · что в кадре (для промпта)</h3>", "шот → кадр"),
    ('    <h3 style="margin-top:6px">Ключи анимации</h3>', '    <div class="gs-anim"><h3 style="margin-top:6px">Ключи анимации</h3>',
     "ключи/отлёт объекта — одним блоком (в кадрах скрыт)"),
    ("<button id=\"pu_go\" class=\"primary\">Добавить отлёт с ${fmt(S.T,2)} с</button>`:''}`;",
     "<button id=\"pu_go\" class=\"primary\">Добавить отлёт с ${fmt(S.T,2)} с</button>`:''}</div>`;",
     "конец блока анимации"),
    ("    P.anchors={head,chest};",
     "    P.anchors={head,chest}; P.joints={pelvis:hip,chest,neck,head,face:radd(head,fwd,HR)};",
     "именованные суставы для «поза → слова» и карт позы"),
    ("    legs.forEach(l=>{bone(l.h,l.kn,0.06*s,'body');",
     "    legs.forEach((l,i)=>{const sx=i?'R':'L'; P.joints['hip'+sx]=l.h; P.joints['knee'+sx]=l.kn; P.joints['ankle'+sx]=l.an; P.joints['foot'+sx]=l.ft;});\n"
     "    legs.forEach(l=>{bone(l.h,l.kn,0.06*s,'body');",
     "суставы ног (sd=+1 — левая сторона персонажа)"),
    ("      if(P.anchors) P.anchors[sd>0?'handL':'handR']=wr;",
     "      if(P.anchors) P.anchors[sd>0?'handL':'handR']=wr;\n"
     "      if(P.joints){const sx=sd>0?'L':'R'; P.joints['shoulder'+sx]=sh; P.joints['elbow'+sx]=el; P.joints['wrist'+sx]=wr;}",
     "суставы рук"),
    ("requestAnimationFrame(()=>{resizeTop();sizeView();fitAll();update();});",
     "requestAnimationFrame(()=>{resizeTop();sizeView();fitAll();update();});\n"
     "// GenStudio: доступ к сцене для «Снять шот», позы → слова, рендера карт управления (host.js, shots.js)\n"
     "window.__PV={get S(){return S;}, set S(v){S=v;}, get CLIPS(){return CLIPS;}, get CUR(){return CUR;}, get META(){return META;},\n"
     "  get renderer(){return renderer;}, get scene(){return scene;}, get tcam(){return tcam;}, get has3D(){return has3D;}, get T(){return S.T;},\n"
     "  camState, camBy, activeCam, sceneAt, evalObj, obj, rigPose, rigMotion, rigActs, rigToWorld, eyePoint, poseWords, vfov, hfov,\n"
     "  lensOf, lensTxt, setupCam, syncMeshes, sizeView, render3D, update, refreshAll, loadClip, omniPrompt, envGlobal, MOVES,\n"
     "  setT, ASPECT, save, say, dir, aimPoint, rigToLocal, selected, buildInspector, refreshAll, get meshCache(){return meshCache;}};",
     "доступ к сцене для GenStudio"),
    ("say('Сцена этого блока повреждена — попросите Claude пересобрать её.');",
     "say('Сцена этого блока повреждена — откройте «JSON сцены» во вкладке «Сцена» и исправьте или соберите заново.');",
     "нет Claude"),
    ("say('Выберите рабочую папку в окне Windows (оно может открыться за окном Claude)…');",
     "say('Выберите рабочую папку в окне Windows…');", "нет Claude"),
    ("(async()=>{ try{CM=(window.claude&&window.claude.use)?await window.claude.use('comments'):null;}catch(e){CM=null;} checkCm(); setInterval(checkCm,20000); })();",
     "CM=null; checkCm();", "комментариев claude.ai нет — без опроса"),
]


PAGE_PATCHES = [
    ('<button id="addCam">Камера</button>', '<button id="addCam">Кадр (камера)</button>', "кнопка «Кадр»"),
    ('<button data-tab="cam" class="on">Камера</button>', '<button data-tab="cam" class="on">Кадр</button>', "вкладка «Кадр»"),
    ('<p class="hint">Набросайте текст как есть — словами или голосом — → «✍ На правку»: Claude перепишет текст по '
     'сценарным нормам прямо здесь (не понравилось — «↶ Мой вариант»). → «🎬 В превиз»: Claude соберёт по тексту сцену — '
     'объекты, движение, камеры, ассеты. «Сохранить сцену» просто сохраняет ваши правки.</p>',
     '<p class="hint">Набросайте текст блока словами или голосом. Сцена и текст сохраняются сами; '
     '«Снять» (справа) ставит шоты блока в очередь GenStudio.</p>',
     "подсказка без Claude"),
    ('      <button data-tab="scene">Сцена</button>',
     '      <button data-tab="scene">Сцена</button>\n      <button data-tab="shots">Снять кадры</button>',
     "вкладка «Снять»: шоты блока → генерации GenStudio"),
    ('    <div class="tab" data-tab="scene" hidden>',
     '    <div class="tab" data-tab="shots" hidden><div id="gsShots" class="gs-shots"></div></div>\n\n'
     '    <div class="tab" data-tab="scene" hidden>',
     "панель вкладки «Снять»"),
]


def _slice(src: str, start: str, end: str) -> str:
    a = src.index(start)
    return src[a:src.index(end, a)]


def engine_module(app: str) -> str:
    """Общий 3D-движок фигур: риг превиза (rigPose/rigIK/buildRig/applyRig) как ES-модуль — им рисует фигуры и
    панель «Камера» на «Создать» (одни и те же манекены в «Сцене» и в «Камере»)."""
    rig = _slice(app, "function rv(", "function rigMotion(")
    ik = _slice(app, "function rigIK(", "function actW(")
    return ("// Сгенерировано tools/port_previz.py из кода «Превиз Omni» — не править руками.\n"
            "import * as THREE from \"../vendor/three/three.module.js\";\n"
            "function M(color,extra){return new THREE.MeshStandardMaterial(Object.assign({color,roughness:.85},extra||{}));}\n"
            + rig + ik +
            "/** Фигура превиза в позе: o = {kind:'person'|'dog'|'bush', h, w, d, color, lean, hf, __acts}; локально x — левая\n"
            " *  сторона фигуры, y — вверх, z — вперёд (как у камеры GenStudio: объект смотрит на +Z). */\n"
            "export function figure(o, t = 0, k = 0, ph = 0) {\n"
            "  const b = new THREE.Group();\n"
            "  if (!buildRig(o, b)) return null;\n"
            "  if (!b.userData.rig.static) applyRig(b, rigPose(o, t, k, ph));\n"
            "  const P = rigPose(o, t, k, ph); if (P.whole) b.rotation.x = P.whole * Math.PI / 180;\n"
            "  b.userData.joints = P.joints || null; return b;\n"
            "}\n"
            "export { rigPose, rigIK, applyRig, buildRig };\n")


def port(src: Path = SRC, out: Path = OUT) -> list[str]:
    html = src.read_text("utf-8")
    m = re.search(r'<script src="https://cdnjs\.cloudflare\.com/ajax/libs/three\.js/r128/three\.min\.js"></script>\s*<script>\n?(.*)</script>',
                  html, re.S)
    if not m:
        raise SystemExit("не найден блок <script> превиза")
    app = m.group(1)
    notes = []
    for a, b, why in APP_PATCHES:
        n = app.count(a)
        if n != 1:
            # «·Claude/вы» и т.п. — заплатка необязательная, если исходник уже другой
            if why in ("без «Claude/вы»",):
                notes.append(f"пропущено ({n}×): {why}")
                continue
            raise SystemExit(f"заплатка «{why}»: строка встречается {n} раз(а)")
        app = app.replace(a, b)
        notes.append("ok: " + why)
    page = html[:m.start()] + '<script type="module" src="boot.js"></script>\n' + html[m.end():]
    page = re.sub(r'<link rel="preconnect"[^>]*>\s*', "", page)
    page = re.sub(r'<link rel="stylesheet" href="https://fonts\.googleapis\.com[^>]*>\s*', "", page)
    page = page.replace("<title>Превиз Omni «Абай»</title>", "<title>Сцена — GenStudio</title>")
    for a, b, why in PAGE_PATCHES:
        if page.count(a) != 1:
            raise SystemExit(f"заплатка страницы «{why}»: строка встречается {page.count(a)} раз(а)")
        page = page.replace(a, b)
        notes.append("ok: " + why)
    page = page.replace("</style>\n\n<div class=\"app\">",
                        "</style>\n<link rel=\"stylesheet\" href=\"genstudio.css\">\n\n<div class=\"app\">", 1)
    if "genstudio.css" not in page:
        raise SystemExit("не нашлось место для genstudio.css")
    if "googleapis" in page or "cdnjs" in page:
        raise SystemExit("остались внешние ссылки")
    out.mkdir(parents=True, exist_ok=True)
    (out / "engine.js").write_text(engine_module(app), "utf-8")
    notes.append("ok: engine.js — риг превиза для панели «Камера»")
    (out / "index.html").write_text(page, "utf-8")
    (out / "app.js").write_text("// Порт «Превиз Omni» (tools/port_previz.py) — не править руками, правки — заплатками в порте.\n"
                                + app.strip() + "\n", "utf-8")
    return notes


if __name__ == "__main__":
    for n in port(Path(sys.argv[1]) if len(sys.argv) > 1 else SRC):
        print(n)
