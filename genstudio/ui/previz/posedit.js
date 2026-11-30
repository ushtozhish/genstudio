// «Сцена» → поза персонажа: выберите человека → точки суставов на виде камеры. Щелчок по точке — сустав выбран:
// кольцо вокруг (тянуть по кругу — главный поворот), ползунки ниже (на телефоне — касание точки + ползунки).
// Кисть/стопа — тянуть саму точку: рука/нога решается IK, у поверхности предмета прилипает к ней.
// Пресеты, «Мужчина/Женщина», телосложение, «Отразить», «Сбросить»; отмена — общей кнопкой «↶ Отменить» превиза.
(function () {
  "use strict";
  const PV = window.__PV, PK = window.GSPose;
  if (!PV || !PK) return;
  const T = window.THREE, view = document.getElementById("view"), insp = document.getElementById("insp");
  const ST = { joint: null };
  const $h = (tag, attrs, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) { if (v == null || v === false) continue; if (k.startsWith("on")) e[k] = v; else if (k === "text") e.textContent = v; else e.setAttribute(k, v === true ? "" : v); }
    for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : document.createTextNode(String(k)));
    return e;
  };
  const person = () => { const t = PV.selected(); return t && PV.S.sel && PV.S.sel.type === "obj" && t.kind === "person" ? t : null; };
  const poseOf = (o) => (o.pose ? PK.normPose(o.pose) : PK.fromLegacy(o));
  function commit(o, p, rebuild) {
    o.pose = PK.normPose(p);
    if (o.keys && o.keys.length) o.keys = [];          // кадры: поза одна, анимации нет
    PV.save(); PV.update();
    if (rebuild !== false) panel();
  }
  // ---------- суставы: группа параметров, главный параметр для кольца
  const DOTS = {
    head: ["head", "yaw"], chest: ["spine", "twist"], pelvis: ["root", "pitch"],
    shoulderL: ["armL", "pitch"], elbowL: ["armL", "elbow"], wristL: ["armL", "ik"],
    shoulderR: ["armR", "pitch"], elbowR: ["armR", "elbow"], wristR: ["armR", "ik"],
    hipL: ["legL", "pitch"], kneeL: ["legL", "knee"], ankleL: ["legL", "ik"],
    hipR: ["legR", "pitch"], kneeR: ["legR", "knee"], ankleR: ["legR", "ik"],
  };
  const NAMES = { head: "голова", chest: "корпус", pelvis: "всё тело", shoulderL: "левое плечо", elbowL: "левый локоть", wristL: "левая кисть",
    shoulderR: "правое плечо", elbowR: "правый локоть", wristR: "правая кисть", hipL: "левое бедро", kneeL: "левое колено", ankleL: "левая стопа",
    hipR: "правое бедро", kneeR: "правое колено", ankleR: "правая стопа" };
  const lim = (grp, k) => (grp === "root" ? PK.LIMITS.root : grp === "spine" ? PK.LIMITS.spine : grp === "head" ? PK.LIMITS.head : grp.startsWith("arm") ? PK.LIMITS.arm : PK.LIMITS.leg)[k];

  // ---------- мир ↔ фигура
  const evalNow = (o) => PV.evalObj(o, PV.S.T);
  function worldJoints(o) {
    const e = evalNow(o), P = PV.rigPose(Object.assign({}, e, { pose: o.pose }), PV.S.T, 0, 0), out = {};
    for (const [k, l] of Object.entries(P.joints)) out[k] = PV.rigToWorld(e, l);
    return out;
  }
  const toThree = (w) => new T.Vector3(w.x, w.z, -w.y);
  function screenOf(w) {
    const cam = PV.tcam; if (!cam) return null;
    const v = toThree(w), c = v.clone().applyMatrix4(cam.matrixWorldInverse); if (c.z > -0.05) return null;
    v.project(cam);
    return { x: (v.x + 1) / 2 * view.clientWidth, y: (1 - v.y) / 2 * view.clientHeight };
  }
  // точка под курсором на плоскости, параллельной кадру, через мировую точку w
  function rayToPlane(px, py, w) {
    const cam = PV.tcam, ndc = new T.Vector2(px / view.clientWidth * 2 - 1, -(py / view.clientHeight * 2 - 1));
    const rc = new T.Raycaster(); rc.setFromCamera(ndc, cam);
    const n = new T.Vector3(); cam.getWorldDirection(n);
    const pl = new T.Plane().setFromNormalAndCoplanarPoint(n, toThree(w)), hit = new T.Vector3();
    if (!rc.ray.intersectPlane(pl, hit)) return null;
    return { x: hit.x, y: -hit.z, z: hit.y };
  }
  // прилипание кисти/стопы к верху/краю предмета
  function snap(w, foot) {
    let best = null;
    for (const o of PV.sceneAt(PV.S.T)) {
      if (o.kind === "person" || o.w > 20 || o.d > 20) continue;
      const az = o.az * Math.PI / 180, dx = w.x - o.x, dy = w.y - o.y;
      const lx = dx * Math.cos(az) - dy * Math.sin(az), ly = dx * Math.sin(az) + dy * Math.cos(az);
      const top = (o.dz || 0) + o.h, ex = Math.max(0, Math.abs(lx) - o.w / 2), ey = Math.max(0, Math.abs(ly) - o.d / 2);
      const d = Math.hypot(ex, ey, w.z - top);
      if (d < 0.14 && (!best || d < best.d)) best = { d, z: top + (foot ? 0.035 : 0.03), o };
    }
    if (best) { w.z = best.z; return best.o; }
    if (w.z < 0.03) w.z = 0.03;
    return null;
  }

  // ---------- точки на виде камеры
  const layer = $h("div", { class: "gs-joints", "aria-label": "Суставы" });
  view.append(layer);
  const ring = $h("div", { class: "gs-ring", hidden: true, title: "Тяните по кругу — поворот сустава" });
  layer.append(ring);
  const dots = {};
  for (const k of Object.keys(DOTS)) {
    const d = $h("button", { class: "gs-dot" + (DOTS[k][1] === "ik" ? " ik" : ""), type: "button", title: NAMES[k], "data-j": k });
    d.addEventListener("pointerdown", (e) => onDotDown(e, k));
    layer.append(d); dots[k] = d;
  }
  let drag = null;
  function onDotDown(e, k) {
    e.preventDefault(); e.stopPropagation();
    const o = person(); if (!o) return;
    ST.joint = k; panel();
    if (DOTS[k][1] !== "ik") return;            // обычный сустав — кольцо и ползунки
    drag = { k, o, id: e.pointerId, moved: false };
    e.target.setPointerCapture(e.pointerId);
  }
  function onRingDown(e) {
    e.preventDefault(); e.stopPropagation();
    const o = person(); if (!o || !ST.joint) return;
    const r = ring.getBoundingClientRect(), cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    drag = { ring: true, o, cx, cy, a0: Math.atan2(e.clientY - cy, e.clientX - cx), p0: poseOf(o), id: e.pointerId };
    ring.setPointerCapture(e.pointerId);
  }
  ring.addEventListener("pointerdown", onRingDown);
  window.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    e.preventDefault();
    const o = drag.o;
    if (drag.ring) {
      const [grp, key] = DOTS[ST.joint];
      let da = (Math.atan2(e.clientY - drag.cy, e.clientX - drag.cx) - drag.a0) * 180 / Math.PI;
      da = ((da + 540) % 360) - 180;
      const p = JSON.parse(JSON.stringify(drag.p0)), [a, b] = lim(grp, key);
      p[grp][key] = Math.max(a, Math.min(b, drag.p0[grp][key] + da * (grp.endsWith("R") && key === "pitch" ? 1 : 1)));
      o.pose = PK.normPose(p); PV.update(); syncSliders();
      return;
    }
    // IK: кисть/стопа к точке под курсором
    const k = drag.k, w = worldJoints(o)[k], vr = view.getBoundingClientRect();
    const hit = rayToPlane(e.clientX - vr.left, e.clientY - vr.top, w); if (!hit) return;
    const on = snap(hit, k.startsWith("ankle"));
    const e2 = evalNow(o), loc = PV.rigToLocal(e2, hit);
    const seat = o.pose && o.pose.sit && PV.obj(o.pose.sit);
    o.pose = PK.ik(poseOf(o), DOTS[k][0], new T.Vector3(loc.x, loc.y, loc.z), seat ? { seatY: (seat.dz || 0) + seat.h - (e2.dz || 0) } : {});
    drag.moved = true; drag.on = on;
    PV.update(); syncSliders();
  });
  window.addEventListener("pointerup", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const o = drag.o, on = drag.on; drag = null;
    commit(o, o.pose, false); syncSliders();
    if (on) PV.say(`Прилипло к «${on.tag || on.label}».`);
  });

  function placeDots() {
    const o = person();
    layer.hidden = !o || (document.querySelector('[data-mon="cam"]') && document.querySelector(".planbox:not([hidden])"));
    if (!o || layer.hidden) { requestAnimationFrame(placeDots); return; }
    const W = worldJoints(o);
    for (const [k, d] of Object.entries(dots)) {
      const p = W[k] && screenOf(W[k]);
      d.hidden = !p; if (!p) continue;
      d.style.left = p.x + "px"; d.style.top = p.y + "px"; d.classList.toggle("on", k === ST.joint);
    }
    const sel = ST.joint && dots[ST.joint] && !dots[ST.joint].hidden && DOTS[ST.joint][1] !== "ik";
    ring.hidden = !sel;
    if (sel) { ring.style.left = dots[ST.joint].style.left; ring.style.top = dots[ST.joint].style.top; }
    requestAnimationFrame(placeDots);
  }
  requestAnimationFrame(placeDots);

  // ---------- панель «Поза» во вкладке «Объект»
  let box = null, sliders = [];
  function syncSliders() { const o = person(); if (!o) return; const p = poseOf(o); for (const s of sliders) s(p); }
  function slider(o, grp, key) {
    const [a, b] = lim(grp, key), p0 = poseOf(o);
    const rng = $h("input", { type: "range", min: a, max: b, step: 1, value: Math.round(p0[grp][key]), "aria-label": `${PK.JOINT_TITLES[grp]}: ${PK.PARAM_TITLES[key]}` });
    const num = $h("input", { type: "number", min: a, max: b, step: 1, value: Math.round(p0[grp][key]) });
    const set = (v) => { const p = poseOf(o); p[grp][key] = +v; o.pose = PK.normPose(p); PV.update(); rng.value = num.value = Math.round(o.pose[grp][key]); };
    rng.oninput = () => set(rng.value); num.oninput = () => set(num.value);
    rng.onchange = num.onchange = () => commit(o, o.pose, false);
    sliders.push((p) => { if (document.activeElement !== num) { rng.value = num.value = Math.round(p[grp][key]); } });
    return $h("div", { class: "rng" }, $h("div", { class: "lab" }, $h("span", { text: PK.PARAM_TITLES[key] }), $h("span", { text: `${a}…${b}°` })), rng, num);
  }
  function panel() {
    const o = person();
    if (box) { box.remove(); box = null; }
    sliders = [];
    if (!o || !insp) return;
    const p = poseOf(o);
    const grp = ST.joint ? DOTS[ST.joint][0] : "armR";
    const groups = ["root", "spine", "head", "armL", "armR", "legL", "legR"];
    const chip = (t, on, fn, title) => $h("button", { type: "button", class: "small" + (on ? " on" : ""), onclick: fn, title }, t);
    const props = PV.S.objects.filter((x) => x.kind !== "person" && x.w < 20 && x.d < 20);
    const seatSel = $h("select", { "aria-label": "Сидит на", onchange: (e) => { const q = poseOf(o); q.sit = e.target.value; commit(o, q); } },
      $h("option", { value: "" }, "— на полу / стоит —"), props.map((x) => { const op = $h("option", { value: x.id }, x.label || x.tag); if (p.sit === x.id) op.selected = true; return op; }));
    box = $h("div", { class: "sec gs-pose" },
      $h("h3", { text: "Поза" }),
      $h("div", { class: "btnrow" },
        chip("Мужчина", p.sex === "male", () => { const q = poseOf(o); q.sex = "male"; commit(o, q); }),
        chip("Женщина", p.sex === "female", () => { const q = poseOf(o); q.sex = "female"; commit(o, q); })),
      (() => {
        const r = $h("input", { type: "range", min: 0, max: 1, step: 0.05, value: p.build, "aria-label": "Телосложение" });
        r.onchange = () => { const q = poseOf(o); q.build = +r.value; commit(o, q); };
        return $h("div", { class: "rng" }, $h("div", { class: "lab" }, $h("span", { text: "Телосложение" }), $h("span", { text: "худой — плотный" })), r, $h("span"));
      })(),
      $h("div", { class: "gs-presets" }, Object.entries(PK.PRESETS).map(([k, [t]]) =>
        chip(t, p.preset === k, () => { const q = PK.presetPose(k, poseOf(o)); if (k === "sit_chair" && !q.sit) { const ch = props.find((x) => /chair|stool|стул|табурет|скам|bench|кресл/i.test(`${x.tag} ${x.label}`)); if (ch) q.sit = ch.id; } commit(o, q); }))),
      $h("label", { class: "f" }, $h("span", { text: "Сидит на (сиденье — верх предмета)" }), seatSel),
      $h("div", { class: "btnrow" },
        chip("Отразить Л ↔ П", false, () => commit(o, PK.mirror(poseOf(o))), "Поменять левую и правую стороны позы"),
        chip("Левая → правая", false, () => { const q = poseOf(o); q.armR = { ...q.armL }; q.legR = { ...q.legL }; commit(o, q); }, "Правая рука и нога — как левые (симметрично)"),
        chip("Сбросить позу", false, () => commit(o, PK.presetPose("stand", poseOf(o))))),
      $h("p", { class: "hint", text: "На виде камеры: точки — суставы. Щёлкните точку: кольцо вокруг — тянуть по кругу; ниже ползунки. Кисть и стопу тяните прямо за точку — рука/нога согнётся сама (у края стола или сиденья прилипнет). Отмена — «↶ Отменить»." }),
      $h("div", { class: "gs-joint-pick" }, groups.map((g) => chip(PK.JOINT_TITLES[g], g === grp, () => { ST.joint = Object.keys(DOTS).find((k) => DOTS[k][0] === g && DOTS[k][1] !== "ik"); panel(); }))),
      $h("div", { class: "gs-sliders" }, Object.keys(p[grp]).filter((k) => typeof p[grp][k] === "number").map((k) => slider(o, grp, k))));
    insp.append(box);
  }
  // панель появляется при выборе персонажа (инспектор превиза пересобирается — следим)
  new MutationObserver(() => { if (box && !insp.contains(box)) { box = null; } if (!box && person()) panel(); if (!person()) ST.joint = null; }).observe(insp, { childList: true });
  window.GSPoseEdit = { panel, worldJoints, get joint() { return ST.joint; }, set joint(v) { ST.joint = v; panel(); } };
  panel();
})();
