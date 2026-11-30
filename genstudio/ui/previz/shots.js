// «Сцена» → вкладка «Снять»: каждый шот блока — отдельная генерация GenStudio (локальные модели снимают один шот).
// Промпт шота собирает сервер (/api/scene/shot_prompt): действие шота + внешность (ассеты) + поза и место персонажей
// (суставы рига из 3D) + обстановка блока + кадр/движение камеры (camera.py — те же слова, что в «Камере» на «Создать»).
(function () {
  "use strict";
  const PV = window.__PV, H = window.GSHost, B = window.parent !== window ? window.parent.GSBridge : null;
  const box = document.getElementById("gsShots");
  if (!PV || !box) return;
  const $h = (tag, attrs, ...kids) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) { if (v == null || v === false) continue; if (k.startsWith("on")) e[k] = v; else if (k === "text") e.textContent = v; else e.setAttribute(k, v === true ? "" : v); }
    for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : document.createTextNode(String(k)));
    return e;
  };
  const RAD = Math.PI / 180;
  const v3 = (p) => ({ x: +p.x, y: +p.y, z: +p.z });

  // ---------- суставы рига в мировых координатах сцены (x — восток, y — север, z — вверх)
  function skeleton(o, t) {
    const raw = PV.obj(o.id) || o, e = PV.evalObj(raw, t);
    const m = raw.keys && raw.keys.length ? PV.rigMotion(raw, t) : { k: 0, ph: 0 };
    const P = PV.rigPose(Object.assign({}, e, { __acts: PV.rigActs(e, t) }), t, m.k, m.ph);
    if (!P.joints) return null;
    const th = (P.whole || 0) * RAD, c = Math.cos(th), s = Math.sin(th);
    const joints = {};
    for (const [k, l] of Object.entries(P.joints)) {
      const r = { x: l.x, y: l.y * c - l.z * s, z: l.y * s + l.z * c };      // body.rotation.x = whole (лёжа)
      const w = PV.rigToWorld(e, r); joints[k] = [w.x, w.y, w.z];
    }
    const d = PV.dir(e.az);
    return { id: o.id, tag: o.tag || o.label, label: o.label, height: e.h, forward: [d.x, d.y], ground: 0, joints };
  }
  function props(t) {
    return PV.sceneAt(t).filter((o) => o.kind !== "person").map((o) => ({ id: o.id, tag: o.tag || o.label, x: o.x, y: o.y, z: o.dz || 0, w: o.w, d: o.d, h: o.h, az: o.az, kind: o.kind }));
  }
  function looks() {
    const L = {}, S = PV.S;
    for (const a of (PV.META && PV.META.assets) || []) if (a.tag && a.prompt && a.type !== "location" && a.type !== "voice") L[a.tag] = shorten(a.prompt);
    if (S.omni && S.omni.char && S.omni.anchors && !L[S.omni.char]) L[S.omni.char] = shorten(S.omni.anchors);
    return L;
  }
  // внешность для промпта: первое предложение без скобок, целыми пунктами через запятую, до ~200 знаков
  const shorten = (t) => {
    const s = String(t).replace(/\s*\([^)]*\)/g, "").split(/(?<=[.;])\s/)[0].replace(/[.;]\s*$/, "");
    let out = ""; for (const part of s.split(/,\s*/)) { if (out && (out + ", " + part).length > 200) break; out = out ? out + ", " + part : part; }
    return out;
  };

  const peopleAt = (t) => PV.sceneAt(t).filter((o) => o.kind === "person").map((o) => skeleton(o, t)).filter(Boolean);
  // фото — начало шота (первый кадр); видео — начало + конец (изменения позы за шот, с учётом ключей и действий)
  function shotData(c, still) {
    const t = c.t0 + 0.02;
    const cs = PV.camState(c, t);
    const people = peopleAt(t);
    const people_end = still ? null : peopleAt(Math.max(t, c.t0 + c.dur - 0.02));
    let target = null;
    if (c.mode === "target" && PV.obj(c.target)) {
      const e = PV.evalObj(PV.obj(c.target), t), ap = PV.aimPoint(c, t) || PV.eyePoint(e), d = PV.dir(e.az);
      target = { x: ap.x, y: ap.y, z: ap.z, base: e.dz || 0, forward: [d.x, d.y], kind: e.kind === "person" ? "person" : "object" };
    }
    const M = PV.MOVES[c.move];
    let clause = ""; try { clause = M && M.clause ? M.clause(+c.amt || 0, c) : ""; } catch (e) { clause = ""; }
    return {
      act: c.act || "", fin: c.fin || "", people, people_end, props: props(t), looks: looks(), env: PV.envGlobal() || "",
      camera: { x: cs.x, y: cs.y, z: cs.z, yaw: cs.yaw, pitch: cs.pitch, f: cs.f, roll: cs.roll || 0, move: c.move, amt: +c.amt || 0, move_clause: clause, hfov: PV.hfov(cs.f), aspect: PV.ASPECT },
      target, t, dur: c.dur,
    };
  }
  // ---------- «Подсказка из 3D»: карта позы (рисует сервер, COCO-18) или глубины (WebGL здесь) через камеру шота
  const CTRL = { kind: localStorage.getItem("gs-scene-ctrl") || "pose", thumbs: JSON.parse(localStorage.getItem("gs-scene-ctrl-thumbs") || "{}"), r: null };
  function camFor(c, t) {
    const cs = PV.camState(c, t);
    return { x: cs.x, y: cs.y, z: cs.z, yaw: cs.yaw, pitch: cs.pitch, roll: cs.roll || 0, f: cs.f, hfov: PV.hfov(cs.f) };
  }
  // тот же вид, что setupCam превиза, но с соотношением сторон модели (горизонтальный угол сохраняется)
  function threeCam(cs, W, H) {
    const T = window.THREE, cam = new T.PerspectiveCamera(40, W / H, 0.05, 500);
    const hf = cs.hfov * RAD;
    cam.fov = 2 * Math.atan(Math.tan(hf / 2) / (W / H)) / RAD;
    cam.position.set(cs.x, cs.z, -cs.y); cam.up.set(0, 1, 0);
    const fx = Math.sin(cs.yaw * RAD) * Math.cos(cs.pitch * RAD), fy = Math.cos(cs.yaw * RAD) * Math.cos(cs.pitch * RAD), fz = Math.sin(cs.pitch * RAD);
    cam.lookAt(cs.x + fx, cs.z + fz, -(cs.y + fy)); cam.rotateZ(-(cs.roll || 0) * RAD);
    cam.updateProjectionMatrix(); cam.updateMatrixWorld();
    return cam;
  }
  function depthPass(W, H) {
    const T = window.THREE;
    if (!CTRL.r) {
      CTRL.r = new T.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
      CTRL.r.outputColorSpace = T.LinearSRGBColorSpace;
      CTRL.mat = new T.ShaderMaterial({ uniforms: { uNear: { value: 1 }, uFar: { value: 20 } }, side: T.DoubleSide,
        vertexShader: "varying float vZ; void main(){ vec4 mv = modelViewMatrix * vec4(position,1.0); vZ = -mv.z; gl_Position = projectionMatrix * mv; }",
        fragmentShader: "uniform float uNear; uniform float uFar; varying float vZ; void main(){ float d = clamp((vZ-uNear)/(uFar-uNear),0.0,1.0); gl_FragColor = vec4(vec3(1.0-d),1.0); }" });
    }
    CTRL.r.setSize(W, H, false);
    return CTRL.r;
  }
  // ближе — светлее; нормировка по шоту: от ближайшего до дальнего объекта в кадре (с запасом)
  function depthRange(c, t0, t1) {
    let near = 1e9, far = 0;
    for (const t of [t0, (t0 + t1) / 2, t1]) {
      const cs = camFor(c, t);
      for (const o of PV.sceneAt(t)) {
        if (o.w > 30 || o.d > 30) continue;           // дорога/холмы на горизонте — не задают диапазон
        const d = Math.hypot(o.x - cs.x, o.y - cs.y, (o.dz || 0) + o.h / 2 - cs.z), r = Math.hypot(o.w, o.d, o.h) / 2;
        near = Math.min(near, Math.max(0.1, d - r)); far = Math.max(far, d + r);
      }
    }
    if (!(far > near)) { near = 0.5; far = 20; }
    return { near: Math.max(0.05, near * 0.85), far: far * 1.25 + 1 };
  }
  function renderDepth(c, t, W, H, range) {
    const T = window.THREE, sc = PV.scene, r = depthPass(W, H), keepT = PV.S.T;
    PV.S.T = t; PV.syncMeshes(PV.sceneAt(t));
    const bg = sc.background, fog = sc.fog, grid = window.__GRID, gv = grid && grid.visible;
    sc.background = new T.Color(0, 0, 0); sc.fog = null; if (grid) grid.visible = false;
    sc.overrideMaterial = CTRL.mat; CTRL.mat.uniforms.uNear.value = range.near; CTRL.mat.uniforms.uFar.value = range.far;
    try { r.render(sc, threeCam(camFor(c, t), W, H)); return r.domElement.toDataURL("image/png"); }
    finally { sc.overrideMaterial = null; sc.background = bg; sc.fog = fog; if (grid) grid.visible = gv; PV.S.T = keepT; PV.syncMeshes(PV.sceneAt(keepT)); }
  }
  async function controlMap(c, kind, tg, ct) {
    const W = tg.width, Hh = tg.height;
    let times = [c.t0 + 0.02];
    if (ct.is_video) {
      const fps = (B.form().fps || 16), n = (await H_api("/api/frames_for?model_id=" + encodeURIComponent(tg.model_id) + "&seconds=" + Math.max(1, Math.min(10, c.dur)))).frames;
      times = Array.from({ length: n }, (_, i) => Math.min(c.t0 + c.dur - 0.01, c.t0 + 0.02 + i / fps));
    }
    let frames;
    if (kind === "pose") frames = times.map((t) => ({ people: peopleAt(t), camera: camFor(c, t) }));
    else { const rg = depthRange(c, times[0], times[times.length - 1]); frames = times.map((t) => renderDepth(c, t, W, Hh, rg)); }
    say(`Карта ${kind === "pose" ? "позы" : "глубины"}: ${frames.length} кадр(ов)…`);
    return H.api("/api/scene/control", { kind, width: W, height: Hh, fps: B.form().fps || 16, frames });
  }
  const H_api = (u) => fetch(u).then((r) => r.json()).then((j) => { if (!j.ok) throw new Error(j.error); return j.data; });

  const shotsSorted = () => PV.S.cams.slice().sort((a, b) => a.t0 - b.t0);
  const clipOf = () => (PV.CLIPS || []).find((x) => x.id === PV.CUR) || null;
  const label = (c) => { const cl = clipOf(), i = shotsSorted().indexOf(c) + 1; return `Блок ${cl ? cl.order : "?"} · кадр ${i}`; };
  const frameName = (c) => String(c.name || c.id).replace(/^Шот(\s*\d+)/i, "Кадр$1");

  async function promptFor(c) {
    const tg = (B && B.photoTarget()) || { model_id: "", mode_id: "", width: 1280, height: 720 };
    return H.api("/api/scene/shot_prompt", { model_id: tg.model_id, mode_id: tg.mode_id, width: tg.width, height: tg.height, shot: shotData(c, true) });
  }
  async function shoot(c) {
    if (!B) { say("«Снять» работает в окне GenStudio"); return null; }
    const tg = B.photoTarget();
    if (!tg) { say("Нет установленной фото-модели — скачайте Z-Image-Turbo на вкладке «Модели»."); return null; }
    const ct = CTRL.kind !== "none" ? tg.control : null;
    const mode_id = ct ? ct.mode_id : tg.mode_id;
    const r = await H.api("/api/scene/shot_prompt", { model_id: tg.model_id, mode_id, width: tg.width, height: tg.height, shot: shotData(c, true) });
    const params = B.photoParams(r.prompt, tg), files = {};
    if (ct) {
      const map = await controlMap(c, CTRL.kind, tg, ct);
      const role = map.kind === "video" ? "control_video" : "control_image";
      files[ct.roles.includes(role) ? role : ct.roles[0]] = map.token;
      params.control_preprocess = "none"; params.ref_size = "custom";
      CTRL.thumbs[`${PV.CUR}/${c.id}`] = { url: map.url, kind: map.kind, map: CTRL.kind };
      try { localStorage.setItem("gs-scene-ctrl-thumbs", JSON.stringify(CTRL.thumbs)); } catch (e) { /* */ }
    }
    params.scene_ref = { project: H.project, clip: PV.CUR, cam: c.id, label: label(c), control: ct ? CTRL.kind : "" };
    const j = await H.api("/api/generate", { model_id: tg.model_id, mode_id, params, files });
    say(`${label(c)}: в очереди (${tg.model_name}${ct ? ", " + (CTRL.kind === "pose" ? "поза" : "глубина") + " из 3D" : ""}).`);
    B.refresh();
    return j;
  }
  function say(t) { const m = document.getElementById("applyMsg"); if (m) m.textContent = t; }

  function lastResult(c) {
    if (!B) return null;
    return (B.history() || []).find((it) => { const s = (it.params || {}).scene_ref; return s && s.project === H.project && s.clip === PV.CUR && s.cam === c.id && it.exists; }) || null;
  }

  const open = {};
  function render() {
    if (box.closest(".tab").hidden) return;
    box.innerHTML = "";
    const tg = B ? B.photoTarget() : null;
    box.append($h("div", { class: "sec" },
      $h("h3", { text: "Снять кадры блока" }),
      $h("p", { class: "hint", text: !B ? "Откройте «Сцену» в окне GenStudio." : !tg ? "Нет фото-модели: скачайте Z-Image-Turbo на вкладке «Модели»." :
        `Модель: ${tg.model_name} · ${tg.width}×${tg.height}${tg.same ? " (как на «Создать»)" : " — фото-модель для кадров; другую выберите на «Создать»"}.` }),
      (() => {
        const ct = tg ? tg.control : null;
        const sel = $h("select", { "aria-label": "Подсказка из 3D", onchange: (e) => { CTRL.kind = e.target.value; localStorage.setItem("gs-scene-ctrl", CTRL.kind); render(); } },
          ["pose", "depth", "none"].map((v) => { const o = $h("option", { value: v }, { pose: "поза", depth: "глубина", none: "нет" }[v]); if (v === CTRL.kind) o.selected = true; return o; }));
        return $h("div", {},
          $h("label", { class: "f inl" }, $h("span", { text: "Подсказка из 3D" }), sel),
          $h("p", { class: "hint", text: !ct ? "У этой модели нет режима управления — кадр снимается только по словам. Поза/глубина из 3D: Z-Image-Turbo, Qwen-Image."
            : CTRL.kind === "none" ? "Только по словам." : `Режим «${ct.title}»: из 3D рендерится карта ${CTRL.kind === "pose" ? "позы (OpenPose)" : "глубины"} и уходит вместе с промптом.` }));
      })(),
      $h("p", { class: "hint", text: "Каждый кадр — отдельная генерация (стартовый кадр): что в кадре, внешность персонажей (ассеты), поза и место из 3D, обстановка блока, крупность и ракурс камеры." }),
      $h("div", { class: "btnrow" },
        $h("button", { class: "primary", onclick: async (e) => {
          e.target.disabled = true;
          try { let n = 0; for (const c of shotsSorted()) { await shoot(c); n++; } say(`В очереди кадров: ${n} — смотрите карточки «Сцена · Блок …» в «Задачах».`); }
          catch (err) { say("Не удалось: " + err.message); } finally { e.target.disabled = false; render(); }
        } }, "Снять все кадры блока"),
        B ? $h("button", { onclick: () => B.openTasks() }, "Открыть «Задачи»") : null)));
    for (const c of shotsSorted()) {
      const res = lastResult(c);
      const thumb = res && res.outputs && res.outputs[0] ? (res.outputs[0].kind === "video"
        ? $h("video", { src: B.fileUrl(res.outputs[0].path) + "#t=0.1", muted: true, preload: "metadata" })
        : $h("img", { src: B.fileUrl(res.outputs[0].path), alt: "" })) : $h("div", { class: "gs-ph", text: "не снят" });
      const ctl = CTRL.thumbs[`${PV.CUR}/${c.id}`];
      const ctlEl = ctl ? (ctl.kind === "video" ? $h("video", { src: ctl.url + "#t=0.1", muted: true, preload: "metadata", title: "Карта из 3D" })
        : $h("img", { src: ctl.url, alt: "", title: "Карта из 3D" })) : null;
      const pre = $h("pre", { hidden: !open[c.id] }, open[c.id] || "");
      box.append($h("div", { class: "gs-shot" }, $h("div", { class: "gs-thumbs" }, thumb, ctlEl),
        $h("div", {},
          $h("b", { text: /^(шот|кадр)\s*\d/i.test(c.name || "") ? frameName(c) : `${label(c).split(" · ")[1]} · ${frameName(c)}` }),
          $h("div", { class: "hint", text: `${c.f} мм${c.move && c.move !== "static" ? " · движение не снимается — начальное положение" : ""}` }),
          $h("div", { class: "btnrow" },
            $h("button", { class: "small primary", onclick: async (e) => { e.target.disabled = true; try { await shoot(c); void 0; } catch (err) { say("Не удалось: " + err.message); } finally { e.target.disabled = false; render(); } } }, "Снять кадр"),
            $h("button", { class: "small", onclick: async () => { if (open[c.id]) { delete open[c.id]; render(); return; } try { const r = await promptFor(c); open[c.id] = r.prompt; } catch (err) { open[c.id] = "Ошибка: " + err.message; } render(); } }, open[c.id] ? "Скрыть промпт" : "Промпт кадра"),
            $h("button", { class: "small", onclick: () => { PV.S.active = c.id; PV.setT(c.t0 + 0.01); PV.update(); } }, "Показать")),
          pre)));
    }
  }
  window.GSShots = { render, shotData, skeleton, promptFor, shoot, controlMap, camFor, threeCam, renderDepth, CTRL };
  document.querySelector(".tabs").addEventListener("click", () => setTimeout(render, 0));
  setInterval(() => { if (!box.closest(".tab").hidden) { const n = (B && B.history() || []).length; if (n !== render._n) { render._n = n; render(); } } }, 3000);
  render();
})();
