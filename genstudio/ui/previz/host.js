// «Сцена»: замена window.claude.use(...) превиза на локальный API GenStudio.
//  db        → /api/scene/db* (проект на диске: project.json + clips/<id>.json, та же схема, что ArtifactData)
//  mcp       → host:previz-files (get_folder / pick_folder / write_files / open_folder) → /api/scene/files/*
//  downloads → запись в рабочую папку проекта (без ограничений браузера)
//  comments  → нет (функции claude.ai скрыты)
// Плюс: выбор/создание/импорт проекта, автосохранение, диктовка через локальный Whisper GenStudio.
(function () {
  "use strict";
  const qs = new URLSearchParams(location.search);
  const H = { project: null, snap: null, listeners: [], ready: null, saving: false };
  // «Сцена» — для стартовых кадров (фото): без движения камеры, ключей, таймлайна и видео (старые проекты открываются)
  window.__GS_STILLS = true;
  document.body.classList.add("gs-stills");
  window.GSHost = H;

  async function api(path, body) {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({ ok: false, error: "нет ответа" }));
    if (!j.ok) { const e = new Error(j.error || "ошибка"); e.code = "server"; throw e; }
    return j.data;
  }
  H.api = api;

  // ---------- проект
  async function pickProject() {
    const want = qs.get("project") || localStorage.getItem("gs-scene-project");
    const list = (await api("/api/scene/projects")).projects;
    if (want && list.some((p) => p.id === want)) return want;
    if (list.length) return list[0].id;
    return (await api("/api/scene/projects/new", { title: "Мой проект" })).id;
  }
  async function refresh() {
    H.snap = await api("/api/scene/db?project=" + encodeURIComponent(H.project));
    for (const l of H.listeners) { try { l(); } catch (e) { console.error(e); } }
  }
  H.refresh = refresh;
  // опрос: блоки могли поменяться снаружи (результаты шотов, другое окно)
  let lastJson = "";
  setInterval(async () => {
    if (!H.project || document.hidden) return;
    try {
      const s = await api("/api/scene/db?project=" + encodeURIComponent(H.project));
      const j = JSON.stringify(s);
      if (lastJson && j !== lastJson) { H.snap = s; H.listeners.forEach((l) => l()); }
      lastJson = j;
    } catch (e) { /* */ }
  }, 5000);

  // ---------- db как в ArtifactData: doc(path).set/update/onSnapshot, collection('clips').onSnapshot, collection('log').add
  function docSnap(path) {
    const parts = path.split("/");
    const data = parts[0] === "project" ? H.snap.meta : (H.snap.clips || {})[parts[1]];
    return { id: parts[1], exists: !!data && (parts[0] !== "project" || Object.keys(data).length > 0), data: () => (data ? JSON.parse(JSON.stringify(data)) : undefined) };
  }
  const DB = {
    doc(path) {
      return {
        async set(data) { await api("/api/scene/db/set", { project: H.project, path, data, merge: false }); await refresh(); },
        async update(data) { await api("/api/scene/db/set", { project: H.project, path, data, merge: true }); await refresh(); },
        async delete() { await api("/api/scene/db/delete", { project: H.project, path }); await refresh(); },
        async get() { return docSnap(path); },
        onSnapshot(cb) { const l = () => cb(docSnap(path)); H.listeners.push(l); setTimeout(l, 0); return () => { H.listeners = H.listeners.filter((x) => x !== l); }; },
      };
    },
    collection(name) {
      return {
        onSnapshot(cb) {
          const l = () => {
            if (name !== "clips") return cb({ docs: [] });
            const docs = Object.entries(H.snap.clips || {}).map(([id, d]) => ({ id, data: () => JSON.parse(JSON.stringify(d)) }));
            cb({ docs, size: docs.length });
          };
          H.listeners.push(l); setTimeout(l, 0);
          return () => { H.listeners = H.listeners.filter((x) => x !== l); };
        },
        async add(data) { if (name === "log") await api("/api/scene/db/add", { project: H.project, data }); },
      };
    },
  };

  // ---------- рабочая папка (вместо помощника host:previz-files)
  const MCP = {
    async callTool(server, tool, args) {
      if (server !== "host:previz-files") { const e = new Error("нет такого сервера"); e.code = "server_not_connected"; throw e; }
      const r = await api("/api/scene/files/" + tool, { project: H.project, ...(args || {}) });
      return { payload: r };
    },
  };
  const DL = {
    async save({ filename, data }) {
      const u8 = new Uint8Array(await data.arrayBuffer());
      let s = ""; for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
      await api("/api/scene/files/write_files", { project: H.project, files: [{ path: filename.replace(/[\\/:*?"<>|]+/g, " "), base64: btoa(s) }] });
      say(`Сохранено в рабочую папку проекта: ${filename}`);
    },
  };
  window.claude = { use: async (name) => (name === "db" ? DB : name === "mcp" ? MCP : name === "downloads" ? DL : null) };

  function say(t) { const m = document.getElementById("applyMsg"); if (m) m.textContent = t; }

  // ---------- автосохранение: превиз сам ведёт «● сцена не сохранена»; через 1,5 с после правки жмём «Сохранить сцену»
  let autoT = 0;
  window.__gsChanged = () => {
    clearTimeout(autoT);
    autoT = setTimeout(() => {
      const dirty = document.getElementById("dirty"), btn = document.getElementById("saveClip");
      if (dirty && !dirty.hidden && btn && !btn.hidden && !H.saving) { H.saving = true; Promise.resolve(btn.onclick && btn.onclick({})).finally(() => { H.saving = false; }); }
    }, 1500);
  };

  // ---------- полоса проекта: выбор, новый, импорт данных превиза, папка проектов
  async function projectBar() {
    const bar = document.querySelector(".barbtns"); if (!bar) return;
    const wrap = document.createElement("span"); wrap.className = "gs-proj";
    const sel = document.createElement("select"); sel.setAttribute("aria-label", "Проект");
    const list = (await api("/api/scene/projects")).projects;
    for (const p of list) { const o = document.createElement("option"); o.value = p.id; o.textContent = `${p.title} · ${p.clips} бл.`; sel.append(o); }
    sel.value = H.project;
    sel.onchange = () => { localStorage.setItem("gs-scene-project", sel.value); location.search = "?project=" + encodeURIComponent(sel.value); };
    const mk = (t, title, fn) => { const b = document.createElement("button"); b.className = "small"; b.textContent = t; b.title = title; b.onclick = fn; return b; };
    const nb = mk("+ Проект", "Новый проект (папка на диске)", async () => {
      const t = prompt("Название проекта", "Новый проект"); if (!t) return;
      const r = await api("/api/scene/projects/new", { title: t }); localStorage.setItem("gs-scene-project", r.id); location.search = "?project=" + encodeURIComponent(r.id);
    });
    const ib = mk("Импорт", "Перенести блоки из превиза claude.ai: JSON вида {meta, clips} или файл сцены", () => {
      const inp = document.createElement("input"); inp.type = "file"; inp.accept = ".json,application/json";
      inp.onchange = async () => {
        const f = inp.files[0]; if (!f) return;
        let data; try { data = JSON.parse(await f.text()); } catch (e) { say("Это не JSON"); return; }
        // одиночная сцена (вкладка «Сцена» → JSON сцены) — становится блоком 1
        if (data && Array.isArray(data.objects) && Array.isArray(data.cams)) data = { clips: { clip1: { order: 1, title: f.name.replace(/\.json$/i, ""), text: "", scene: JSON.stringify(data), from: "page", updatedAt: new Date().toISOString() } } };
        try { const r = await api("/api/scene/projects/import", { data, title: f.name.replace(/\.json$/i, "") }); localStorage.setItem("gs-scene-project", r.id); location.search = "?project=" + encodeURIComponent(r.id); }
        catch (e) { say("Не удалось импортировать: " + e.message); }
      };
      inp.click();
    });
    const zb = mk("Архив проекта", "Скачать весь проект (блоки, сцены) одним zip", () => { location.href = "/api/scene/export_zip?project=" + encodeURIComponent(H.project); });
    wrap.append(sel, nb, ib, zb);
    bar.prepend(wrap);
  }

  // ---------- диктовка: локальный Whisper GenStudio (кнопка «Голос» из главного окна)
  function dictation() {
    const btn = document.getElementById("dictBtn"), ta = document.getElementById("blockText");
    const P = window.parent !== window ? window.parent : null;
    if (!btn || !ta) return;
    if (!P || typeof P.attachMic !== "function") { btn.hidden = true; return; }
    const slot = document.createElement("span"); slot.className = "gs-mic";
    btn.replaceWith(slot);
    P.attachMic(ta, slot);
    // вставка идёт без execCommand этого документа — сообщаем превизу об изменении текста
    ta.addEventListener("input", () => {});
  }

  H.afterApp = () => {
    const ev = document.getElementById("exportVideo"); if (ev) ev.checked = false;   // экспорт — без видео превиза
    const mt = document.getElementById("montage"); if (mt && mt.checked) mt.click();
    projectBar().catch(console.error); dictation(); if (window.parent !== window) window.parent.postMessage({ type: "gs-scene-ready", project: H.project }, location.origin); };
  H.ready = (async () => {
    try { H.project = await pickProject(); localStorage.setItem("gs-scene-project", H.project); await refresh(); lastJson = JSON.stringify(H.snap); }
    catch (e) { say("Проекты сцены недоступны: " + e.message); throw e; }
  })();
})();
