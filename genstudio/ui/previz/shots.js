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

  function shotData(c, still) {
    const t = still ? Math.min(c.t0 + c.dur - 0.05, c.t0 + c.dur * 0.5) : c.t0 + 0.02;
    const cs = PV.camState(c, t);
    const people = PV.sceneAt(t).filter((o) => o.kind === "person").map((o) => skeleton(o, t)).filter(Boolean);
    let target = null;
    if (c.mode === "target" && PV.obj(c.target)) {
      const e = PV.evalObj(PV.obj(c.target), t), ap = PV.aimPoint(c, t) || PV.eyePoint(e), d = PV.dir(e.az);
      target = { x: ap.x, y: ap.y, z: ap.z, base: e.dz || 0, forward: [d.x, d.y], kind: e.kind === "person" ? "person" : "object" };
    }
    const M = PV.MOVES[c.move];
    let clause = ""; try { clause = M && M.clause ? M.clause(+c.amt || 0, c) : ""; } catch (e) { clause = ""; }
    return {
      act: c.act || "", fin: c.fin || "", people, props: props(t), looks: looks(), env: PV.envGlobal() || "",
      camera: { x: cs.x, y: cs.y, z: cs.z, yaw: cs.yaw, pitch: cs.pitch, f: cs.f, roll: cs.roll || 0, move: c.move, amt: +c.amt || 0, move_clause: clause, hfov: PV.hfov(cs.f), aspect: PV.ASPECT },
      target, t, dur: c.dur,
    };
  }
  const shotsSorted = () => PV.S.cams.slice().sort((a, b) => a.t0 - b.t0);
  const clipOf = () => (PV.CLIPS || []).find((x) => x.id === PV.CUR) || null;
  const label = (c) => { const cl = clipOf(), i = shotsSorted().indexOf(c) + 1; return `Блок ${cl ? cl.order : "?"} · шот ${i}`; };

  async function promptFor(c) {
    const tg = B ? B.target() : { model_id: "", mode_id: "", is_video: false, width: 1280, height: 720 };
    return H.api("/api/scene/shot_prompt", { model_id: tg.model_id, mode_id: tg.mode_id, width: tg.width, height: tg.height, shot: shotData(c, !tg.is_video) });
  }
  async function shoot(c) {
    if (!B) { say("«Снять» работает в окне GenStudio"); return null; }
    const tg = B.target(), r = await promptFor(c);
    const params = B.params(r.prompt, c.dur);
    params.scene_ref = { project: H.project, clip: PV.CUR, cam: c.id, label: label(c) };
    const j = await H.api("/api/generate", { model_id: tg.model_id, mode_id: tg.mode_id, params, files: {} });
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
    const tg = B ? B.target() : null;
    box.append($h("div", { class: "sec" },
      $h("h3", { text: "Снять шоты блока" }),
      $h("p", { class: "hint", text: tg ? `Модель: ${tg.model_name} · ${tg.mode_title} · ${tg.width}×${tg.height}. Сменить — на вкладке «Создать».` : "Откройте «Сцену» в окне GenStudio." }),
      tg && tg.control ? $h("p", { class: "hint", text: "Карты позы/глубины из 3D для этого режима появятся в следующей версии — пока шот снимается по словам; пример для режима можно положить на «Создать»." }) : null,
      $h("p", { class: "hint", text: "Каждый шот — отдельная генерация: действие шота, внешность персонажей (ассеты), поза и место из 3D, обстановка блока, кадр и движение камеры." }),
      $h("div", { class: "btnrow" },
        $h("button", { class: "primary", onclick: async (e) => {
          e.target.disabled = true;
          try { let n = 0; for (const c of shotsSorted()) { await shoot(c); n++; } say(`В очереди шотов: ${n} — смотрите карточки «Сцена · Блок …» в «Задачах».`); }
          catch (err) { say("Не удалось: " + err.message); } finally { e.target.disabled = false; render(); }
        } }, "Снять все шоты блока"),
        B ? $h("button", { onclick: () => B.openTasks() }, "Открыть «Задачи»") : null)));
    for (const c of shotsSorted()) {
      const res = lastResult(c);
      const thumb = res && res.outputs && res.outputs[0] ? (res.outputs[0].kind === "video"
        ? $h("video", { src: B.fileUrl(res.outputs[0].path) + "#t=0.1", muted: true, preload: "metadata" })
        : $h("img", { src: B.fileUrl(res.outputs[0].path), alt: "" })) : $h("div", { class: "gs-ph", text: "не снят" });
      const pre = $h("pre", { hidden: !open[c.id] }, open[c.id] || "");
      box.append($h("div", { class: "gs-shot" }, thumb,
        $h("div", {},
          $h("b", { text: /^шот\s*\d/i.test(c.name || "") ? c.name : `${label(c).split(" · ")[1]} · ${c.name || c.id}` }),
          $h("div", { class: "hint", text: `${c.t0.toFixed(1)}–${(c.t0 + c.dur).toFixed(1)} с · ${c.f} мм · ${(PV.MOVES[c.move] || {}).ru || c.move}` }),
          $h("div", { class: "btnrow" },
            $h("button", { class: "small primary", onclick: async (e) => { e.target.disabled = true; try { await shoot(c); say(`${label(c)}: в очереди.`); } catch (err) { say("Не удалось: " + err.message); } finally { e.target.disabled = false; render(); } } }, "Снять шот"),
            $h("button", { class: "small", onclick: async () => { if (open[c.id]) { delete open[c.id]; render(); return; } try { const r = await promptFor(c); open[c.id] = r.prompt; } catch (err) { open[c.id] = "Ошибка: " + err.message; } render(); } }, open[c.id] ? "Скрыть промпт" : "Промпт шота"),
            $h("button", { class: "small", onclick: () => { PV.S.active = c.id; PV.setT(c.t0 + 0.01); PV.update(); } }, "К шоту")),
          pre)));
    }
  }
  window.GSShots = { render, shotData, skeleton, promptFor, shoot };
  document.querySelector(".tabs").addEventListener("click", () => setTimeout(render, 0));
  setInterval(() => { if (!box.closest(".tab").hidden) { const n = (B && B.history() || []).length; if (n !== render._n) { render._n = n; render(); } } }, 3000);
  render();
})();
