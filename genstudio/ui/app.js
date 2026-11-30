/* GenStudio UI — без зависимостей. */
"use strict";
const GS = (window.GS = {});
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

// ====================== утилиты ======================
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "html") el.innerHTML = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
async function api(path, body, opts = {}) {
  const init = { method: body === undefined ? "GET" : "POST", headers: {} };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
  let r;
  try { r = await fetch(path, init); } catch (e) { throw new Error("Нет связи с приложением"); }
  let j = null;
  try { j = await r.json(); } catch (e) { /* */ }
  if (!r.ok || !j || j.ok === false) {
    const msg = (j && j.error) || `Ошибка ${r.status}`;
    if (!opts.quiet) toast(msg, "err");
    throw new Error(msg);
  }
  return j.data;
}
function fmtGB(gb) {
  if (gb === null || gb === undefined || isNaN(gb)) return "—";
  return gb >= 100 ? `${Math.round(gb)} ГБ` : `${(+gb).toFixed(gb >= 10 ? 1 : 2).replace(/\.?0+$/, "")} ГБ`;
}
function fmtBytes(b) {
  if (!b && b !== 0) return "—";
  const u = ["Б", "КБ", "МБ", "ГБ", "ТБ"]; let i = 0;
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
  return `${b.toFixed(i >= 3 ? 2 : i ? 1 : 0)} ${u[i]}`;
}
function fmtDur(s, approx = true) {
  if (s === null || s === undefined || isNaN(s)) return "—";
  s = Math.max(0, s);
  const p = approx ? "≈ " : "";
  if (s < 60) return `${p}${Math.max(1, Math.round(s))} с`;
  if (s < 3600) { const m = Math.round(s / 60); return `${p}${m} мин`; }
  const hh = Math.floor(s / 3600), mm = Math.round((s % 3600) / 60);
  return `${p}${hh} ч${mm ? " " + mm + " мин" : ""}`;
}
function fmtClock(s) {
  if (s === null || s === undefined) return "";
  s = Math.max(0, Math.round(s));
  const m = Math.floor(s / 60), ss = s % 60;
  return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(ss).padStart(2, "0")}` : `${m}:${String(ss).padStart(2, "0")}`;
}
function fmtDate(ts) {
  const d = new Date(ts * 1000);
  return d.toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
function toast(msg, kind = "") {
  const t = h("div", { class: "toast " + kind }, msg);
  $("#toasts").append(t);
  setTimeout(() => t.remove(), kind === "err" ? 9000 : 4000);
}
function fileUrl(p) { return "/api/file?path=" + encodeURIComponent(p); }
function verdictBadge(v) {
  if (!v) return null;
  const cls = { ok: "ok", offload: "warn", slow: "warn", no: "err" }[v.level] || "";
  return h("span", { class: "badge " + cls, title: v.reason || "" }, v.text);
}
function censorBadge(c) {
  if (!c || !c.filter) return null;
  const free = c.filter === "none";
  return h("span", { class: "badge " + (free ? "free" : "filter"), title: c.note || "" }, free ? "Без фильтра" : "Встроенный фильтр");
}
const NSFW_T = { good: "Откровенное: умеет", weak: "Откровенное: слабо", poor: "Откровенное: не умеет", unknown: "Откровенное: не проверено" };
function nsfwBadge(c) {
  if (!c || !c.nsfw) return null;
  return h("span", { class: "badge nsfw-" + c.nsfw, title: c.nsfw_note || "" }, NSFW_T[c.nsfw] || c.nsfw);
}
// промпт просит обнажённую натуру? (англ. и рус.)
const NUDE_RE = /\b(nude|nudity|naked|topless|bottomless|nsfw|undressed|unclothed|bare (?:breasts?|chest|body)|no clothing|no clothes|without clothes|uncensored)\b|обнаж|голая|голой|голый|голые|без одежды|раздет|ню\b|топлес/i;
function updateNsfwHint() {
  const hint = $("#nsfwHint"); if (!hint) return;
  const m = typeof curModel === "function" ? curModel() : null;
  const c = m && m.censorship;
  const asks = NUDE_RE.test($("#prompt").value || "");
  if (!m || !c || !asks || !["poor", "weak", "unknown"].includes(c.nsfw)) { setVisible(hint, false); return; }
  hint.innerHTML = "";
  const alt = (S.installed || []).find((x) => x.id === (c.nsfw_alt || "z_image_turbo"));
  const msg = c.nsfw === "poor" ? `${m.name}: ${c.nsfw_note} Для обнажённой натуры выберите модель, которая это умеет — например, Z-Image-Turbo.`
    : c.nsfw === "weak" ? `${m.name}: ${c.nsfw_note}`
    : `${m.name}: насколько модель умеет откровенные сцены — не проверено. Надёжнее — Z-Image-Turbo.`;
  hint.append(document.createTextNode(msg + " "));
  if (alt && alt.id !== m.id) {
    hint.append(h("button", { type: "button", class: "btn small", onclick: () => {
      F.model = alt.id; F.custom = ""; $("#modelSelect").value = alt.id; onModelChange(true);
    } }, "Переключить на " + alt.name));
  } else if (!alt) {
    hint.append(h("button", { type: "button", class: "btn small", onclick: async () => {
      try { await api("/api/models/download_base", { model_id: c.nsfw_alt || "z_image_turbo" }); toast("Z-Image-Turbo скачивается — следите на вкладке «Модели»", "ok"); } catch (e) { /* */ }
    } }, "Скачать Z-Image-Turbo"));
  }
  setVisible(hint, true);
}
function setVisible(el, on) { el.classList.toggle("hidden", !on); }

// ====================== модальные окна ======================
let modalResolve = null;
function modal(title, body, buttons = []) {
  $("#modalTitle").textContent = title;
  const mb = $("#modalBody"); mb.innerHTML = "";
  if (typeof body === "string") mb.innerHTML = body; else if (body) mb.append(body);
  const mf = $("#modalFoot"); mf.innerHTML = "";
  return new Promise((res) => {
    modalResolve = res;
    for (const b of buttons) {
      mf.append(h("button", { class: "btn " + (b.cls || ""), onclick: async () => {
        if (b.onClick) { const r = await b.onClick(); if (r === false) return; }
        closeModal(b.value);
      } }, b.text));
    }
    setVisible($("#modal"), true);
  });
}
function closeModal(v) {
  setVisible($("#modal"), false);
  if (modalResolve) { const r = modalResolve; modalResolve = null; r(v); }
}
$("#modalClose").onclick = () => closeModal(undefined);
$("#modal").addEventListener("mousedown", (e) => { if (e.target.id === "modal") closeModal(undefined); });
function confirmDlg(text, okText = "Да", danger = false) {
  return modal("Подтверждение", h("p", {}, text), [
    { text: "Отмена", value: false },
    { text: okText, value: true, cls: danger ? "danger" : "primary" },
  ]);
}

// ====================== выбор папок и файлов ======================
const hasNative = () => !!(window.pywebview && window.pywebview.api && window.pywebview.api.pick_folder);
async function pickFolder(start = "", title = "Выбор папки") {
  if (hasNative()) {
    try { return await window.pywebview.api.pick_folder(start || ""); } catch (e) { /* fallback */ }
  }
  return browseFs(start, title, false);
}
async function pickFile(start = "", title = "Выбор файла модели") {
  if (hasNative() && window.pywebview.api.pick_file) {
    try { return await window.pywebview.api.pick_file(start || "", "model"); } catch (e) { /* fallback */ }
  }
  return browseFs(start, title, true);
}
function browseFs(start, title, wantFile) {
  let cur = start || "";
  let chosen = null;
  const pathIn = h("input", { type: "text", class: "grow", value: cur });
  const list = h("div", { class: "fs-list" });
  const info = h("div", { class: "muted small mt" });
  const load = async (p) => {
    try {
      const d = await api("/api/fs/dirs?files=" + (wantFile ? 1 : 0) + "&path=" + encodeURIComponent(p || ""), undefined, { quiet: true });
      cur = d.path; pathIn.value = d.path; list.innerHTML = "";
      if (d.parent !== null && d.path) list.append(h("button", { class: "fs-item", onclick: () => load(d.parent) }, h("span", {}, "⬑ Вверх")));
      for (const x of d.dirs) {
        list.append(h("button", { class: "fs-item", onclick: () => load(x.path) },
          h("span", {}, "📁 " + x.name + (x.label ? ` (${x.label})` : "")), x.free_gb !== undefined ? h("span", { class: "f" }, "свободно " + fmtGB(x.free_gb)) : null));
      }
      for (const f of d.files || []) {
        list.append(h("button", { class: "fs-item", onclick: () => { chosen = f.path; closeModal(f.path); } },
          h("span", {}, f.name), h("span", { class: "f" }, fmtGB(f.size_gb))));
      }
      info.textContent = d.path && d.free_gb !== undefined && d.free_gb !== null ? `Свободно на диске: ${fmtGB(d.free_gb)}` : "";
    } catch (e) { info.textContent = e.message; }
  };
  const body = h("div", {}, h("div", { class: "row gap wrap" }, pathIn, h("button", { class: "btn", onclick: () => load(pathIn.value) }, "Перейти")), h("div", { class: "mt" }, list), info);
  load(cur);
  const btns = [{ text: "Отмена", value: null }];
  if (!wantFile) {
    btns.push({ text: "Создать папку…", onClick: async () => {
      const name = prompt("Имя новой папки", "GenStudio_Models");
      if (name) { const p = (cur.replace(/[\\/]+$/, "") + (cur.includes("\\") ? "\\" : "/") + name); await api("/api/fs/mkdir", { path: p }); load(p); }
      return false;
    } });
    btns.push({ text: "Выбрать эту папку", cls: "primary", onClick: () => { chosen = pathIn.value; }, value: "__cur" });
  }
  return modal(title, body, btns).then((v) => (v === "__cur" ? pathIn.value : v || chosen || null));
}

// ====================== состояние ======================
const S = {
  boot: null, hw: null, settings: null, installed: [], catalog: null, live: null, history: [], histShown: 60,
  loras: [], job: null, lastJobId: null, lastJobStatus: null, currentOutput: null,
};
// «Улучшить промпт» — состояние окна
const ES = { isOpen: false, info: null, res: null, jobId: null, idea: "", useImage: true, editText: "", handled: null };
// «Промпт с референса (JSON)» — состояние окна
const DS = { isOpen: false, info: null, token: null, name: "", path: null, detail: "detailed", notes: "", sel: null,
  jobId: null, result: null, refs: null };
let F = {
  model: "", custom: "", mode: "", prompt: "", negative: "", preset: "480p", orient: "h", width: 832, height: 480,
  seconds: 2, photo: false, steps: 20, cfg: 5, fps: 24, seed: 0, seedRandom: true, teCpu: null, loras: [], files: {}, filesMeta: {}, opts: {}, negAuto: "",
};
const saveUi = debounce(() => {
  try { localStorage.setItem("gs_ui", JSON.stringify(F)); } catch (e) { /* */ }
  api("/api/ui_state", F, { quiet: true }).catch(() => {});
}, 700);

// ====================== вкладки ======================
function switchTab(name) {
  $$(".tab").forEach((t) => t.classList.toggle("on", t.dataset.tab === name));
  $$(".screen").forEach((s) => s.classList.toggle("on", s.id === "screen-" + name));
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  if (name === "models") refreshCatalog();
  if (name === "settings") renderSettings();
  if (name === "create") loadInstalled();
  if (name === "scene") { const f = $("#sceneFrame"); if (f && !f.src) f.src = "previz/index.html"; }
}
$$(".tab").forEach((t) => (t.onclick = () => switchTab(t.dataset.tab)));
document.addEventListener("click", (e) => {
  const g = e.target.closest("[data-goto]");
  if (g) switchTab(g.dataset.goto);
});

// ====================== живые события (SSE) ======================
function startEvents() {
  let es;
  let pollTimer = null;
  const poll = async () => {
    try { onLive(await api("/api/state", undefined, { quiet: true })); } catch (e) { /* */ }
  };
  try {
    es = new EventSource("/api/events");
    es.onmessage = (m) => { try { onLive(JSON.parse(m.data)); } catch (e) { /* */ } };
    es.onerror = () => { if (!pollTimer) pollTimer = setInterval(poll, 1500); };
    es.onopen = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };
  } catch (e) { pollTimer = setInterval(poll, 1500); }
}
let lastDlSig = "";
function onLive(st) {
  S.live = st;
  renderEnginePill(st.engine);
  renderDlPill(st.downloads);
  renderJob(st.job);
  renderBakeStatus(st.job);
  renderQueue(st.queue || []);
  renderBanners();
  if ($("#screen-models").classList.contains("on")) {
    renderDownloads(st.downloads);
    const sig = st.downloads.items.map((i) => i.file_id + i.status).join("|") + "|" + (st.updates.files ? Object.keys(st.updates.files).length : 0);
    if (sig !== lastDlSig) { lastDlSig = sig; refreshCatalog(); loadInstalled(); }
    else updateCatalogProgress(st.downloads);
  } else {
    const sig = st.downloads.items.map((i) => i.file_id + i.status).join("|");
    if (sig !== lastDlSig) { lastDlSig = sig; loadInstalled(); }
    else if (st.downloads.active || (S.pending && S.pending.length)) refreshPending(false);
  }
  if (st.imports && st.imports.length) renderImportJobs(st.imports);
  if (typeof CV !== "undefined" && CV.pending.size) cvWatch(st.downloads.items);
  if ($("#screen-settings").classList.contains("on")) renderEngineInfo();
  const updN = Object.keys((st.updates && st.updates.files) || {}).length;
  const b = $("#tabModelsBadge");
  const act = st.downloads.items.filter((i) => ["queued", "downloading"].includes(i.status)).length;
  b.textContent = act ? `↓${act}` : updN ? `↑${updN}` : "";
  setVisible(b, !!(act || updN));
  const eb = $("#tabSettingsBadge");
  const engUpd = st.updates && st.updates.engine && st.updates.engine.available;
  eb.textContent = engUpd ? "!" : ""; setVisible(eb, !!engUpd);
}
function renderEnginePill(e) {
  const p = $("#enginePill");
  if (!e) { p.innerHTML = ""; return; }
  const map = {
    ready: ["ok", "Движок готов"], external: [e.ready ? "ok" : "warn", e.ready ? "Движок готов" : "Подключение к движку…"],
    starting: ["warn", "Движок запускается…"], stopped: ["", "Движок остановлен"],
    missing: ["err", "Движок не найден"], error: ["err", "Ошибка движка"],
  };
  let [cls, txt] = map[e.status] || ["", e.status];
  if (e.status === "starting" && e.ready) [cls, txt] = ["ok", "Движок готов"];
  p.innerHTML = ""; p.append(h("span", { class: "dot " + cls }), txt);
  p.title = e.error || "";
}
function renderDlPill(d) {
  const p = $("#dlPill");
  const act = d.items.filter((i) => ["queued", "downloading"].includes(i.status));
  if (!act.length) { p.innerHTML = ""; return; }
  const pct = d.total ? Math.round((100 * d.done) / d.total) : 0;
  p.innerHTML = "";
  p.append(h("span", { class: "dot warn" }), `Загрузка ${pct}% · ${fmtBytes(d.speed)}/с` + (d.eta ? ` · ${fmtDur(d.eta)}` : ""));
  p.style.cursor = "pointer"; p.onclick = () => switchTab("models");
}

// ====================== баннеры ======================
function renderBanners() {
  const box = $("#banners"); box.innerHTML = "";
  const hw = S.hw; const st = S.live;
  if (!hw) return;
  const add = (txt, cls = "", btns = []) => box.append(h("div", { class: "banner " + cls }, h("div", { class: "txt" }, txt), ...btns));
  if (hw.capability && hw.capability.level === "no") add(hw.capability.reason, "err");
  if (hw.flavor_mismatch) {
    const t = hw.flavor_titles || {};
    add(`Движок установлен для «${t[hw.engine_flavor] || hw.engine_flavor}», а на этом компьютере — «${t[hw.expected_flavor] || hw.expected_flavor}».`, "",
      [h("button", { class: "btn primary", onclick: reinstallEngine }, "Переустановить движок под эту видеокарту")]);
  }
  for (const w of hw.warnings || []) if (!(hw.capability && hw.capability.level === "no" && w.includes("Драйвер"))) add(w);
  if (st && st.engine) {
    if (st.engine.status === "missing") add("Движок ComfyUI не найден в папке установки. Переустановите GenStudio.", "err");
    if (st.engine.status === "error") add("Движок остановился с ошибкой: " + (st.engine.error || ""), "err",
      [h("button", { class: "btn", onclick: () => api("/api/engine/restart", {}) }, "Перезапустить движок"),
       h("button", { class: "btn", onclick: () => switchTab("settings") }, "Журнал")]);
  }
  if (st && st.engine_task && st.engine_task.running) add(st.engine_task.kind === "reinstall" ? "Идёт переустановка движка…" : "Идёт обновление движка…", "",
    [h("button", { class: "btn", onclick: () => switchTab("settings") }, "Показать журнал")]);
}
async function reinstallEngine() {
  const hw = S.hw; const t = hw.flavor_titles || {};
  const ok = await confirmDlg(`Переустановить движок под «${t[hw.expected_flavor] || hw.expected_flavor}»? GenStudio закроется, откроется окно установки движка (несколько минут), затем приложение запустится снова. Модели и настройки не затрагиваются.`, "Переустановить");
  if (!ok) return;
  await api("/api/engine/reinstall", { flavor: "auto" });
  toast("Запущена установка движка — GenStudio сейчас закроется", "ok");
}

// ====================== СОЗДАТЬ ======================
const ROLE_INFO = {
  start_image: { title: "Стартовый кадр", hint: "картинка", accept: "image" },
  end_image: { title: "Последний кадр", hint: "картинка", accept: "image" },
  ref_image: { title: "Референсный кадр", hint: "картинка, необязательно", accept: "image", optional: true },
  control_video: { title: "Карта глубины / контур / поза", hint: "видео или одна картинка", accept: "media" },
  control_image: { title: "Карта глубины / контур / поза", hint: "картинка", accept: "image" },
  image: { title: "Изображение", hint: "картинка", accept: "image" },
  video: { title: "Видео", hint: "видео", accept: "video" },
};
function parseInput(it) {
  // строки контракта: "start_image", "ref_image?" (необязательный), "control_video|control_image" (одно из)
  if (typeof it === "object" && it) return { id: it.id || it.name, alts: [it.id || it.name], optional: it.required === false, obj: it };
  let s = String(it || ""); let optional = false;
  if (s.endsWith("?")) { optional = true; s = s.slice(0, -1); }
  const alts = s.split("|").filter(Boolean);
  return { id: alts[0], alts, optional, obj: {} };
}
function modeInputs(mode) {
  const res = [];
  for (const it of (mode && mode.inputs) || []) {
    const p = parseInput(it);
    if (!p.id || p.id === "prompt" || p.id === "negative") continue;
    const rn = /^ref_image_(\d+)$/.exec(p.id);
    const info = ROLE_INFO[p.id] || (rn ? { title: "Пример " + rn[1], hint: "картинка", accept: "image" } : null) || { title: p.obj.title || p.id, hint: "", accept: p.id.includes("video") ? "media" : "image" };
    const hasVid = p.alts.some((a) => a.includes("video")), hasImg = p.alts.some((a) => a.includes("image"));
    const accept = p.alts.length > 1 ? (hasVid && hasImg ? "media" : hasVid ? "video" : "image") : (p.obj.accept || info.accept);
    res.push({ id: p.id, alts: p.alts, title: p.obj.title || info.title, hint: p.alts.length > 1 && hasVid && hasImg ? "видео или одна картинка" + (p.optional ? ", необязательно" : "") : (p.optional && !info.optional ? (info.hint ? info.hint + ", " : "") + "необязательно" : info.hint),
      accept, required: !p.optional });
  }
  return res;
}
function inputToken(inp) { for (const a of inp.alts) if (F.files[a]) return F.files[a]; return null; }
function allowedRoles(mode) { const r = new Set(); for (const it of (mode && mode.inputs) || []) parseInput(it).alts.forEach((a) => r.add(a)); return r; }
function curModel() { return S.installed.find((m) => m.id === F.model); }
function curMode() { const m = curModel(); return m && m.modes.find((x) => x.id === F.mode); }

async function loadInstalled() {
  try { S.installed = await api("/api/models/installed", undefined, { quiet: true }); } catch (e) { S.installed = []; }
  const sel = $("#modelSelect");
  sel.innerHTML = "";
  for (const m of S.installed) {
    sel.append(h("option", { value: m.id }, m.name + (m.variant_title ? ` — ${m.variant_title}` : "")));
    for (const c of m.custom || []) sel.append(h("option", { value: m.id + "|" + c.id }, `${m.name} · свои веса: ${c.name}`));
  }
  await refreshPending(true);
  const ids = new Set(S.installed.map((m) => m.id));
  if (S.prevInstalled) for (const m of S.installed) if (!S.prevInstalled.has(m.id)) toast(`Модель «${m.name}» готова — её можно выбрать в списке «Модель».`, "ok");
  S.prevInstalled = ids;
  setVisible($("#noModels"), !S.installed.length);
  setVisible($("#createForm"), !!S.installed.length);
  if (!S.installed.length) return;
  if (!S.installed.find((m) => m.id === F.model)) { F.model = S.installed[0].id; F.custom = ""; }
  sel.value = F.model + (F.custom ? "|" + F.custom : "");
  if (sel.value === "") { F.custom = ""; sel.value = F.model; }
  onModelChange(false);
  fillCalibSelect();
}
$("#modelSelect").onchange = (e) => {
  const [mid, cid] = e.target.value.split("|");
  F.model = mid; F.custom = cid || "";
  onModelChange(true);
};
function onModelChange(applyDefaults) {
  const m = curModel(); if (!m) return;
  const b = $("#modelBadges"); b.innerHTML = "";
  b.append(verdictBadge(m.verdict) || "", censorBadge(m.censorship) || "", nsfwBadge(m.censorship) || "");
  if (m.censorship && m.censorship.note) b.append(h("span", { class: "badge" }, m.censorship.note));
  if (m.error) b.append(h("span", { class: "badge err" }, m.error));
  updateNsfwHint();
  const cw = F.custom ? (m.custom || []).find((c) => c.id === F.custom) : null;
  if (cw && cw.baked) b.append(h("span", { class: "badge ok", title: (cw.baked.loras || []).map((l) => `${l.title || l.file} (${l.strength})`).join(", ") },
    "вшиты LoRA: " + (cw.baked.loras || []).length));
  const modes = cw && cw.modes && cw.modes.length ? m.modes.filter((x) => cw.modes.includes(x.id)) : m.modes;
  const tabs = $("#modeTabs"); tabs.innerHTML = "";
  for (const md of modes) {
    tabs.append(h("button", { dataset: { mode: md.id }, class: md.id === F.mode ? "on" : "", onclick: () => { F.mode = md.id; onModeChange(true); } }, md.title || md.id));
  }
  if (!modes.find((x) => x.id === F.mode)) { F.mode = modes[0] ? modes[0].id : ""; applyDefaults = true; }
  fillLoraSelect(); renderLoras();
  onModeChange(applyDefaults);
}
function onModeChange(applyDefaults) {
  const mode = curMode(); if (!mode) return;
  $$("#modeTabs button").forEach((b) => b.classList.toggle("on", b.dataset.mode === F.mode));
  const d = mode.defaults || {};
  if (applyDefaults) {
    const rec = mode.recommended || {};
    F.steps = rec.steps || d.steps || 20;
    F.cfg = d.cfg ?? 5;
    F.fps = mode.fps || d.fps || 16;
    if (d.seconds) F.seconds = d.seconds;
    // негатив по умолчанию модели — только если пользователь не писал свой
    if (!F.negative || F.negative === F.negAuto) { F.negative = d.negative || ""; F.negAuto = F.negative; }
    F.opts = {};
    for (const o of mode.options || []) F.opts[o.id] = o.default;
    if (mode.is_video || (mode.presets && Object.keys(mode.presets).length)) { F.preset = rec.preset && rec.preset !== "custom" ? rec.preset : (mode.is_video ? "480p" : "custom"); F.photo = false; }
    else F.preset = "custom";
    if (F.preset === "custom") { F.width = d.width || 1024; F.height = d.height || 1024; }
    F.orient = (d.width || 16) >= (d.height || 9) ? ((d.width === d.height) ? "s" : "h") : "v";
  }
  // недостающие файлы режима
  const miss = $("#modeMissing");
  const mf = mode.missing_files || [], mm = mode.missing_models || [];
  if (mf.length || mm.length) {
    miss.innerHTML = "";
    const what = mode.extra_title || (mm.length ? mm.map((x) => x.name).join(", ") : (mode.missing_titles || mf).join(", "));
    miss.append(`Для этого режима нужно скачать: ${what}. `);
    miss.append(h("button", { class: "btn small primary", onclick: async () => {
      if (mf.length) await api("/api/downloads/add", { file_ids: mf });
      for (const x of mm) { const c = (await api("/api/catalog")).models.find((y) => y.id === x.id); if (c) await api("/api/models/download", { model_id: x.id, variant_id: c.selected_variant }); }
      toast("Добавлено в загрузки", "ok");
    } }, mode.missing_mb ? `Скачать (${fmtMB(mode.missing_mb)})` : "Скачать"));
    setVisible(miss, true);
  } else setVisible(miss, false);
  renderDrops(mode);
  renderRef(mode);
  setVisible($("#durWrap"), !!mode.is_video);
  const photoOk = mode.is_video && !modeInputs(mode).some((i) => i.id === "end_image");
  setVisible($('#durChips [data-dur="photo"]'), photoOk);
  if (!photoOk) F.photo = false;
  setVisible($("#fps").closest("label"), !!mode.is_video);
  setVisible($("#negWrap"), allowedRoles(mode).has("negative") || !(mode.inputs || []).length);
  renderOptions(mode);
  writeForm();
  updateResolution();
  estimate();
  saveUi();
}
function presetDims(preset, orient) {
  const mode = curMode(); const d = (mode && mode.defaults) || {};
  const mult = (mode && mode.res_multiple) || d.multiple || 32;
  const pr = mode && mode.presets && mode.presets[preset];
  if (pr) {
    const lo = Math.max(pr[0], pr[1]), sh = Math.min(pr[0], pr[1]);
    if (orient === "s") return [sh, sh];
    return orient === "v" ? [sh, lo] : [lo, sh];
  }
  const aw = Math.max(d.width || 16, d.height || 9), ah = Math.min(d.width || 16, d.height || 9);
  const ratio = aw / ah;
  const short = preset === "720p" ? (mult >= 32 ? 704 : 720) : 480;
  const long = Math.round((short * ratio) / mult) * mult;
  if (orient === "s") return [short, short];
  return orient === "v" ? [short, long] : [long, short];
}
function updateResolution() {
  const mode = curMode(); if (!mode) return;
  const mult = mode.res_multiple || (mode.defaults && mode.defaults.multiple) || 32;
  const names = Object.keys(mode.presets || {}).length ? Object.keys(mode.presets) : ["480p", "720p"];
  const segP = $("#resPresets"); segP.innerHTML = "";
  for (const n of [...names, "custom"]) segP.append(h("button", { dataset: { preset: n }, onclick: () => { F.preset = n; updateResolution(); estimate(); saveUi(); } }, n === "custom" ? "Своё" : n));
  if (F.preset !== "custom" && !names.includes(F.preset)) F.preset = names[0];
  if (F.preset !== "custom") [F.width, F.height] = presetDims(F.preset, F.orient);
  $$("#resPresets button").forEach((b) => b.classList.toggle("on", b.dataset.preset === F.preset));
  $$("#orient button").forEach((b) => b.classList.toggle("on", b.dataset.orient === F.orient));
  $("#width").value = F.width; $("#height").value = F.height;
  $("#width").step = $("#height").step = mult;
  const mp = (F.width * F.height) / 1e6;
  $("#resInfo").textContent = `${F.width}×${F.height} · ${mp.toFixed(2)} Мп`;
  $("#customRes").classList.toggle("dim", F.preset !== "custom");
  updateFramesInfo();
}
function updateFramesInfo() {
  const mode = curMode();
  const fps = F.fps || 16;
  $$("#durChips button").forEach((b) => b.classList.toggle("on", F.photo ? b.dataset.dur === "photo" : +b.dataset.dur === +F.seconds));
  $("#seconds").value = F.seconds; $("#seconds").disabled = F.photo;
  $("#framesInfo").textContent = mode && mode.is_video ? (F.photo ? "Один кадр (фото)" : `≈ ${Math.round(F.seconds * fps)} кадров при ${fps} к/с`) : "";
}
$$("#orient button").forEach((b) => (b.onclick = () => {
  F.orient = b.dataset.orient;
  if (F.preset === "custom") {
    const lo = Math.max(F.width, F.height), sh = Math.min(F.width, F.height);
    if (F.orient === "h") [F.width, F.height] = [lo, sh]; else if (F.orient === "v") [F.width, F.height] = [sh, lo]; else F.height = F.width = sh;
  }
  updateResolution(); estimate(); saveUi();
}));
for (const id of ["width", "height"]) {
  $("#" + id).addEventListener("change", (e) => {
    const md = curMode() || {}; const mult = md.res_multiple || (md.defaults || {}).multiple || 32;
    let v = Math.max(mult * 2, Math.round((+e.target.value || 0) / mult) * mult);
    F[id] = v; F.preset = "custom"; updateResolution(); estimate(); saveUi();
  });
}
$$("#durChips button").forEach((b) => (b.onclick = () => {
  if (b.dataset.dur === "photo") F.photo = true; else { F.photo = false; F.seconds = +b.dataset.dur; }
  updateFramesInfo(); estimate(); saveUi();
}));
$("#seconds").addEventListener("input", (e) => { F.seconds = Math.max(0.5, +e.target.value || 1); F.photo = false; updateFramesInfo(); estimate(); saveUi(); });

function writeForm() {
  $("#prompt").value = F.prompt; $("#negative").value = F.negative;
  $("#steps").value = F.steps; $("#cfg").value = F.cfg; $("#fps").value = F.fps;
  $("#seed").value = F.seed; $("#seedRandom").checked = F.seedRandom; $("#seed").disabled = F.seedRandom;
  renderSeedLock();
  renderLoras();
}
// закреплённый seed виден всегда (а не только в свёрнутом «Дополнительно»): после «Повторить» / «Новый»
// легко забыть, что seed зафиксирован, и удивляться одинаковым картинкам
function renderSeedLock() {
  const el = $("#seedLock"); if (!el) return;
  el.classList.toggle("hidden", !!F.seedRandom);
  $("#seedLockN").textContent = String(F.seed);
}
$("#seedLockRandom").onclick = () => { F.seedRandom = true; writeForm(); saveUi(); if (typeof updateAdvResetInfo === "function") updateAdvResetInfo(); toast("Seed снова случайный", "ok"); };
$("#prompt").addEventListener("input", (e) => { F.prompt = e.target.value; saveUi(); });
$("#negative").addEventListener("input", (e) => { F.negative = e.target.value; saveUi(); });
$("#steps").addEventListener("input", (e) => { F.steps = Math.max(1, +e.target.value || 1); estimate(); saveUi(); });
$("#cfg").addEventListener("input", (e) => { F.cfg = +e.target.value; saveUi(); });
$("#fps").addEventListener("input", (e) => { F.fps = Math.max(1, +e.target.value || 16); updateFramesInfo(); saveUi(); });
$("#seed").addEventListener("input", (e) => { F.seed = Math.max(0, Math.floor(+e.target.value || 0)); renderSeedLock(); saveUi(); });
$("#seedRandom").onchange = (e) => { F.seedRandom = e.target.checked; $("#seed").disabled = F.seedRandom; renderSeedLock(); saveUi(); };
$("#seedDice").onclick = () => { F.seed = Math.floor(Math.random() * 2 ** 32); F.seedRandom = false; writeForm(); saveUi(); };
$("#seedCopy").onclick = () => copyText(String(F.seed));
function copyText(t, shown) {
  (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(() => toast("Скопировано: " + (shown ?? t), "ok")).catch(() => {
    const ta = h("textarea", {}, t); document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove(); toast("Скопировано: " + (shown ?? t), "ok");
  });
}

// ---------- входные файлы ----------
function refRoles(mode) { return new Set((mode && mode.reference && mode.reference.roles) || []); }
function renderDrops(mode) {
  const box = $("#drops"); box.innerHTML = "";
  const rr = refRoles(mode);
  const inputs = modeInputs(mode).filter((i) => !i.alts.some((a) => rr.has(a)));
  setVisible($("#inputsWrap"), inputs.length > 0);
  for (const inp of inputs) {
    const key = inp.id;
    const tok = inputToken(inp);
    const meta = F.filesMeta[tok] || null;
    const fileIn = h("input", { type: "file", class: "hidden", accept: inp.accept === "image" ? "image/*" : inp.accept === "video" ? "video/*" : "image/*,video/*" });
    const d = h("div", { class: "drop" + (inp.required ? " req" : "") + (tok ? " has" : ""), tabindex: "0", title: "Перетащите файл или нажмите для выбора" });
    if (tok && meta) {
      const url = "/api/input/" + encodeURIComponent(tok);
      d.append(meta.kind === "video" ? h("video", { src: url + "#t=0.1", muted: true, preload: "metadata" }) : h("img", { src: url, alt: "" }));
      d.append(h("div", { class: "cap" }, h("span", {}, inp.title + ": " + (meta.name || "")),
        h("button", { class: "btn small", onclick: (e) => { e.stopPropagation(); const n = (tagSlots(mode).find((x) => x.roles.includes(inp.alts[0])) || {}).n; inp.alts.forEach((a) => delete F.files[a]); renderDrops(mode); saveUi(); if (n && !mode.reference) tagRenumber({ [n]: null }); tagSyncPrompt(); } }, "Убрать")));
    } else {
      d.append(h("div", { class: "dl" }, inp.title), h("div", { class: "dh" }, (inp.hint || "") + " — перетащите сюда или нажмите"));
    }
    const take = async (file) => {
      if (!file) return;
      const isVideo = file.type.startsWith("video/") || /\.(mp4|mov|webm|mkv|avi|m4v|gif)$/i.test(file.name);
      if (inp.accept === "image" && isVideo) { toast("Сюда нужна картинка", "err"); return; }
      if (inp.accept === "video" && !isVideo) { toast("Сюда нужно видео", "err"); return; }
      d.classList.add("over");
      try {
        const r = await uploadFile(file);
        inp.alts.forEach((a) => delete F.files[a]);
        const role = inp.alts.length > 1 ? (inp.alts.find((a) => a.includes(r.kind)) || inp.alts[0]) : key;
        F.files[role] = r.token;
        renderDrops(mode); saveUi();
      } finally { d.classList.remove("over"); }
    };
    d.addEventListener("click", (e) => { if (e.target !== fileIn) fileIn.click(); });
    d.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } });
    fileIn.onchange = () => take(fileIn.files[0]);
    acceptDrops(d, (files) => take(files[0]));
    d.append(fileIn);
    box.append(d);
  }
}
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());

// ---------- «Пример / референс» ----------
function fmtMB(mb) { return mb >= 1000 ? (mb / 1000).toFixed(mb >= 10000 ? 0 : 1).replace(".", ",") + " ГБ" : Math.round(mb) + " МБ"; }
function refOpt(mode, id) { return (mode.options || []).find((o) => o.id === id && o.group === "ref"); }
function refChoice(mode) {
  const o = refOpt(mode, "control_preprocess"); if (!o) return null;
  if (F.opts[o.id] === undefined) F.opts[o.id] = o.default;
  return F.opts[o.id];
}
function refToolMissing(mode) {
  const o = refOpt(mode, "control_preprocess"); if (!o) return null;
  return (o.choice_missing || {})[refChoice(mode)] || null;
}
function refEstimateOpts(mode) {
  const ref = mode && mode.reference; if (!ref) return {};
  if (ref.kind === "images") return { n_refs: ref.roles.filter((r) => F.files[r]).length || 1 };
  return { preprocess: refChoice(mode) || "none", control_is_image: !!F.files.control_image && !F.files.control_video };
}
function refSourceRole(mode) { return (mode.reference.roles || []).find((r) => F.files[r]) || null; }
async function uploadFile(file) {
  if (file && file.gsOut) return outputToken(file.gsOut);
  const fd = new FormData(); fd.append("file", file, file.name);
  const r = await api("/api/upload", fd);
  F.filesMeta[r.token] = { name: r.name, kind: r.kind };
  return r;
}
function mediaThumb(tok) {
  const meta = F.filesMeta[tok] || {};
  const url = "/api/input/" + encodeURIComponent(tok);
  return meta.kind === "video" ? h("video", { src: url + "#t=0.1", muted: true, preload: "metadata", controls: true }) : h("img", { src: url, alt: "" });
}
function dropZone(opts) {
  // opts: {title, hint, accept: image|video|media, multiple, onFiles(files)}
  const fileIn = h("input", { type: "file", class: "hidden", multiple: opts.multiple ? true : undefined,
    accept: opts.accept === "image" ? "image/*" : opts.accept === "video" ? "video/*" : "image/*,video/*" });
  const d = h("div", { class: "drop" + (opts.required ? " req" : ""), tabindex: "0", role: "button", title: "Перетащите файл или нажмите для выбора" },
    h("div", { class: "dl" }, opts.title), h("div", { class: "dh" }, (opts.hint || "") + " — перетащите сюда или нажмите"), fileIn);
  const take = async (list) => {
    const files = [...(list || [])];
    if (!files.length) return;
    for (const f of files) {
      const isVideo = f.type.startsWith("video/") || /\.(mp4|mov|webm|mkv|avi|m4v|gif)$/i.test(f.name);
      if (opts.accept === "image" && isVideo) { toast("Сюда нужна картинка", "err"); return; }
      if (opts.accept === "video" && !isVideo) { toast("Сюда нужно видео", "err"); return; }
    }
    d.classList.add("over");
    try { await opts.onFiles(files); } finally { d.classList.remove("over"); }
  };
  d.addEventListener("click", (e) => { if (e.target !== fileIn) fileIn.click(); });
  d.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileIn.click(); } });
  fileIn.onchange = () => take(fileIn.files);
  acceptDrops(d, take);
  return d;
}

// ---------- перетаскивание результатов из «Задач» ----------
// Внутри приложения: карточка → любая зона файла/примера (MIME application/x-genstudio-output, файл не загружается
// заново — сервер даёт токен «out:…», и движок читает его прямо из папки результатов). Наружу: DownloadURL (браузер),
// в окне приложения — кнопка «Перетащить» (перетаскивание средствами Windows) и «Копировать файл» (буфер обмена).
const GS_MIME = "application/x-genstudio-output";
let DRAG_OUT = null;
function outFile(o) { return { name: o.name, type: o.kind === "video" ? "video/mp4" : "image/png", gsOut: o }; }
function dtOutput(dt) {
  if (!dt) return null;
  try { const t = dt.getData(GS_MIME); if (t) return JSON.parse(t); } catch (e) { /* */ }
  return [...(dt.types || [])].includes(GS_MIME) ? DRAG_OUT : null;
}
function dtHasFiles(dt) { const t = [...((dt && dt.types) || [])]; return t.includes(GS_MIME) || t.includes("Files"); }
async function outputToken(o) {
  const r = await api("/api/input/from_output", { path: o.path });
  F.filesMeta[r.token] = { name: r.name, kind: r.kind, path: r.path };
  return r;
}
// зона принимает и файлы из Проводника, и результаты из «Задач»; onFiles получает список (File или outFile)
function acceptDrops(d, onFiles) {
  d.addEventListener("dragover", (e) => { if (!dtHasFiles(e.dataTransfer)) return; e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "copy"; d.classList.add("over"); });
  d.addEventListener("dragleave", (e) => { if (!d.contains(e.relatedTarget)) d.classList.remove("over"); });
  d.addEventListener("drop", (e) => {
    e.preventDefault(); e.stopPropagation(); d.classList.remove("over");
    const o = dtOutput(e.dataTransfer);
    onFiles(o ? [outFile(o)] : [...(e.dataTransfer.files || [])]);
  });
}
function makeOutputDraggable(el, o) {
  el.draggable = true;
  el.addEventListener("dragstart", (e) => {
    DRAG_OUT = { path: o.path, name: o.name, kind: o.kind };
    const dt = e.dataTransfer;
    dt.effectAllowed = "copy";
    dt.setData(GS_MIME, JSON.stringify(DRAG_OUT));
    dt.setData("text/plain", o.name);
    // перетаскивание наружу (Chrome/Edge): Проводник получает файл по ссылке
    const mime = o.kind === "video" ? "video/mp4" : /\.jpe?g$/i.test(o.name) ? "image/jpeg" : /\.webp$/i.test(o.name) ? "image/webp" : "image/png";
    try { dt.setData("DownloadURL", `${mime}:${o.name}:${location.origin}${fileUrl(o.path)}`); } catch (e2) { /* */ }
    const img = el.querySelector("img"); if (img && img.complete) { try { dt.setDragImage(img, 24, 24); } catch (e3) { /* */ } }
    document.body.classList.add("gs-dragging");
  });
  el.addEventListener("dragend", () => { DRAG_OUT = null; document.body.classList.remove("gs-dragging"); $$(".drop.over").forEach((x) => x.classList.remove("over")); });
}
// Куда можно положить результат в текущем режиме (для меню «В референс ▸» — телефон, сенсорный экран, клавиатура)
function outputTargets(o) {
  const mode = curMode(); const list = [];
  if (!mode) return list;
  const rr = refRoles(mode);
  for (const inp of modeInputs(mode).filter((i) => !i.alts.some((a) => rr.has(a)))) {
    if (inp.accept === "image" && o.kind === "video") continue;
    if (inp.accept === "video" && o.kind !== "video") continue;
    const has = inp.alts.some((a) => F.files[a]);
    list.push({ label: inp.title + (has ? " (заменить)" : ""), run: async () => {
      const r = await outputToken(o);
      inp.alts.forEach((a) => delete F.files[a]);
      F.files[inp.alts.length > 1 ? (inp.alts.find((a) => a.includes(r.kind)) || inp.alts[0]) : inp.id] = r.token;
    } });
  }
  const ref = mode.reference;
  if (ref && ref.kind === "images" && o.kind !== "video") {
    const filled = ref.roles.filter((r) => F.files[r]);
    if (filled.length < ref.max) list.push({ label: filled.length ? `Пример ${filled.length + 1} (добавить)` : "Пример", run: async () => { const r = await outputToken(o); const role = ref.roles.find((x) => !F.files[x]); F.files[role] = r.token; return role; } });
    filled.forEach((role, i) => list.push({ label: `Пример ${i + 1} (заменить)`, run: async () => { const r = await outputToken(o); F.files[role] = r.token; } }));
  } else if (ref && !(ref.accept === "image" && o.kind === "video")) {
    list.push({ label: (refSourceRole(mode) ? "Пример (заменить)" : "Пример"), run: async () => {
      const r = await outputToken(o); ref.roles.forEach((x) => delete F.files[x]);
      const want = r.kind === "video" ? "control_video" : "control_image";
      const role = ref.roles.includes(want) ? want : ref.roles[0];
      F.files[role] = r.token; S.refMap = null; return role;
    } });
  }
  return list;
}
async function outputToRef(o) {
  const list = outputTargets(o);
  const extra = o.kind === "image" ? [{ label: "Промпт с референса (JSON)", describe: true }] : [];
  if (!list.length && !extra.length) { toast("В этом режиме нет полей для файла", "err"); return; }
  const box = h("div", { class: "ref-pick" }, h("p", { class: "muted small" }, `«${o.name}» — куда положить (режим «${(curMode() || {}).title || ""}»):`));
  const r = await new Promise((res) => {
    [...list, ...extra].forEach((t, i) => box.append(h("button", { class: "btn", onclick: () => { res(i); closeModal(undefined); } }, t.label)));
    modal("В референс", box, [{ text: "Отмена", value: undefined }]).then(() => res(undefined));
  });
  if (r === undefined) return;
  const t = [...list, ...extra][r];
  if (t.describe) { openDescribe({ path: o.path, name: o.name }); return; }
  let added; try { added = await t.run(); } catch (e) { return; }
  const mode = curMode(); renderDrops(mode); renderRef(mode); estimate(); saveUi(); updateGenButton();
  if (added) tagOnAdd(added);
  switchTab("create");
  toast(`«${o.name}» → ${t.label.replace(/ \((заменить|добавить)\)$/, "")}`, "ok");
}
async function copyOutputFile(o) {
  try { await api("/api/clipboard/files", { paths: [o.path] }); toast("Файл скопирован — вставьте его в Проводник или мессенджер (Ctrl+V)", "ok"); } catch (e) { /* toast уже показан */ }
}
// в окне приложения: зажали «Перетащить» — дальше тащит Windows (в Проводник, Telegram, Photoshop…)
function nativeDragButton(o) {
  if (!window.pywebview) return null;
  const b = h("button", { class: "btn small", title: "Зажмите и тащите в Проводник или другую программу", draggable: "false" }, "Перетащить");
  b.addEventListener("pointerdown", (e) => { if (e.button !== 0 || e.pointerType !== "mouse") return; e.preventDefault(); api("/api/native/drag", { path: o.path }, { quiet: true }).catch(() => {}); });
  b.addEventListener("click", () => toast("Зажмите кнопку и, не отпуская, тащите в нужную папку", "ok"));
  return b;
}
document.addEventListener("keydown", (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "c" || e.shiftKey || e.altKey) return;
  const a = document.activeElement;
  if (a && a.matches("input, textarea, select, [contenteditable]")) return;
  if (String(window.getSelection() || "")) return;
  const card = a && a.closest && a.closest(".hcard[data-id]");
  const it = card ? S.history.find((x) => x.id === card.dataset.id) : null;
  const o = it ? (it.outputs || [])[0] : S.currentOutput;
  if (!o || !o.path) return;
  e.preventDefault(); copyOutputFile(o);
});
function renderRef(mode) {
  const wrap = $("#refWrap");
  const ref = mode && mode.reference;
  setVisible(wrap, !!ref);
  if (!ref) return;
  $("#refTitle").textContent = ref.title || "Пример / референс";
  $("#refHint").textContent = ref.hint || "";
  const grid = $("#refGrid"); grid.innerHTML = "";
  const rerender = () => { renderRef(mode); estimate(); saveUi(); updateGenButton(); };
  // --- что взять из примера (поза / глубина / контуры / как есть)
  const pre = refOpt(mode, "control_preprocess");
  const roles = $("#refRoles"); roles.innerHTML = "";
  setVisible(roles, !!pre);
  const choice = refChoice(mode);
  if (pre) {
    for (const [v, t] of pre.choices || []) {
      const miss = (pre.choice_missing || {})[v];
      roles.append(h("button", { type: "button", role: "radio", "aria-checked": v === choice ? "true" : "false", class: v === choice ? "on" : "",
        title: (pre.hints || {})[v] || "", onclick: () => { F.opts[pre.id] = v; S.refMap = null; rerender(); } },
        t, miss ? h("span", { class: "seg-sub" }, " · нужно скачать") : null));
    }
    const hint = $("#refRoleHint"); hint.textContent = (pre.hints || {})[choice] || ""; setVisible(hint, !!hint.textContent);
  } else setVisible($("#refRoleHint"), false);
  // --- недостающий инструмент: скачать прямо здесь
  const tool = $("#refTool"); tool.innerHTML = "";
  const tm = pre ? (pre.choice_missing || {})[choice] : null;
  if (tm) {
    const queued = (S.refQueued || {})[tm.files.join(",")];
    tool.append(h("span", {}, `Для «${(pre.choices.find((c) => c[0] === choice) || [])[1] || choice}» нужен инструмент: ${tm.titles.join(", ")}. Скачивается один раз и подходит для всех моделей. `),
      h("button", { type: "button", class: "btn small primary", disabled: queued ? true : undefined, onclick: async (e) => {
        await api("/api/downloads/add", { file_ids: tm.files });
        S.refQueued = { ...(S.refQueued || {}), [tm.files.join(",")]: true };
        e.target.disabled = true; e.target.textContent = "В загрузках…";
        toast("Инструмент добавлен в загрузки", "ok");
      } }, queued ? "В загрузках…" : `Скачать (${fmtMB(tm.mb)})`));
  }
  setVisible(tool, !!tm);
  // --- файлы
  if (ref.kind === "images") {
    const filled = ref.roles.map((r) => F.files[r]).filter(Boolean);
    // уплотняем: примеры всегда идут подряд с 1
    ref.roles.forEach((r, i) => { if (filled[i]) F.files[r] = filled[i]; else delete F.files[r]; });
    filled.forEach((tok, i) => {
      const meta = F.filesMeta[tok] || {};
      const slot = h("div", { class: "drop has ref-item", title: "Перетащите сюда другую картинку, чтобы заменить" }, mediaThumb(tok),
        h("div", { class: "cap" }, h("span", {}, h("b", {}, `Пример ${i + 1}`), meta.name ? " · " + meta.name : ""),
          h("span", { class: "ref-btns" },
            filled.length > 1 ? h("button", { type: "button", class: "btn small", title: "Раньше (метки в промпте перенумеруются)", disabled: i === 0 || undefined, onclick: () => refMove(i, i - 1) }, "←") : null,
            filled.length > 1 ? h("button", { type: "button", class: "btn small", title: "Позже (метки в промпте перенумеруются)", disabled: i === filled.length - 1 || undefined, onclick: () => refMove(i, i + 1) }, "→") : null,
            h("button", { type: "button", class: "btn small", onclick: () => { delete F.files[ref.roles[i]]; const rest = filled.filter((_, j) => j !== i); ref.roles.forEach((r, k) => { if (rest[k]) F.files[r] = rest[k]; else delete F.files[r]; }); rerender(); tagRenumber(tagMapRemove(i + 1, filled.length)); } }, "Убрать"))));
      const refMove = (a, b) => { const arr = filled.slice(); [arr[a], arr[b]] = [arr[b], arr[a]]; ref.roles.forEach((r, k) => { if (arr[k]) F.files[r] = arr[k]; }); rerender(); tagRenumber({ [a + 1]: b + 1, [b + 1]: a + 1 }); };
      acceptDrops(slot, async (files) => {  // на заполненный слот — замена
        const f = files[0]; if (!f) return;
        if (f.type.startsWith("video/")) { toast("Сюда нужна картинка", "err"); return; }
        const r = await uploadFile(f); F.files[ref.roles[i]] = r.token; rerender();
      });
      grid.append(slot);
    });
    if (filled.length < ref.max) {
      grid.append(dropZone({ title: filled.length ? "Добавить пример" : "Пример", required: !filled.length, multiple: ref.max - filled.length > 1, accept: "image",
        hint: ref.max > 1 ? `картинки, ещё до ${ref.max - filled.length}` : "картинка",
        onFiles: async (files) => {
          const free = ref.roles.filter((r) => !F.files[r]);
          if (files.length > free.length) toast(`Можно добавить ещё ${free.length} — остальные пропущены`, "err");
          for (let i = 0; i < Math.min(files.length, free.length); i++) { const r = await uploadFile(files[i]); F.files[free[i]] = r.token; }
          rerender();
          for (let i = 0; i < Math.min(files.length, free.length); i++) tagOnAdd(free[i]);
        } }));
    }
    if (ref.max > 1) grid.append(h("div", { class: "muted small ref-note" }, "В промпте можно ссылаться на примеры по номеру: «человек с примера 1 в куртке с примера 2»."));
  } else {
    const role = refSourceRole(mode);
    const tok = role && F.files[role];
    if (tok) {
      const meta = F.filesMeta[tok] || {};
      const slot = h("div", { class: "drop has ref-item", title: "Перетащите сюда другой файл, чтобы заменить" }, mediaThumb(tok),
        h("div", { class: "cap" }, h("span", {}, h("b", {}, choice === "none" ? "Карта" : "Пример"), meta.name ? " · " + meta.name : ""),
          h("button", { type: "button", class: "btn small", onclick: () => { const n = (tagSlots(mode).find((x) => x.roles.includes(role)) || {}).n; ref.roles.forEach((r) => delete F.files[r]); S.refMap = null; rerender(); if (n) tagRenumber({ [n]: null }); } }, "Убрать")));
      acceptDrops(slot, async (files) => {
        const f = files[0]; if (!f) return;
        if (ref.accept === "image" && f.type.startsWith("video/")) { toast("Сюда нужна картинка", "err"); return; }
        const r = await uploadFile(f); ref.roles.forEach((x) => delete F.files[x]);
        const want = r.kind === "video" ? "control_video" : "control_image";
        F.files[ref.roles.includes(want) ? want : ref.roles[0]] = r.token; S.refMap = null; rerender();
      });
      grid.append(slot);
    } else {
      grid.append(dropZone({ title: choice === "none" ? "Готовая карта" : "Фото или видео-пример", required: true, accept: ref.accept || "media",
        hint: ref.accept === "image" ? "картинка" : "видео или одна картинка",
        onFiles: async (files) => {
          const r = await uploadFile(files[0]);
          ref.roles.forEach((x) => delete F.files[x]);
          const want = r.kind === "video" ? "control_video" : "control_image";
          const role2 = ref.roles.includes(want) ? want : ref.roles[0];
          F.files[role2] = r.token;
          S.refMap = null; rerender(); tagOnAdd(role2);
        } }));
    }
  }
  // --- сила и размер
  const ob = $("#refOpts"); ob.innerHTML = "";
  for (const o of (mode.options || []).filter((x) => x.group === "ref" && x.id !== "control_preprocess")) {
    if (F.opts[o.id] === undefined) F.opts[o.id] = o.default;
    if (o.type === "range") {
      const num = h("input", { type: "number", min: o.min, max: o.max, step: o.step, value: F.opts[o.id], "aria-label": o.title });
      const rng = h("input", { type: "range", min: o.min, max: o.max, step: o.step, value: F.opts[o.id], "aria-label": o.title });
      const sync = (v) => { const x = Math.min(o.max, Math.max(o.min, Math.round(+v * 100) / 100)); F.opts[o.id] = x; num.value = x; rng.value = x; saveUi(); };
      num.oninput = () => sync(num.value); rng.oninput = () => sync(rng.value);
      ob.append(h("div", { class: "ref-opt sl" }, h("span", { class: "muted" }, o.title), rng, num));
    } else if (o.type === "choice") {
      const sel = h("select", { "aria-label": o.title }, (o.choices || []).map(([v, t]) => h("option", { value: v }, t)));
      sel.value = F.opts[o.id];
      sel.onchange = () => { F.opts[o.id] = sel.value; saveUi(); renderRef(mode); };
      ob.append(h("div", { class: "ref-opt" }, h("span", { class: "muted" }, o.title), sel));
      if (o.id === "ref_size" && F.opts[o.id] === "ref") ob.append(h("div", { class: "muted small" }, "Размер берётся с первого примера (около 1 Мп); поле «Разрешение» ниже не используется."));
    }
  }
  // --- предпросмотр карты
  const canPreview = !!(ref.preview && pre && choice && choice !== "none");
  setVisible($("#refPreviewRow"), canPreview);
  const pb = $("#btnPreviewMap");
  const src = refSourceRole(mode);
  pb.disabled = !(canPreview && src && !tm) || !!S.refBusy;
  pb.title = !src ? "Сначала загрузите фото или видео-пример" : tm ? "Сначала скачайте инструмент" : "Сделать только карту, без генерации";
  $("#refPreviewStatus").textContent = S.refBusy ? "Делаю карту…" : !src ? "Загрузите пример, чтобы увидеть карту" : "";
  const mapBox = $("#refMap"); mapBox.innerHTML = "";
  const m = S.refMap;
  const fresh = m && src && m.src === F.files[src] && m.kind === choice;
  if (fresh) {
    mapBox.append(h("div", { class: "drop has ref-item" }, mediaThumb(m.token),
      h("div", { class: "cap" }, h("span", {}, h("b", {}, "Карта: "), (pre.choices.find((c) => c[0] === choice) || [])[1] || ""),
        h("button", { type: "button", class: "btn small", title: "Подставить карту вместо примера — при генерации обработка не повторяется",
          onclick: () => { const r = m.kind_out === "video" ? "control_video" : "control_image"; ref.roles.forEach((x) => delete F.files[x]); F.files[ref.roles.includes(r) ? r : ref.roles[0]] = m.token; F.opts[pre.id] = "none"; S.refMap = null; rerender(); toast("Карта подставлена как готовая («Как есть»)", "ok"); } },
          "Использовать эту карту"))));
  }
  setVisible(mapBox, !!fresh);
  pb.onclick = async () => {
    const r0 = refSourceRole(mode); if (!r0) return;
    S.refBusy = true; renderRef(mode);
    try {
      const res = await api("/api/preprocess", { kind: choice, model_id: F.model, seconds: mode.is_video ? F.seconds : 0,
        files: { [r0]: F.files[r0] } });
      F.filesMeta[res.token] = { name: res.name, kind: res.kind };
      S.refMap = { token: res.token, kind: choice, kind_out: res.kind, src: F.files[r0] };
    } catch (e) { /* toast уже показан */ } finally { S.refBusy = false; if (curMode() === mode) renderRef(mode); }
  };
  if (typeof tagSyncPrompt === "function") tagSyncPrompt();
}

// ---------- опции режима ----------
function renderOptions(mode) {
  const box = $("#optsWrap"); box.innerHTML = "";
  const opts = (mode.options || []).filter((o) => o.group !== "ref");
  setVisible(box, opts.length > 0);
  if (mode.notes) { box.append(h("div", { class: "muted small" }, mode.notes)); setVisible(box, true); }
  for (const o of opts) {
    if (F.opts[o.id] === undefined) F.opts[o.id] = o.default;
    const row = h("div", { class: "row gap wrap mt" });
    if (o.type === "bool") {
      const cb = h("input", { type: "checkbox", checked: F.opts[o.id] ? true : undefined });
      cb.onchange = () => { F.opts[o.id] = cb.checked; estimate(); saveUi(); };
      row.append(h("label", { class: "check" }, cb, o.title));
    } else if (o.type === "choice") {
      const sel = h("select", {}, (o.choices || []).map(([v, t]) => h("option", { value: v }, t)));
      sel.value = F.opts[o.id] ?? o.default;
      sel.onchange = () => { F.opts[o.id] = sel.value; saveUi(); };
      row.append(h("span", { class: "muted" }, o.title), sel);
    } else {
      const inp = h("input", { type: o.type === "number" ? "number" : "text", value: F.opts[o.id] ?? "" });
      inp.oninput = () => { F.opts[o.id] = o.type === "number" ? +inp.value : inp.value; saveUi(); };
      row.append(h("span", { class: "muted" }, o.title), inp);
    }
    if (o.needs_extra && o.extra_installed === false) {
      row.append(h("span", { class: "badge warn" }, "не скачано"),
        h("button", { class: "btn small", onclick: async () => { await api("/api/downloads/add", { file_ids: o.extra_files || [] }); toast("Добавлено в загрузки", "ok"); } }, "Скачать"));
    }
    box.append(row);
  }
}

// ---------- LoRA ----------
async function loadLoras() {
  try { S.loras = await api("/api/loras", undefined, { quiet: true }); } catch (e) { S.loras = []; }
  fillLoraSelect();
  renderLoras();
  renderLoraLib();
}
// LoRA для текущей модели — сверху; для других моделей и без описания — отдельными группами (всё равно можно выбрать)
function loraGroups(list, modelId) {
  const g = { this: [], other: [], unknown: [] };
  for (const l of list || []) g[!l.for_model ? "unknown" : l.for_model === modelId ? "this" : "other"].push(l);
  return g;
}
function loraTitle(l) { return l.title || l.name || l.file; }
function fillLoraSelect() {
  const sel = $("#loraAdd"); sel.innerHTML = "";
  sel.append(h("option", { value: "" }, (S.loras || []).length ? "+ Добавить LoRA…" : "LoRA не найдены"));
  const g = loraGroups(S.loras, F.model);
  const m = curModel();
  const grp = (label, items, fmt) => { if (items.length) sel.append(h("optgroup", { label }, items.map((l) => h("option", { value: l.file }, fmt(l))))); };
  grp(m ? `Для этой модели (${m.name})` : "Для этой модели", g.this, (l) => `${loraTitle(l)} (${fmtGB(l.size_gb)})`);
  grp("Для другой модели", g.other, (l) => `${loraTitle(l)} — для другой модели: ${l.for_model_name || l.for_model}${l.for_model_installed === false ? " (не установлена)" : ""}`);
  grp("Модель неизвестна (свои файлы)", g.unknown, (l) => `${loraTitle(l)} (${fmtGB(l.size_gb)})`);
}
// «Для модели X — она не установлена» + «Скачать X (N ГБ)»
function loraForInfo(l, modelId) {
  const box = h("div", { class: "lora-for" });
  if (!l || !l.for_model) { box.append(h("span", { class: "badge", title: "LoRA без описания: неизвестно, для какой модели она сделана" }, "модель неизвестна")); return box; }
  if (l.for_model === modelId) { box.append(h("span", { class: "badge ok" }, "для этой модели")); return box; }
  if (modelId) box.append(h("span", { class: "badge warn", title: "LoRA сделана для другой модели — с этой результат, скорее всего, будет испорчен" }, `для другой модели: ${l.for_model_name || l.for_model}`));
  else box.append(h("span", { class: "badge" }, `для модели: ${l.for_model_name || l.for_model}`));
  if (l.for_model_installed === false) box.append(baseDownloadRow(l.for_model_download, l.for_model_name || l.for_model));
  return box;
}
function baseDownloadRow(dl, name) {
  const row = h("div", { class: "lora-dl" }, h("span", { class: "muted small" }, `Для модели ${name} — она не установлена.`));
  if (!dl) return row;
  if (dl.downloading) { row.append(h("span", { class: "badge" }, "скачивается…")); return row; }
  if (dl.manual) { row.append(h("button", { class: "btn small", onclick: () => switchTab("models") }, `Открыть «${name}» в «Моделях»`)); return row; }
  row.append(h("button", { class: "btn small primary", title: dl.variant_title ? `Вариант: ${dl.variant_title}` : "", onclick: (e) => downloadBase(dl.model_id, name, e.target) },
    `Скачать ${name} (${fmtGB(dl.need_gb)})`));
  return row;
}
async function downloadBase(modelId, name, btn) {
  if (btn) btn.disabled = true;
  try {
    const r = await api("/api/models/download_base", { model_id: modelId });
    toast(r.already ? `«${name}» уже установлена` : `Скачивание «${name}» (${r.variant_title}) началось — прогресс в «Моделях» и вверху окна`, "ok");
    loadLoras();
  } catch (e) { if (btn) btn.disabled = false; }
}
function renderLoraLib() {
  const box = $("#loraLib"); if (!box) return;
  box.innerHTML = "";
  const list = S.loras || [];
  if (!list.length) { box.textContent = "LoRA не найдены. Скачайте с Civitai («Создать» → LoRA → «Найти LoRA») или добавьте свой файл."; return; }
  box.className = "";
  for (const l of list) {
    box.append(h("div", { class: "list-row" }, h("div", { class: "p" }, loraTitle(l), h("div", { class: "muted small" }, `${l.file} · ${fmtGB(l.size_gb)}`), loraForInfo(l, null))));
  }
}
$("#loraAdd").onchange = (e) => {
  const f = e.target.value; if (!f) return;
  if (!F.loras.find((l) => l.file === f)) F.loras.push({ file: f, strength: 1.0 });
  e.target.value = ""; renderLoras(); saveUi();
};
$("#loraRefresh").onclick = loadLoras;
function renderLoras() {
  const box = $("#loraList"); box.innerHTML = "";
  for (const l of F.loras) {
    const num = h("input", { type: "number", min: "-2", max: "2", step: "0.05", value: l.strength });
    const rng = h("input", { type: "range", min: "-2", max: "2", step: "0.05", value: l.strength });
    const sync = (v) => { l.strength = Math.round(+v * 100) / 100; num.value = l.strength; rng.value = l.strength; saveUi(); };
    num.oninput = () => sync(num.value); rng.oninput = () => sync(rng.value);
    const meta = (S.loras || []).find((x) => x.file === l.file) || {};
    box.append(h("div", { class: "lora-item" }, h("div", { class: "nm", title: l.file }, meta.title || meta.name || l.file),
      h("button", { class: "btn small", onclick: () => { F.loras = F.loras.filter((x) => x !== l); renderLoras(); saveUi(); } }, "Убрать"),
      h("div", { class: "sl" }, loraForInfo(meta.file ? meta : null, F.model)),
      h("div", { class: "sl" }, h("span", { class: "muted small" }, "Сила"), rng, num),
      meta.trained_words && meta.trained_words.length ? h("div", { class: "words muted" }, "Слова-триггеры: " + meta.trained_words.join(", ")) : null));
  }
  $("#loraCount").textContent = F.loras.length ? `(${F.loras.length})` : "";
  const bb = $("#loraBake"); if (bb) bb.disabled = !F.loras.length;
}
$("#loraBake").onclick = () => openBake({ model: F.model, variant: (curModel() || {}).variant, loras: F.loras.map((l) => ({ ...l })) });

// ---------- прогноз ----------
let estSeq = 0;
const estimate = debounce(async () => {
  if (typeof camOnFormChange === "function") camOnFormChange();
  const mode = curMode(); if (!mode) return;
  const seq = ++estSeq;
  let r;
  try {
    r = await api("/api/estimate", { model_id: F.model, mode_id: F.mode, width: F.width, height: F.height,
      seconds: F.seconds, photo: F.photo || !mode.is_video, steps: F.steps, image_only: !mode.is_video, ...refEstimateOpts(mode) }, { quiet: true });
  } catch (e) { $("#fcLine").textContent = "Прогноз недоступен: " + e.message; return; }
  if (seq !== estSeq) return;
  S.est = r;
  const c = r.current;
  const what = !mode.is_video || F.photo ? "это фото" : "это видео";
  const src = c.source === "calibrated" ? "по замеру" : "оценка";
  const line = $("#fcLine"); line.innerHTML = "";
  line.append(h("b", {}, c.seconds ? fmtDur(c.seconds) : "—"), ` на ${what}`, h("span", { class: "fc-src" }, src));
  if (c.fits === "offload") line.append(h("span", { class: "badge warn", style: "margin-left:6px" }, "с выгрузкой в ОЗУ"));
  const t = $("#fcTable"); t.innerHTML = "";
  const hr = h("tr", {}, h("th", { title: `${r.table_dims[0]}×${r.table_dims[1]}` }, "480p")), vr = h("tr", {}, h("td", { class: "muted" }, "время"));
  for (const x of r.table) { hr.append(h("th", {}, x.label)); vr.append(h("td", {}, x.seconds ? fmtDur(x.seconds, false) : "—")); }
  t.append(hr, vr);
  const w = $("#genWarn"), b = $("#genBlocked");
  w.textContent = r.warn || ""; setVisible(w, !!r.warn);
  b.textContent = r.blocked || ""; setVisible(b, !!r.blocked);
  updateGenButton();
}, 250);
function missingInputs() {
  const mode = curMode(); if (!mode) return [];
  return modeInputs(mode).filter((i) => i.required && !inputToken(i)).map((i) => i.title);
}
function updateGenButton() {
  const btn = $("#btnGenerate");
  const busy = S.job && !["done", "error", "stopped"].includes(S.job.status);
  const blocked = S.est && S.est.blocked;
  const mode = curMode();
  const modeMissing = mode && ((mode.missing_files || []).length || (mode.missing_models || []).length);
  const toolMissing = mode && refToolMissing(mode);
  btn.disabled = !!(blocked || modeMissing || toolMissing || !mode || (busy && S.job && S.job.kind === "calibrate"));
  btn.title = blocked ? S.est.blocked : modeMissing ? "Сначала скачайте файлы для этого режима" : toolMissing ? "Сначала скачайте инструмент для выбранной обработки примера"
    : busy ? "Поставить эту работу в очередь — она начнётся сама после текущей" : "";
  const qn = (S.live && S.live.queue || []).length;
  const vn = $("#verCount") ? verCount() : 1;
  if ($("#verHint")) renderVerHint();
  $("#btnGenLabel").textContent = (busy ? (qn ? `В очередь (сейчас ${qn})` : "В очередь") : "Создать") + (vn > 1 ? ` × ${vn}` : "");
  btn.classList.toggle("queue-mode", !!busy);
  setVisible(btn, true); setVisible($("#btnStop"), !!busy);
}

// ---------- генерация ----------
async function generate() {
  const mode = curMode(); if (!mode) return;
  if (S.est && S.est.blocked) { toast(S.est.blocked, "err"); return; }
  const miss = missingInputs();
  if (miss.length) { toast("Добавьте: " + miss.join(", "), "err"); return; }
  if (!F.prompt.trim() && !modeInputs(mode).length) { toast("Напишите промпт", "err"); $("#prompt").focus(); return; }
  const m = curModel();
  const params = { prompt: F.prompt, negative: F.negative, width: F.width, height: F.height, steps: F.steps, cfg: F.cfg,
    seed: F.seedRandom ? -1 : F.seed, loras: F.loras.map((l) => ({ file: l.file, strength: l.strength })),
    te_device: F.teCpu ? "cpu" : "default" };
  if (mode.is_video) { params.fps = F.fps; if (F.photo) params.photo = true; else params.seconds = F.seconds; } else params.photo = true;
  if (F.custom) { const c = (m.custom || []).find((x) => x.id === F.custom); if (c) { params.model_file = c.comfy_name; params.custom_id = c.id; } }
  if (F.camera && F.camera.enabled) params.camera = { ...F.camera };   // текст о кадре добавит сервер при отправке
  const files = {};
  for (const [k, v] of Object.entries(F.files)) if (v) files[k] = v;
  const allowed = allowedRoles(mode);
  for (const k of Object.keys(files)) if (!allowed.has(k)) delete files[k];
  for (const o of mode.options || []) if (F.opts[o.id] !== undefined) params[o.id] = F.opts[o.id];
  $("#genError").classList.add("hidden");
  const n = verCount();
  // несколько версий: тот же промпт и настройки, разный seed (случайный или seed, seed+1, …);
  // первая начинается сразу, остальные встают в очередь отдельными карточками
  let queued = 0, started = false;
  for (let i = 0; i < n; i++) {
    const pi = { ...params, seed: F.seedRandom ? -1 : Number(F.seed) + i };
    try {
      const job = await api("/api/generate", { model_id: F.model, mode_id: F.mode, params: pi, files });
      if (job && job.queued) queued++;
      else { started = true; S.job = job; renderJob(job); }
    } catch (e) { break; /* toast уже показан */ }
  }
  if (n > 1 && (queued || started)) toast(`Версий: ${queued + (started ? 1 : 0)} — смотрите карточки в «Задачах»` + (F.seedRandom ? "" : ` (seed ${F.seed}…${Number(F.seed) + n - 1})`), "ok");
  else if (queued) toast(`Поставлено в очередь. Начнётся само после текущей работы.`, "ok");
}
function verCount() {
  const v = Math.round(Number($("#verCount").value) || 1);
  return Math.max(1, Math.min(16, v));
}
function renderVersions() {
  const n = verCount();
  $("#verCount").value = n;
  F.versions = n;
  try { localStorage.setItem("gs_versions", String(n)); } catch (e) { /* */ }
  updateGenButton();
}
function renderVerHint() {
  const n = verCount();
  const one = S.est && S.est.current && S.est.current.seconds;
  $("#verHint").textContent = n > 1 ? (F.seedRandom ? "у каждой свой случайный seed" : `seed ${F.seed}…${Number(F.seed) + n - 1}`) + (one ? ` · всего ${fmtDur(one * n)}` : "") : "";
  $("#verMinus").disabled = n <= 1; $("#verPlus").disabled = n >= 16;
}
$("#verMinus").onclick = () => { $("#verCount").value = verCount() - 1; renderVersions(); };
$("#verPlus").onclick = () => { $("#verCount").value = verCount() + 1; renderVersions(); };
$("#verCount").addEventListener("change", renderVersions);
$("#verCount").addEventListener("input", () => { if ($("#verCount").value !== "") renderVersions(); });
try { const sv = Number(localStorage.getItem("gs_versions")); if (sv > 1) $("#verCount").value = sv; } catch (e) { /* */ }
$("#btnGenerate").onclick = generate;
$("#btnStop").onclick = () => api("/api/stop", {});
$("#btnStop").title = "Остановить текущую работу (очередь продолжится со следующей)";
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    if ($("#screen-create").classList.contains("on") && !$("#btnGenerate").disabled) { e.preventDefault(); generate(); }
  }
  if (e.key === "Escape") { if (!$("#lightbox").classList.contains("hidden")) closeLightbox(); else if (!$("#modal").classList.contains("hidden")) closeModal(undefined); }
});

function renderJob(job) {
  S.job = job;
  const wrap = $("#progWrap");
  if (!job) { setVisible(wrap, false); updateGenButton(); return; }
  const active = !["done", "error", "stopped"].includes(job.status);
  const calib = job.kind === "calibrate";
  setVisible(wrap, active || job.status === "done" && Date.now() - (S.doneAt || 0) < 4000);
  const bar = $("#progBar"); const prog = bar.parentElement;
  const indet = active && (job.percent === null || job.percent === undefined);
  prog.classList.toggle("indet", indet);
  bar.style.width = (job.percent || 0) + "%";
  const bakeJ = job.kind === "bake";
  const descJ = ["describe", "describe_edit", "describe_gloss", "enhance"].includes(job.kind);
  $("#progPhase").textContent = (calib ? `Замер скорости ${job.calib_index}/${job.calib_total}: ` : bakeJ ? "Вшивание LoRA: " : job.kind === "describe_edit" ? "Правка описания: " : job.kind === "describe_gloss" ? "Перевод пунктов: " : job.kind === "enhance" ? "Улучшить промпт: " : descJ ? "Описание референса: " : "") + (job.phase || "");
  $("#progEta").textContent = active ? `прошло ${fmtClock(job.elapsed)}` + (job.eta !== null && job.eta !== undefined ? ` · осталось ${fmtDur(job.eta)}` : "") : "";
  const ge = $("#genError");
  if (job.status === "error" && job.error) { ge.textContent = job.error; setVisible(ge, true); } else if (active) setVisible(ge, false);
  if (S.lastJobId !== job.id || S.lastJobStatus !== job.status) {
    const was = S.lastJobStatus;
    S.lastJobId = job.id; S.lastJobStatus = job.status;
    if (job.status === "done" && was && was !== "done") {
      S.doneAt = Date.now();
      if (!calib && job.outputs && job.outputs.length) { showOutput(job.outputs[0], job.history_id); Promise.resolve(loadHistory()).then(() => renderGenInfo(job.history_id)); toast("Готово за " + fmtClock(job.elapsed), "ok"); }
      if (calib) { toast("Замер скорости завершён — прогноз уточнён", "ok"); renderSettings(); }
      if (bakeJ) {
        toast(`Свои веса «${(job.extra || {}).name || ""}» готовы — выберите их в списке «Модель» на вкладке «Создать»`, "ok");
        Promise.resolve(reloadSettings()).then(() => { renderCustom(); loadInstalled(); });
      }
      estimate();
    }
    if (descJ && job.status === "done" && was && was !== "done" && !DS.isOpen && !ES.isOpen) toast(job.kind === "enhance" ? "Промпт улучшен — откройте его в «Задачах»" : job.kind === "describe_edit" ? "Правка описания готова — откройте её в «Задачах»" : "Описание референса готово — откройте его в «Задачах»", "ok");
    if (descJ && job.status === "error" && was && was !== "error" && !DS.isOpen && !ES.isOpen) toast("Описание референса не удалось: " + job.error, "err");
    if (job.status === "error" && was && was !== "error" && calib) toast("Замер не удался: " + job.error, "err");
    if (job.status === "error" && was && was !== "error" && bakeJ) toast("Вшивание LoRA не удалось: " + job.error, "err");
  }
  const ci = $("#calibInfo");
  if (calib && ci) ci.textContent = active ? `Идёт замер ${job.calib_index}/${job.calib_total}: ${job.phase}` : job.status === "done" ? "Замер завершён." : job.error || "";
  updateGenButton();
  if (DS.isOpen) describeLive(job);
  if (ES.isOpen) enhanceLive(job);
}

// ---------- превью и лайтбокс ----------
function showOutput(o, hid) {
  S.currentOutput = o;
  const st = $("#previewStage"); st.innerHTML = "";
  const url = fileUrl(o.path);
  const el = o.kind === "video" ? h("video", { src: url, controls: true, autoplay: true, loop: true, muted: true, playsinline: true })
    : h("img", { src: url, alt: "" });
  el.addEventListener("click", (e) => { if (o.kind !== "video" || e.offsetY < el.clientHeight - 50) { e.preventDefault(); openLightbox(o); } });
  if (o.kind !== "video") makeOutputDraggable(el, o);
  st.append(el);
  $("#previewInfo").textContent = o.name;
  $$(".hcard").forEach((c) => c.classList.toggle("sel", c.dataset.id === hid));
  renderGenInfo(hid);
}
$("#pvZoom").onclick = () => S.currentOutput && openLightbox(S.currentOutput);
$("#pvOpen").onclick = () => S.currentOutput && api("/api/open", { path: S.currentOutput.path, select: true });
$("#pvFolder").onclick = () => api("/api/open", { path: S.currentOutput ? S.currentOutput.path : S.settings.output_dir, select: !!S.currentOutput });
$("#histOutDir").onclick = () => S.settings && api("/api/open", { path: S.settings.output_dir });

const LB = { scale: 1, x: 0, y: 0, el: null, w: 0, h: 0 };
function openLightbox(o) {
  const st = $("#lbStage"); st.innerHTML = "";
  const url = fileUrl(o.path);
  const el = o.kind === "video" ? h("video", { src: url, controls: true, autoplay: true, loop: true, muted: true }) : h("img", { src: url, alt: "", draggable: "false" });
  LB.el = el; st.append(el);
  setVisible($("#lightbox"), true);
  const ready = () => { LB.w = el.naturalWidth || el.videoWidth || 800; LB.h = el.naturalHeight || el.videoHeight || 450; el.style.width = LB.w + "px"; el.style.height = LB.h + "px"; lbFit(); };
  if (o.kind === "video") el.addEventListener("loadedmetadata", ready, { once: true }); else if (el.complete) ready(); else el.onload = ready;
}
function lbApply() {
  if (!LB.el) return;
  LB.el.style.transform = `translate(${LB.x}px, ${LB.y}px) scale(${LB.scale})`;
  $("#lbZoom").textContent = Math.round(LB.scale * 100) + "%";
}
function lbFit() {
  const st = $("#lbStage"); const W = st.clientWidth, H = st.clientHeight;
  LB.scale = Math.min(W / LB.w, H / LB.h, 1) || 1;
  LB.x = (W - LB.w * LB.scale) / 2; LB.y = (H - LB.h * LB.scale) / 2; lbApply();
}
function lb100() { const st = $("#lbStage"); LB.scale = 1; LB.x = (st.clientWidth - LB.w) / 2; LB.y = (st.clientHeight - LB.h) / 2; lbApply(); }
function closeLightbox() { setVisible($("#lightbox"), false); $("#lbStage").innerHTML = ""; LB.el = null; }
$("#lbFit").onclick = lbFit; $("#lb100").onclick = lb100; $("#lbClose").onclick = closeLightbox;
(() => {
  const st = $("#lbStage"); let drag = null;
  st.addEventListener("wheel", (e) => {
    e.preventDefault();
    const r = st.getBoundingClientRect(); const mx = e.clientX - r.left, my = e.clientY - r.top;
    const k = Math.exp(-e.deltaY * 0.0015); const ns = Math.min(16, Math.max(0.05, LB.scale * k));
    LB.x = mx - ((mx - LB.x) * ns) / LB.scale; LB.y = my - ((my - LB.y) * ns) / LB.scale; LB.scale = ns; lbApply();
  }, { passive: false });
  st.addEventListener("pointerdown", (e) => { if (e.target.tagName === "VIDEO" && e.offsetY > e.target.clientHeight * LB.scale - 50) return; drag = { x: e.clientX, y: e.clientY, ox: LB.x, oy: LB.y }; st.classList.add("drag"); st.setPointerCapture(e.pointerId); });
  st.addEventListener("pointermove", (e) => { if (!drag) return; LB.x = drag.ox + e.clientX - drag.x; LB.y = drag.oy + e.clientY - drag.y; lbApply(); });
  st.addEventListener("pointerup", () => { drag = null; st.classList.remove("drag"); });
  st.addEventListener("dblclick", () => (LB.scale < 0.99 || LB.scale > 1.01 ? lb100() : lbFit()));
  window.addEventListener("resize", () => { if (!$("#lightbox").classList.contains("hidden")) lbFit(); });
})();

// ---------- история ----------
async function loadHistory() {
  try { S.history = await api("/api/history?limit=500", undefined, { quiet: true }); } catch (e) { S.history = []; }
  renderHistory();
  if (!S.currentOutput) { const it = S.history.find((x) => x.exists && x.outputs && x.outputs.length); if (it) showOutput(it.outputs[0], it.id); }
}
function renderHistory() {
  const g = $("#histGrid"); g.innerHTML = "";
  g.append(taskLiveBox());
  const q = $("#histSearch").value.trim().toLowerCase();
  const items = S.history.filter((it) => !q || (it.params.prompt || "").toLowerCase().includes(q) || (it.model_name || "").toLowerCase().includes(q));
  if (!items.length && !taskLiveBox().childElementCount) g.append(h("div", { class: "muted" }, S.history.length ? "Ничего не найдено" : "Пока пусто — созданные фото и видео появятся здесь."));
  for (const it of items.slice(0, S.histShown)) {
    const o = (it.outputs || [])[0];
    const th = h("div", { class: "hthumb", onclick: () => o && it.exists && showOutput(o, it.id) });
    if (o && it.exists) {
      th.append(o.kind === "video" ? h("video", { src: fileUrl(o.path) + "#t=0.1", muted: true, preload: "metadata" }) : h("img", { src: fileUrl(o.path), loading: "lazy", alt: "" }));
      th.append(h("span", { class: "kind" }, o.kind === "video" ? "видео" : "фото"));
    } else th.append(h("span", { class: "muted small" }, "файл удалён"));
    if (o && it.exists) { makeOutputDraggable(th, o); th.title = "Перетащите в поле файла или примера — или в Проводник"; }
    const p = it.params || {};
    g.append(h("div", { class: "hcard", dataset: { id: it.id }, tabindex: "-1" }, th,
      h("div", { class: "hmeta" }, p.scene_ref && p.scene_ref.label ? h("div", { class: "hscene" }, "Сцена · " + p.scene_ref.label) : null,
        h("div", { class: "pr", title: p.prompt || "" }, (p.prompt_user != null ? p.prompt_user : p.prompt) || "(без промпта)"),
        h("div", {}, `${it.model_name || it.model_id} · ${p.width}×${p.height}` + (p.frames > 1 ? ` · ${p.frames} к.` : "") + ` · ${fmtDate(it.ts)}`),
        h("div", { class: "hp" }, `шаги ${p.steps ?? "—"} · CFG ${p.cfg ?? "—"} · seed ${p.seed ?? "—"}` + ((p.loras || []).length ? ` · LoRA ${p.loras.length}` : ""))),
      h("div", { class: "hact" },
        h("button", { class: "btn small", onclick: () => rerun(it), title: "Загрузить эти настройки в форму" }, "Повторить"),
        h("button", { class: "btn small", onclick: () => copyText(String(p.seed)), title: "Скопировать seed" }, "Seed"),
        o && it.exists ? h("button", { class: "btn small", title: "Положить в поле файла или пример текущего режима (без повторной загрузки)", onclick: () => outputToRef(o) }, "В референс ▸") : null,
        o && it.exists ? h("button", { class: "btn small", title: "Скопировать сам файл (Ctrl+C) — вставить в Проводник или мессенджер", onclick: () => copyOutputFile(o) }, "Копировать файл") : null,
        o && it.exists ? nativeDragButton(o) : null,
        o ? h("button", { class: "btn small", title: "Показать в папке", onclick: () => api("/api/open", { path: o.path, select: true }) }, "Показать в папке") : null,
        o && it.exists && o.kind === "image" ? h("button", { class: "btn small", title: "Промпт с референса (JSON): описать эту картинку", onclick: () => openDescribe({ path: o.path, name: o.name }) }, "Описать") : null,
        h("button", { class: "btn small", onclick: () => delHistory(it) }, "Удалить"))));
  }
  setVisible($("#histMore"), items.length > S.histShown);
}
$("#histSearch").addEventListener("input", debounce(renderHistory, 200));
$("#histMore").onclick = () => { S.histShown += 60; renderHistory(); };
async function delHistory(it) {
  const cb = h("input", { type: "checkbox" });
  const r = await modal("Удалить из «Задач»", h("div", {}, h("p", {}, "Убрать эту работу из «Задач»?"), h("label", { class: "check" }, cb, "Удалить и сам файл с диска")),
    [{ text: "Отмена", value: false }, { text: "Удалить", value: true, cls: "danger" }]);
  if (!r) return;
  await api("/api/history/delete", { id: it.id, files: cb.checked });
  loadHistory();
}
function rerun(it) {
  const p = it.params || {};
  const m = S.installed.find((x) => x.id === it.model_id);
  if (!m) { toast("Эта модель сейчас не установлена", "err"); return; }
  F.model = it.model_id; F.custom = "";
  if (p.model_file) { const c = (m.custom || []).find((x) => x.comfy_name === p.model_file); if (c) F.custom = c.id; }
  F.mode = it.mode_id;
  F.camera = p.camera ? { ...p.camera, enabled: true } : { ...(F.camera || {}), enabled: false };
  if (typeof CAM !== "undefined" && CAM.built) { if (CAM.view) CAM.view.setState(F.camera); camBuildControls(); }
  if (typeof camDescribe === "function") camDescribe();
  Object.assign(F, { prompt: p.prompt_user != null ? p.prompt_user : p.prompt || "", negative: p.negative || "", steps: p.steps || F.steps, cfg: p.cfg ?? F.cfg,
    fps: p.fps || F.fps, seed: p.seed ?? 0, seedRandom: false, loras: (p.loras || []).map((l) => ({ ...l })),
    width: p.width, height: p.height, preset: "custom", teCpu: p.te_device === "cpu" });
  F.orient = p.width === p.height ? "s" : p.width > p.height ? "h" : "v";
  if (p.photo || p.frames === 1) F.photo = true; else { F.photo = false; F.seconds = p.seconds || F.seconds; }
  F.files = { ...(it.files || {}) };
  for (const tok of Object.values(F.files)) if (!F.filesMeta[tok]) F.filesMeta[tok] = { name: String(tok).split("/").pop(), kind: /\.(mp4|mov|webm|mkv|avi|m4v|gif)$/i.test(tok) ? "video" : "image" };
  $("#modelSelect").value = F.model + (F.custom ? "|" + F.custom : "");
  onModelChange(false);
  $("#controls").scrollTop = 0;
  writeForm();
  toast("Настройки загружены, seed закреплён: " + F.seed + " — «Случайный» у кнопки «Создать» вернёт новый seed на каждый запуск", "ok");
}

// ====================== МОДЕЛИ ======================
async function refreshCatalog() {
  try { S.catalog = await api("/api/catalog", undefined, { quiet: true }); } catch (e) { return; }
  renderCatalog($("#catalogList"), S.catalog, { wizard: false });
  renderDownloads(S.live ? S.live.downloads : { items: [] });
  renderExtraDirs(); renderCustom();
}
function forecastText(fc) {
  if (!fc) return "";
  const parts = [];
  if (fc["480p_1s"]) parts.push(`480p 1 с ${fmtDur(fc["480p_1s"].seconds)}`);
  if (fc["480p_5s"]) parts.push(`5 с ${fmtDur(fc["480p_5s"].seconds)}`);
  if (fc.photo) parts.push(`фото ${fmtDur(fc.photo.seconds)}`);
  return parts.length ? "Прогноз: " + parts.join(" · ") : "";
}
function variantOf(m, vid) { return m.variants.find((v) => v.id === vid) || m.variants[0]; }
function renderCatalog(box, cat, opts) {
  box.innerHTML = "";
  const only = !opts.wizard && $("#catOnlyInstalled").checked;
  for (const m of cat.models) {
    if (only && !m.installed_variant && !m.variants.some((v) => v.partial || v.downloading || v.paused)) continue;
    if (!m.supported || !m.variants.length) {
      if (only) continue;
      box.append(h("div", { class: "mcard" }, h("div", {}, h("div", { class: "mhead" }, h("div", { class: "mname" }, m.name)),
        h("div", { class: "badges" }, h("span", { class: "badge" }, m.kind === "video" ? "Видео" : m.kind === "describe" ? "Инструмент: фото → JSON-промпт" : "Фото"), m.params_b ? h("span", { class: "badge" }, m.params_b + "B") : null, censorBadge(m.censorship), nsfwBadge(m.censorship)),
        m.pros.length ? h("ul", { class: "pros" }, m.pros.map((p) => h("li", {}, p))) : null, m.cons.length ? h("ul", { class: "cons" }, m.cons.map((p) => h("li", {}, p))) : null),
        h("div", { class: "mside" }, h("span", { class: "verdict no" }, "Недоступна в приложении"), m.unsupported_reason ? h("div", { class: "muted small" }, m.unsupported_reason) : null,
          (m.links || [])[0] ? h("button", { class: "btn", onclick: () => api("/api/open_url", { url: m.links[0] }) }, "Открыть страницу") : null)));
      continue;
    }
    const vid = opts.wizard ? (WZ.sel[m.id] ? WZ.sel[m.id].variant : m.selected_variant) : (m.installed_variant || m.selected_variant);
    const v = variantOf(m, vid);
    const card = h("div", { class: "mcard", dataset: { model: m.id } });
    const head = h("div", { class: "mhead" }, h("div", { class: "mname" }, m.name));
    const badges = h("div", { class: "badges" },
      h("span", { class: "badge" }, m.kind === "video" ? "Видео" : m.kind === "image" ? "Фото" : m.kind === "describe" ? "Инструмент: фото → JSON-промпт" : m.kind || ""),
      m.params_b ? h("span", { class: "badge" }, m.params_b + "B") : null,
      m.license ? h("span", { class: "badge", title: "Лицензия" }, m.license) : null,
      censorBadge(m.censorship));
    if (m.installed_variant) badges.append(h("span", { class: "badge ok" }, "Установлена"));
    else if (v && v.partial) badges.append(h("span", { class: "badge warn" }, "Частично скачана"));
    if (m.variants.some((x) => x.update)) badges.append(h("span", { class: "badge warn" }, "Доступно обновление"));
    const left = h("div", {}, head, badges);
    if (m.description) left.append(h("p", { class: "muted" }, m.description));
    if (m.censorship && m.censorship.note) left.append(h("div", { class: "muted small mt" }, m.censorship.note));
    if (m.pros.length) left.append(h("ul", { class: "pros" }, m.pros.map((p) => h("li", {}, p))));
    if (m.cons.length) left.append(h("ul", { class: "cons" }, m.cons.map((p) => h("li", {}, p))));
    const side = h("div", { class: "mside" });
    const vsel = h("select", { "aria-label": "Вариант" });
    for (const x of m.variants) vsel.append(h("option", { value: x.id, title: `${x.title} — ${fmtGB(x.size_gb)} — ${x.verdict.text}` }, `${x.installed ? "✓ " : ""}${x.title} — ${fmtGB(x.size_gb)}`));
    vsel.title = `${v.title} — ${fmtGB(v.size_gb)} — ${v.verdict.text}`;
    vsel.value = v.id;
    vsel.onchange = async () => {
      if (opts.wizard) { WZ.sel[m.id] = { ...(WZ.sel[m.id] || { on: false }), variant: vsel.value }; renderCatalog(box, cat, opts); updateWzTotal(); }
      else { await api("/api/models/select_variant", { model_id: m.id, variant_id: vsel.value }); m.selected_variant = vsel.value; if (!m.installed_variant) refreshCatalog(); else renderCatalog(box, cat, opts); }
    };
    if (m.variants.length > 1) side.append(vsel); else side.append(h("div", { class: "small" }, `${v.title} — ${fmtGB(v.size_gb)}`));
    side.append(h("div", {}, h("span", { class: "verdict " + v.verdict.level }, v.verdict.text), v.verdict.reason ? h("div", { class: "muted small" }, v.verdict.reason) : null));
    const fct = forecastText(m.forecast);
    if (fct && v.verdict.level !== "no") side.append(h("div", { class: "mfc" }, fct));
    if (v.note) side.append(h("div", { class: "muted small" }, v.note));
    const files = h("details", { class: "mfiles" }, h("summary", {}, `Файлы (${v.files.length})`),
      v.files.map((f) => h("div", {}, `${f.installed ? "✓" : "·"} ${f.filename} — ${fmtGB(f.size_gb)}` + (f.installed && f.source && f.source !== "download" ? " (подключён)" : "") + (f.update ? " — есть обновление" : ""))));
    side.append(files);
    // прогресс
    const dls = v.files.map((f) => f.download).filter(Boolean).filter((d) => d.status !== "done");
    if (dls.length) {
      const tot = dls.reduce((a, d) => a + (d.total || 0), 0), done = dls.reduce((a, d) => a + (d.done || 0), 0);
      side.append(h("div", { class: "progress", dataset: { prog: m.id } }, h("div", { class: "bar", style: `width:${tot ? (100 * done) / tot : 0}%` })));
      side.append(h("div", { class: "muted small", dataset: { progtxt: m.id } }, ""));
    }
    if (v.error) side.append(h("div", { class: "note err" }, v.error));
    const acts = h("div", { class: "mactions" });
    if (v.manual) {
      const mf = v.files.find((f) => f.manual && !f.installed);
      if (mf && mf.repo_url) acts.append(h("button", { class: "btn", onclick: () => api("/api/open_url", { url: mf.repo_url }) }, "Открыть страницу"));
      acts.append(h("button", { class: "btn", onclick: () => attachManual(m, v) }, "Подключить скачанный файл…"));
    }
    if (opts.wizard) {
      if (!v.installed && !v.manual) {
        const on = WZ.sel[m.id] ? WZ.sel[m.id].on : false;
        const cb = h("input", { type: "checkbox", checked: on || undefined });
        cb.onchange = () => { WZ.sel[m.id] = { variant: vsel.value || v.id, on: cb.checked }; card.classList.toggle("sel", cb.checked); updateWzTotal(); };
        acts.append(h("label", { class: "check btn" }, cb, v.need_gb ? `Скачать (${fmtGB(v.need_gb)})` : "Скачать"));
        card.classList.toggle("sel", on);
      } else if (v.installed) acts.append(h("span", { class: "badge ok" }, "Уже есть"));
    } else {
      if (v.downloading) acts.append(h("button", { class: "btn", onclick: () => v.files.forEach((f) => f.download && api("/api/downloads/pause", { file_id: f.id })) }, "Пауза"));
      if (v.paused || v.error) acts.append(h("button", { class: "btn primary", onclick: () => v.files.forEach((f) => f.download && api("/api/downloads/resume", { file_id: f.id })) }, "Продолжить"));
      if (v.downloading || v.paused || v.error) acts.append(h("button", { class: "btn", onclick: async () => { if (await confirmDlg("Отменить загрузку и удалить недокачанные части?", "Отменить загрузку", true)) v.files.forEach((f) => f.download && api("/api/downloads/cancel", { file_id: f.id })); } }, "Отменить"));
      if (!v.installed && !v.downloading && !v.paused && !v.manual && !v.error) acts.append(h("button", { class: "btn primary", disabled: v.verdict.level === "no" ? undefined : undefined, onclick: () => downloadModel(m, v) }, v.need_gb ? `Скачать (${fmtGB(v.need_gb)})` : "Скачать"));
      if (v.update) acts.append(h("button", { class: "btn primary", onclick: () => api("/api/updates/apply", { file_ids: v.files.filter((f) => f.update).map((f) => f.id) }).then(() => toast("Обновление добавлено в загрузки", "ok")) }, "Обновить"));
      if (v.installed || v.partial) acts.append(h("button", { class: "btn", onclick: () => deleteModel(m, v) }, "Удалить"));
    }
    side.append(acts);
    // дополнительные модули (управление глубиной, первый+последний кадр, ускоряющие LoRA)
    if ((m.extras || []).length) {
      const exBox = h("div", { class: "mfiles" }, h("div", { class: "muted small" }, "Дополнительно:"));
      for (const ex of m.extras) {
        const line = h("div", { class: "row gap wrap", style: "margin:4px 0" });
        if (opts.wizard) {
          if (ex.installed) line.append(h("span", { class: "badge ok" }, "есть"), h("span", {}, ex.title));
          else {
            const sel = WZ.sel[m.id] = WZ.sel[m.id] || { variant: v.id, on: false };
            if (!sel.extras) sel.extras = (m.extras || []).filter((e) => e.default_selected && !e.installed).map((e) => e.id);
            const cb = h("input", { type: "checkbox", checked: sel.extras.includes(ex.id) ? true : undefined });
            cb.onchange = () => { sel.extras = cb.checked ? [...new Set([...sel.extras, ex.id])] : sel.extras.filter((x) => x !== ex.id); updateWzTotal(); };
            line.append(h("label", { class: "check" }, cb, ex.need_gb ? `${ex.title} (${fmtGB(ex.need_gb)})` : ex.title));
          }
        } else {
          line.append(h("span", { class: "grow" }, ex.title + ` — ${fmtGB(ex.size_gb)}`));
          if (ex.installed) line.append(h("span", { class: "badge ok" }, "установлено"), h("button", { class: "btn small", onclick: async () => { if (await confirmDlg(`Удалить «${ex.title}»?`, "Удалить", true)) { await api("/api/models/delete", { model_id: m.id, extra_id: ex.id }); refreshCatalog(); loadInstalled(); } } }, "Удалить"));
          else if (ex.downloading) line.append(h("span", { class: "badge warn" }, "загружается"));
          else if (ex.paused) line.append(h("button", { class: "btn small", onclick: () => ex.files.forEach((f) => api("/api/downloads/resume", { file_id: f.id })) }, "Продолжить"));
          else line.append(h("button", { class: "btn small", onclick: async () => { await api("/api/models/download", { model_id: m.id, extras: [ex.id] }); toast("Добавлено в загрузки", "ok"); refreshCatalog(); } }, ex.need_gb ? `Скачать (${fmtGB(ex.need_gb)})` : "Скачать"));
        }
        exBox.append(line);
      }
      side.append(exBox);
    }
    card.append(left, side);
    box.append(card);
  }
  if (!box.children.length) box.append(h("div", { class: "muted" }, only ? "Нет установленных моделей." : "Каталог пуст."));
}
function updateCatalogProgress(d) {
  if (!S.catalog) return;
  const by = {}; for (const i of d.items) by[i.file_id] = i;
  for (const m of S.catalog.models) {
    const el = $(`[data-prog="${m.id}"] .bar`); if (!el || !m.variants.length) continue;
    const v = variantOf(m, m.installed_variant || m.selected_variant);
    const its = v.files.map((f) => by[f.id]).filter(Boolean);
    const tot = its.reduce((a, x) => a + (x.total || 0), 0), done = its.reduce((a, x) => a + (x.done || 0), 0);
    const sp = its.reduce((a, x) => a + (x.speed || 0), 0);
    el.style.width = (tot ? (100 * done) / tot : 0) + "%";
    const t = $(`[data-progtxt="${m.id}"]`);
    if (t) t.textContent = `${fmtBytes(done)} из ${fmtBytes(tot)}` + (sp ? ` · ${fmtBytes(sp)}/с · осталось ${fmtDur((tot - done) / sp)}` : "");
  }
}
async function downloadModel(m, v) {
  if (v.verdict.level === "no" && !(await confirmDlg(`На этом компьютере модель не запустится (${v.verdict.reason}). Всё равно скачать?`, "Скачать"))) return;
  const free = S.settings ? S.settings.models_free_gb : null;
  if (free !== null && free !== undefined && v.need_gb > free) { toast(`Не хватает места: нужно ${fmtGB(v.need_gb)}, свободно ${fmtGB(free)}`, "err"); return; }
  const r = await api("/api/models/download", { model_id: m.id, variant_id: v.id });
  if (r.manual && r.manual.length) toast("Часть файлов нужно скачать вручную со страницы модели", "err");
  toast("Добавлено в загрузки", "ok"); refreshCatalog();
}
async function deleteModel(m, v) {
  if (!(await confirmDlg(`Удалить «${m.name} — ${v.title}»? Общие файлы, нужные другим моделям, останутся. Файлы, подключённые из чужих папок, будут только отключены.`, "Удалить", true))) return;
  const r = await api("/api/models/delete", { model_id: m.id, variant_id: v.id });
  toast(`Удалено файлов: ${r.removed.length}` + (r.detached.length ? `, отключено: ${r.detached.length}` : "") + (r.kept_shared.length ? `, оставлено общих: ${r.kept_shared.length}` : ""), "ok");
  refreshCatalog(); loadInstalled();
}
async function attachManual(m, v) {
  const f = v.files.find((x) => x.manual && !x.installed) || v.files.find((x) => !x.installed);
  if (!f) return;
  const path = await pickFile("", `Файл ${f.filename}`);
  if (!path) return;
  const name = path.split(/[\\/]/).pop();
  if (name.toLowerCase() !== f.filename.toLowerCase() && !(await confirmDlg(`Имя файла «${name}» отличается от ожидаемого «${f.filename}». Подключить всё равно?`, "Подключить"))) return;
  const act = await modal("Как подключить файл", h("p", {}, "Оставить файл на месте или перенести его в папку моделей GenStudio?"),
    [{ text: "Отмена", value: null }, { text: "Скопировать", value: "copy" }, { text: "Переместить", value: "move" }, { text: "Оставить на месте", value: "attach", cls: "primary" }]);
  if (!act) return;
  const r = await api("/api/models/attach_file", { file_id: f.id, path, action: act });
  if (r.errors && r.errors.length) toast(r.errors.join("; "), "err"); else toast(act === "attach" ? "Файл подключён" : "Файл переносится…", "ok");
  refreshCatalog(); loadInstalled();
}
function renderDownloads(d) {
  const box = $("#dlList"); if (!box) return;
  const items = d.items || [];
  setVisible($("#dlPanel"), items.length > 0);
  box.innerHTML = "";
  const stTxt = { queued: "В очереди", downloading: "Загрузка", paused: "Пауза", done: "Готово", error: "Ошибка" };
  for (const i of items) {
    const row = h("div", { class: "dl-item" }, h("div", { class: "nm" }, i.title),
      h("div", { class: "row gap wrap" },
        i.status === "downloading" || i.status === "queued" ? h("button", { class: "btn small", onclick: () => api("/api/downloads/pause", { file_id: i.file_id }) }, "Пауза") : null,
        i.status === "paused" || i.status === "error" ? h("button", { class: "btn small primary", onclick: () => api("/api/downloads/resume", { file_id: i.file_id }) }, "Продолжить") : null,
        i.status !== "done" ? h("button", { class: "btn small", onclick: () => api("/api/downloads/cancel", { file_id: i.file_id }) }, "Отменить") : null),
      h("div", { class: "progress" }, h("div", { class: "bar", style: `width:${i.percent || (i.status === "done" ? 100 : 0)}%` })),
      h("div", { class: "st" }, `${stTxt[i.status] || i.status} · ${fmtBytes(i.done)} из ${fmtBytes(i.total)}` +
        (i.status === "downloading" && i.speed ? ` · ${fmtBytes(i.speed)}/с · осталось ${fmtDur(i.eta)}` : "") + (i.error ? ` · ${i.error}` : "")));
    box.append(row);
  }
}
$("#dlPauseAll").onclick = () => api("/api/downloads/pause", {});
$("#dlResumeAll").onclick = () => api("/api/downloads/resume", {});
$("#dlClear").onclick = () => api("/api/downloads/clear", {});
$("#catOnlyInstalled").onchange = () => S.catalog && renderCatalog($("#catalogList"), S.catalog, { wizard: false });
$("#catCheckUpd").onclick = async (e) => {
  e.target.disabled = true;
  try { const r = await api("/api/updates/check", {}); const n = Object.keys(r.files || {}).length; toast(n ? `Найдено обновлений файлов: ${n}` : "Все модели актуальны", "ok"); refreshCatalog(); }
  finally { e.target.disabled = false; }
};

// ---------- папки других программ ----------
function renderExtraDirs() {
  const box = $("#extraDirs"); box.innerHTML = "";
  const s = S.settings; if (!s) return;
  for (const ex of s.extra_model_dirs || []) {
    box.append(h("div", { class: "list-row" }, h("div", { class: "p" }, ex.path, h("div", { class: "muted small" }, `${ex.layout === "forge" ? "Forge/A1111" : "ComfyUI"}: ` + Object.keys(ex.types || {}).join(", "))),
      h("button", { class: "btn small", onclick: async () => { await api("/api/extra_dirs/remove", { path: ex.path }); await reloadSettings(); refreshCatalog(); } }, "Отключить")));
  }
}
$("#extraAdd").onclick = async () => {
  const p = await pickFolder("", "Папка моделей другой программы"); if (!p) return;
  const r = await api("/api/extra_dirs/add", { path: p });
  toast(r.layout === "flat" ? `Подключено файлов: ${r.attached}` : `Папка подключена (${r.layout === "forge" ? "Forge" : "ComfyUI"}), узнано моделей каталога: ${r.matched}`, "ok");
  await reloadSettings(); refreshCatalog(); loadInstalled(); loadLoras();
};

// ---------- свои веса ----------
function renderCustom() {
  const box = $("#customList"); box.innerHTML = "";
  const s = S.settings; if (!s) return;
  const names = {}; if (S.catalog) for (const m of S.catalog.models) names[m.id] = m.name;
  for (const c of s.custom_models || []) {
    const bk = c.baked;
    const info = h("div", { class: "p" }, c.name, h("div", { class: "muted small" }, `на основе ${names[c.base_model_id] || c.base_model_id}` + (bk ? ` · ${bk.variant_title || bk.variant || ""}${bk.part_title ? " · " + bk.part_title : ""}` : "") + ` · ${c.path}` + (c.path_low ? ` + ${c.path_low}` : "")));
    if (bk) info.append(h("div", { class: "small baked" }, "Вшиты LoRA: " + (bk.loras || []).map((l) => `${l.title || l.file} (сила ${l.strength}${l.target && l.target !== "both" ? ", " + (l.target === "high" ? "high noise" : "low noise") : ""})`).join(", ")));
    box.append(h("div", { class: "list-row" }, info,
      h("button", { class: "btn small", onclick: async () => {
        let del = false;
        if ((c.merged_files || []).length) {
          const r = await modal("Убрать свои веса", h("p", {}, `«${c.name}» — файл создан вшиванием LoRA. Удалить его с диска или только убрать из списка?`),
            [{ text: "Отмена", value: null }, { text: "Только убрать из списка", value: "keep" }, { text: "Удалить файл с диска", value: "del", cls: "danger" }]);
          if (!r) return; del = r === "del";
        }
        await api("/api/custom_models/remove", { id: c.id, delete_files: del }); await reloadSettings(); renderCustom(); loadInstalled();
      } }, "Убрать")));
  }
}
$("#customAdd").onclick = async () => {
  const path = await pickFile("", "Файл своих весов (.safetensors / .gguf)"); if (!path) return;
  if (!S.catalog) S.catalog = await api("/api/catalog");
  const base = h("select", {}, S.catalog.models.map((m) => h("option", { value: m.id }, m.name)));
  const name = h("input", { type: "text", value: path.split(/[\\/]/).pop().replace(/\.[^.]+$/, ""), class: "grow" });
  const dir = h("select", {}, h("option", { value: "diffusion_models" }, "Только основная модель (diffusion_models)"), h("option", { value: "checkpoints" }, "Чекпойнт целиком (checkpoints)"));
  const act = h("select", {}, h("option", { value: "attach" }, "Оставить на месте"), h("option", { value: "copy" }, "Скопировать в папку моделей"), h("option", { value: "move" }, "Переместить в папку моделей"));
  const body = h("div", {}, h("p", { class: "muted" }, path),
    h("div", { class: "field" }, h("label", {}, "Архитектура (модель каталога)"), base),
    h("div", { class: "field" }, h("label", {}, "Название"), name),
    h("div", { class: "field" }, h("label", {}, "Тип файла"), dir),
    h("div", { class: "field" }, h("label", {}, "Как подключить"), act),
    h("p", { class: "muted small" }, "Веса должны быть той же архитектуры, что и выбранная модель каталога: остальные файлы (VAE, энкодер) возьмутся от неё."));
  const ok = await modal("Свои веса", body, [{ text: "Отмена", value: false }, { text: "Добавить", value: true, cls: "primary" }]);
  if (!ok) return;
  const r = await api("/api/custom_models/add", { path, base_model_id: base.value, name: name.value, dir: dir.value, action: act.value });
  if (r.errors && r.errors.length) toast(r.errors.join("; "), "err"); else toast("Добавлено", "ok");
  await reloadSettings(); renderCustom(); loadInstalled();
};
$("#loraImport").onclick = async () => {
  const path = await pickFile("", "Файл LoRA"); if (!path) return;
  const act = await modal("Добавить LoRA", h("p", {}, path), [{ text: "Отмена", value: null }, { text: "Скопировать в папку моделей", value: "copy" }, { text: "Оставить на месте", value: "attach", cls: "primary" }]);
  if (!act) return;
  const r = await api("/api/import/apply", { items: [{ path, kind: "lora", action: act }] });
  if (r.errors && r.errors.length) toast(r.errors.join("; "), "err"); else toast("LoRA добавлена", "ok");
  loadLoras();
};

// ---------- импорт (общий блок для мастера и вкладки «Модели») ----------
function makeImportBox(root) {
  const folders = [];
  const list = h("div", { class: "imp-folders" });
  const res = h("div", {});
  const renderFolders = () => {
    list.innerHTML = "";
    for (const f of folders) list.append(h("div", { class: "list-row" }, h("div", { class: "p" }, f), h("button", { class: "btn small", onclick: () => { folders.splice(folders.indexOf(f), 1); renderFolders(); } }, "Убрать")));
  };
  const addBtn = h("button", { class: "btn", onclick: async () => { const p = await pickFolder("", "Папка с моделями"); if (p && !folders.includes(p)) { folders.push(p); renderFolders(); } } }, "Добавить папку…");
  const scanBtn = h("button", { class: "btn primary", onclick: async () => {
    if (!folders.length) { toast("Сначала добавьте папку", "err"); return; }
    scanBtn.disabled = true; scanBtn.textContent = "Поиск…";
    try { renderScan(await api("/api/import/scan", { paths: folders })); } finally { scanBtn.disabled = false; scanBtn.textContent = "Найти модели"; }
  } }, "Найти модели");
  root.append(list, h("div", { class: "row gap wrap" }, addBtn, scanBtn), res);
  const renderScan = (r) => {
    res.innerHTML = "";
    if (r.errors.length) res.append(h("div", { class: "note warn" }, r.errors.join("\n")));
    res.append(h("div", { class: "muted small mt" }, `Просмотрено файлов: ${r.scanned}. Узнано: ${r.matched.length}, LoRA: ${r.loras.length}, не распознано: ${r.unknown.length}.`));
    const rows = [];
    const actSel = (def = "attach") => { const s = h("select", {}, h("option", { value: "attach" }, "Подключить на месте"), h("option", { value: "move" }, "Переместить"), h("option", { value: "copy" }, "Скопировать"), h("option", { value: "skip" }, "Пропустить")); s.value = def; return s; };
    if (r.matched.length) {
      const t = h("table", { class: "imp-table" }, h("thead", {}, h("tr", {}, h("th", {}, "Файл"), h("th", {}, "Модель"), h("th", {}, "Действие"))));
      const tb = h("tbody");
      for (const m of r.matched) {
        const s = actSel(m.installed || m.already ? "skip" : "attach");
        rows.push(() => s.value !== "skip" && { path: m.path, kind: "catalog", file_id: m.file_id, action: s.value });
        tb.append(h("tr", {}, h("td", {}, m.name, h("div", { class: "muted small" }, `${fmtGB(m.size_gb)} · ${m.path}`)),
          h("td", {}, (m.models || []).join(", ") || m.file_id, m.size_ok === null ? h("div", { class: "muted small" }, "размер не проверен") : null, m.installed ? h("div", { class: "muted small" }, "уже установлен") : null), h("td", {}, s)));
      }
      t.append(tb); res.append(h("div", { class: "imp-section" }, h("h3", {}, "Модели из каталога"), t));
    }
    if (r.loras.length) {
      const t = h("table", { class: "imp-table" }, h("thead", {}, h("tr", {}, h("th", {}, "LoRA"), h("th", {}, "Действие"))));
      const tb = h("tbody");
      for (const l of r.loras) {
        const s = actSel(l.already ? "skip" : "attach");
        rows.push(() => s.value !== "skip" && { path: l.path, kind: "lora", action: s.value });
        tb.append(h("tr", {}, h("td", {}, l.name, h("div", { class: "muted small" }, `${fmtGB(l.size_gb)} · ${l.path}`)), h("td", {}, s)));
      }
      t.append(tb); res.append(h("div", { class: "imp-section" }, h("h3", {}, "LoRA"), t));
    }
    if (r.unknown.length) {
      const t = h("table", { class: "imp-table" }, h("thead", {}, h("tr", {}, h("th", {}, "Файл"), h("th", {}, "Тип"), h("th", {}, "Действие"))));
      const tb = h("tbody");
      const types = (S.boot && S.boot.type_titles) || {};
      const models = (S.catalog || WZ.catalog || { models: [] }).models;
      for (const u of r.unknown) {
        const ty = h("select", {}, h("option", { value: "" }, "— выберите тип —"), Object.entries(types).map(([k, v]) => h("option", { value: k }, v)),
          h("option", { value: "custom" }, "Свои веса для модели каталога…"));
        ty.value = u.guess || "";
        const base = h("select", { class: "hidden" }, models.map((m) => h("option", { value: m.id }, m.name)));
        ty.onchange = () => setVisible(base, ty.value === "custom");
        const s = actSel(u.already ? "skip" : "skip");
        ty.addEventListener("change", () => { if (ty.value && s.value === "skip") s.value = "attach"; });
        rows.push(() => s.value !== "skip" && ty.value && (ty.value === "custom"
          ? { path: u.path, kind: "custom", base_model_id: base.value, action: s.value }
          : { path: u.path, kind: ty.value === "loras" ? "lora" : "manual", dir: ty.value, action: s.value }));
        tb.append(h("tr", {}, h("td", {}, u.name, h("div", { class: "muted small" }, `${fmtGB(u.size_gb)} · ${u.path}`), u.note ? h("div", { class: "muted small" }, u.note) : null),
          h("td", {}, ty, base, u.guess_reason ? h("div", { class: "muted small" }, "Предположение: " + u.guess_reason) : null), h("td", {}, s)));
      }
      t.append(tb); res.append(h("div", { class: "imp-section" }, h("h3", {}, "Не распознаны"), h("p", { class: "muted small" }, "Укажите тип вручную, если хотите использовать эти файлы."), t));
    }
    if (rows.length) {
      const apply = h("button", { class: "btn primary mt", onclick: async () => {
        const items = rows.map((f) => f()).filter(Boolean);
        if (!items.length) { toast("Ничего не выбрано", "err"); return; }
        if (items.some((i) => i.action !== "attach") && !(S.settings && S.settings.models_dir) && !WZ.modelsDir()) { toast("Сначала выберите папку моделей", "err"); return; }
        if (WZ.active && WZ.modelsDir() && !(S.settings && S.settings.models_dir)) await api("/api/settings", { models_dir: WZ.modelsDir() });
        const r2 = await api("/api/import/apply", { items });
        toast(`Подключено: ${r2.attached}` + (r2.jobs.length ? `, переносится: ${r2.jobs.length}` : "") + (r2.errors.length ? `. Ошибки: ${r2.errors.join("; ")}` : ""), r2.errors.length ? "err" : "ok");
        apply.disabled = true;
        await reloadSettings(); if (WZ.active) WZ.reloadCatalog(); else refreshCatalog(); loadInstalled(); loadLoras();
      } }, "Применить");
      res.append(apply);
    }
  };
}
let importJobsShown = null;
function renderImportJobs(jobs) {
  if (importJobsShown === null) { importJobsShown = new Set(jobs.filter((j) => j.status !== "running").map((j) => j.id)); }
  for (const j of jobs) {
    if (j.status === "done" && !importJobsShown.has(j.id)) { importJobsShown.add(j.id); toast(`Файл ${j.title} ${j.action === "move" ? "перемещён" : "скопирован"}`, "ok"); refreshCatalog(); loadInstalled(); }
    if (j.status === "error" && !importJobsShown.has(j.id)) { importJobsShown.add(j.id); toast(`Не удалось перенести ${j.title}: ${j.error}`, "err"); }
  }
  const run = jobs.filter((j) => j.status === "running");
  if (run.length) { const p = $("#dlPill"); const t = run.reduce((a, j) => a + j.total, 0), d = run.reduce((a, j) => a + j.done, 0); if (!p.textContent) { p.innerHTML = ""; p.append(h("span", { class: "dot warn" }), `Перенос файлов ${t ? Math.round((100 * d) / t) : 0}%`); } }
}

// ====================== НАСТРОЙКИ ======================
async function reloadSettings() { S.settings = await api("/api/settings", undefined, { quiet: true }); return S.settings; }
async function renderSettings() {
  if (typeof renderVoiceSettings === "function") renderVoiceSettings();
  const s = await reloadSettings();
  if (document.activeElement !== $("#setModelsDir")) $("#setModelsDir").value = s.models_dir || "";
  if (document.activeElement !== $("#setOutDir")) $("#setOutDir").value = s.output_dir || "";
  $("#setModelsFree").textContent = s.models_free_gb !== null ? `Свободно: ${fmtGB(s.models_free_gb)}` : "";
  $("#setOutFree").textContent = s.output_free_gb !== null ? `Свободно: ${fmtGB(s.output_free_gb)}` : "";
  $("#setCatalogUrl").value = s.catalog_url || "";
  $("#tokenInfo").textContent = s.hf_token_set ? "Токен сохранён." : "Токен не задан.";
  $("#civitaiInfo").textContent = s.civitai_token_set ? "Ключ Civitai сохранён." : "Ключ не задан — большинство LoRA скачиваются и без него.";
  $("#setCivitaiNsfw").checked = s.civitai_nsfw !== false;
  $("#setCivitaiBlur").checked = s.civitai_blur !== false;
  const ad = $("#attachedDirs"); ad.innerHTML = "";
  const types = (S.boot && S.boot.type_titles) || {};
  for (const [t, list] of Object.entries(s.attached_dirs || {})) for (const p of list) {
    ad.append(h("div", { class: "list-row" }, h("div", { class: "p" }, `${types[t] || t}: ${p}`), h("button", { class: "btn small", onclick: async () => { await api("/api/attached_dirs/remove", { dir: t, path: p }); renderSettings(); } }, "Отключить")));
  }
  if (!ad.children.length) ad.textContent = "Нет";
  renderHw();
  renderEngineInfo();
  fillCalibSelect();
  $("#calibInfo").textContent = s.calibrated ? "Прогноз уточнён замерами на этом компьютере." : "Замеров ещё не было — прогноз по таблице видеокарт.";
}
function renderHw() {
  const hw = S.hw; if (!hw) return;
  const g = hw.gpu;
  const kv = $("#hwInfo"); kv.innerHTML = "";
  const add = (k, v) => kv.append(h("div", {}, k), h("div", {}, v ?? "—"));
  add("Видеокарта", g ? g.name : "не найдена");
  if (g) {
    add("Видеопамять", g.vram_gb ? fmtGB(g.vram_gb) : g.unified ? "общая с ОЗУ" : "—");
    if (g.vendor === "nvidia") { add("Архитектура", `${g.arch_name || ""} ${g.arch ? "(" + g.arch + ")" : ""}`); add("Драйвер", `${g.driver || "—"}` + (hw.cuda ? ` · CUDA ${hw.cuda}` : "")); }
    else add("Драйвер", g.driver || "—");
  }
  add("ОЗУ", fmtGB(hw.ram_gb));
  add("Процессор", hw.cpu);
  const t = hw.flavor_titles || {};
  add("Сборка движка", (t[hw.engine_flavor] || hw.engine_flavor || "неизвестно") + (hw.flavor_mismatch ? ` (нужна: ${t[hw.expected_flavor] || hw.expected_flavor})` : ""));
  const w = $("#hwWarn"); w.innerHTML = "";
  for (const x of hw.warnings || []) w.append(h("div", { class: "note warn" }, x));
  if (hw.capability && hw.capability.level !== "ok") w.append(h("div", { class: "note " + (hw.capability.level === "no" ? "err" : "warn") }, hw.capability.reason));
}
async function renderEngineInfo() {
  const st = S.live; if (!st) return;
  const e = st.engine, u = st.updates || {};
  const kv = $("#engineInfo"); kv.innerHTML = "";
  const add = (k, v) => kv.append(h("div", {}, k), h("div", {}, v ?? "—"));
  const stTxt = { ready: "готов", starting: "запускается", stopped: "остановлен", missing: "не найден", error: "ошибка", external: e.ready ? "подключён (внешний)" : "подключение…" };
  add("Состояние", (stTxt[e.status] || e.status) + (e.error ? " — " + e.error : ""));
  add("Версия ComfyUI", u.engine_version || "—");
  const eu = u.engine || {};
  add("Последняя версия", eu.latest ? eu.latest + (eu.available ? " — доступно обновление" : " — актуально") : "не проверялась");
  add("Проверка обновлений", u.last_check ? fmtDate(u.last_check) : "ещё не было");
  add("Папка движка", e.engine_dir);
  $("#engUpdate").disabled = !!(st.engine_task && st.engine_task.running) || e.status === "external";
  $("#engReinstall").disabled = !!(st.engine_task && st.engine_task.running) || e.status === "external";
  $("#engUpdate").classList.toggle("primary", !!eu.available);
  $("#engReinstall").classList.toggle("primary", !!(S.hw && S.hw.flavor_mismatch));
  const lg = $("#engLog");
  if (st.engine_task && (st.engine_task.running || st.engine_task.rc !== null)) {
    if (!S._logBusy) {
      S._logBusy = true;
      try { const l = await api("/api/engine/task_log", undefined, { quiet: true }); lg.textContent = l.log + (l.rc !== null && !l.running ? `\n— Завершено, код ${l.rc}` : ""); lg.scrollTop = lg.scrollHeight; setVisible(lg, true); }
      catch (err) { /* */ } finally { S._logBusy = false; }
    }
  }
}
$("#engCheck").onclick = async (e) => { e.target.disabled = true; try { await api("/api/updates/check", {}); toast("Проверка завершена", "ok"); renderEngineInfo(); } finally { e.target.disabled = false; } };
$("#engUpdate").onclick = async () => { if (await confirmDlg("Обновить движок ComfyUI? Он будет остановлен на время обновления.", "Обновить")) { await api("/api/engine/update", {}); setVisible($("#engLog"), true); } };
$("#engRestart").onclick = () => api("/api/engine/restart", {}).then(() => toast("Движок перезапускается", "ok"));
$("#engReinstall").onclick = reinstallEngine;
$("#hwRefresh").onclick = async () => { S.hw = await api("/api/hardware?refresh=1"); renderHw(); renderBanners(); loadInstalled(); toast("Железо определено заново", "ok"); };
$("#setupAgain").onclick = () => openWizard();
$("#openLogs").onclick = () => api("/api/open", { path: S.settings.appdata + (S.settings.appdata.includes("\\") ? "\\logs" : "/logs") });
$$("[data-pick]").forEach((b) => (b.onclick = async () => { const inp = $("#" + b.dataset.pick); const p = await pickFolder(inp.value); if (p) inp.value = p; }));
$$("[data-open]").forEach((b) => (b.onclick = () => { const v = $("#" + b.dataset.open).value; if (v) api("/api/open", { path: v }); }));
$("#setSaveDirs").onclick = async () => {
  await api("/api/settings", { models_dir: $("#setModelsDir").value.trim(), output_dir: $("#setOutDir").value.trim() });
  toast("Папки сохранены, движок перезапускается", "ok"); renderSettings(); loadInstalled();
};
$("#setTokenSave").onclick = async () => { await api("/api/settings", { hf_token: $("#setToken").value.trim() }); $("#setToken").value = ""; toast("Сохранено", "ok"); renderSettings(); };
$("#setCatalogSave").onclick = async () => { await api("/api/settings", { catalog_url: $("#setCatalogUrl").value.trim() }); toast("Сохранено", "ok"); };
function fillCalibSelect() {
  const s = $("#calibModel"); const cur = s.value; s.innerHTML = "";
  const vids = S.installed.filter((m) => m.modes.some((x) => x.is_video));
  for (const m of vids) s.append(h("option", { value: m.id }, m.name));
  if (!vids.length) s.append(h("option", { value: "" }, "нет установленных видеомоделей"));
  if (cur) s.value = cur;
  $("#calibRun").disabled = !vids.length;
}
$("#calibRun").onclick = async () => { await api("/api/calibrate", { model_id: $("#calibModel").value }); $("#calibInfo").textContent = "Замер запущен…"; };
$("#calibReset").onclick = async () => { if (await confirmDlg("Сбросить замеры скорости для этого компьютера?", "Сбросить")) { await api("/api/calibration/reset", {}); renderSettings(); estimate(); } };

// ====================== МАСТЕР ======================
const WZ = {
  active: false, step: 0, info: null, catalog: null, sel: {},
  modelsDir: () => $("#wzModelsDir").value.trim(),
  async reloadCatalog() { WZ.catalog = await api("/api/catalog"); renderCatalog($("#wzCatalog"), WZ.catalog, { wizard: true }); updateWzTotal(); },
};
async function openWizard() {
  WZ.active = true; WZ.step = 0;
  setVisible($("#wizard"), true);
  $("#wzHw").innerHTML = '<div class="muted">Определяем железо…</div>';
  const info = await api("/api/setup/info");
  WZ.info = info; WZ.catalog = info.catalog; S.hw = info.hardware;
  // выбор моделей по умолчанию — только то, что пойдёт на этом железе
  WZ.sel = {};
  for (const m of info.catalog.models) {
    const v = variantOf(m, m.selected_variant);
    if (!v) continue;
    WZ.sel[m.id] = { variant: v.id, on: !!(m.default_selected && !v.installed && !v.manual && v.verdict.level !== "no") };
  }
  renderWzHw(info.hardware);
  $("#wzModelsDir").value = info.suggested_models_dir || "";
  $("#wzOutDir").value = info.output_dir || "";
  renderWzDisks(info.hardware.disks);
  renderWzExisting(info.existing);
  renderCatalog($("#wzCatalog"), WZ.catalog, { wizard: true });
  wzGo(0);
}
function renderWzHw(hw) {
  const box = $("#wzHw"); box.innerHTML = "";
  const g = hw.gpu;
  const card = (k, v, s) => box.append(h("div", { class: "hw-card" }, h("div", { class: "k" }, k), h("div", { class: "v" }, v), s ? h("div", { class: "s" }, s) : null));
  card("Видеокарта", g ? g.name : "не найдена", g ? (g.vendor === "nvidia" ? `${g.arch_name || ""} ${g.arch || ""}`.trim() : (g.vendor || "").toUpperCase()) : "генерация только на процессоре");
  card("Видеопамять", g ? (g.vram_gb ? fmtGB(g.vram_gb) : g.unified ? "общая" : "—") : "—", g && g.unified ? "общая с ОЗУ" : "");
  card("Драйвер", g ? g.driver || "—" : "—", g && g.vendor === "nvidia" ? (hw.driver_ok ? "поддерживает CUDA 13" : `нужен ${hw.min_driver}+`) : "");
  card("ОЗУ", fmtGB(hw.ram_gb), hw.cpu);
  const big = (hw.disks || []).reduce((a, d) => (d.free_gb > (a ? a.free_gb : -1) ? d : a), null);
  if (big) card("Больше всего места", big.mount, `свободно ${fmtGB(big.free_gb)}`);
  const w = $("#wzHwWarn"); w.innerHTML = "";
  if (hw.capability && hw.capability.level !== "ok") w.append(h("div", { class: "note " + (hw.capability.level === "no" ? "err" : "warn") }, hw.capability.reason));
  for (const x of hw.warnings || []) w.append(h("div", { class: "note warn" }, x));
  if (hw.flavor_mismatch) w.append(h("div", { class: "note warn" }, "Установленный движок рассчитан на другую видеокарту. ", h("button", { class: "btn small primary", onclick: reinstallEngine }, "Переустановить движок под эту видеокарту")));
}
function renderWzDisks(disks) {
  const box = $("#wzDisks"); box.innerHTML = "";
  const cur = $("#wzModelsDir").value;
  for (const d of disks || []) {
    const used = d.total_gb ? 100 * (1 - d.free_gb / d.total_gb) : 0;
    const on = cur && cur.toLowerCase().startsWith(d.mount.toLowerCase()) && (d.mount.length > 1 || true);
    box.append(h("button", { class: "disk" + (on ? " on" : ""), onclick: () => {
      const sep = d.mount.includes("\\") || /^[A-Z]:/i.test(d.mount) ? "\\" : "/";
      $("#wzModelsDir").value = d.mount.replace(/[\\/]+$/, "") + sep + "GenStudio_Models";
      renderWzDisks(disks); updateWzFree();
    } }, h("div", { class: "dn" }, d.mount + (d.label ? ` (${d.label})` : "")), h("div", { class: "meter" }, h("div", { style: `width:${used}%` })),
      h("div", { class: "df" }, `свободно ${fmtGB(d.free_gb)} из ${fmtGB(d.total_gb)}` + (d.kind === "removable" ? " · съёмный" : ""))));
  }
  updateWzFree();
}
function renderWzExisting(list) {
  const box = $("#wzExisting"); box.innerHTML = "";
  for (const l of list || []) {
    box.append(h("div", { class: "note ok" }, `Найдена папка моделей GenStudio: ${l.path}` + (l.files ? ` (файлов: ${l.files})` : "") + ". ",
      h("button", { class: "btn small primary", onclick: () => adoptFolder(l.path) }, "Использовать её")));
  }
}
async function adoptFolder(p) {
  const r = await api("/api/setup/adopt", { path: p });
  $("#wzModelsDir").value = r.models_dir;
  const i = $("#wzAdoptInfo"); i.textContent = `Папка подключена: найдено файлов моделей — ${r.files}.` + (r.had_library ? " Список моделей взят из папки." : "");
  setVisible(i, true);
  await WZ.reloadCatalog();
  for (const m of WZ.catalog.models) if (m.installed_variant) WZ.sel[m.id] = { variant: m.installed_variant, on: false, extras: [] };
  renderWzDisks(WZ.info.hardware.disks);
}
$("#wzAdopt").onclick = async () => { const p = await pickFolder("", "Папка GenStudio_Models"); if (p) adoptFolder(p); };
$("#wzPickModels").onclick = async () => { const p = await pickFolder($("#wzModelsDir").value, "Папка моделей"); if (p) { $("#wzModelsDir").value = p; renderWzDisks(WZ.info.hardware.disks); } };
$("#wzPickOut").onclick = async () => { const p = await pickFolder($("#wzOutDir").value, "Папка для результатов"); if (p) $("#wzOutDir").value = p; };
$("#wzModelsDir").addEventListener("change", () => renderWzDisks(WZ.info.hardware.disks));
const updateWzFree = debounce(async () => {
  const p = $("#wzModelsDir").value; if (!p) return;
  try { const r = await api("/api/fs/free?path=" + encodeURIComponent(p), undefined, { quiet: true }); WZ.free = r.free_gb; $("#wzModelsFree").textContent = r.free_gb !== null ? `Свободно на этом диске: ${fmtGB(r.free_gb)}` : ""; updateWzTotal(); } catch (e) { /* */ }
}, 200);
function wzSelectedFiles() {
  const files = new Map();
  for (const m of WZ.catalog.models) {
    const s = WZ.sel[m.id]; if (!s || !s.on) continue;
    const v = variantOf(m, s.variant);
    if (!v) continue;
    for (const f of v.files) if (!f.installed) files.set(f.id, f.size_gb);
    const exSel = s.extras || (m.extras || []).filter((e) => e.default_selected && !e.installed).map((e) => e.id);
    for (const ex of m.extras || []) if (exSel.includes(ex.id)) for (const f of ex.files) if (!f.installed) files.set(f.id, f.size_gb);
  }
  return files;
}
function updateWzTotal() {
  const box = $("#wzTotal");
  if (WZ.step !== 3) { box.textContent = ""; return; }
  const files = wzSelectedFiles();
  const tot = Array.from(files.values()).reduce((a, b) => a + b, 0);
  const n = WZ.catalog.models.filter((m) => WZ.sel[m.id] && WZ.sel[m.id].on).length;
  const free = WZ.free;
  box.innerHTML = "";
  box.append(`Выбрано моделей: ${n} · к скачиванию ${fmtGB(tot)}`);
  if (free !== undefined && free !== null) {
    box.append(` · свободно ${fmtGB(free)}`);
    if (tot > free) box.append(h("div", { class: "note err" }, "Не хватает места на выбранном диске — выберите другой диск или меньше моделей."));
    else if (tot > free * 0.9) box.append(h("div", { class: "note warn" }, "Место почти закончится."));
  }
  $("#wzNext").disabled = !!(free !== undefined && free !== null && tot > free);
}
function wzGo(step) {
  WZ.step = step;
  $$(".wz-page").forEach((p) => p.classList.toggle("on", +p.dataset.page === step));
  $$("#wzSteps li").forEach((li) => { li.classList.toggle("on", +li.dataset.step === step); li.classList.toggle("done", +li.dataset.step < step); });
  setVisible($("#wzBack"), step > 0);
  setVisible($("#wzSkip"), step === 2 || step === 3);
  $("#wzSkip").textContent = step === 3 ? "Ничего не скачивать" : "Пропустить";
  $("#wzNext").textContent = step === 3 ? "Скачать и начать" : "Далее";
  $("#wzNext").disabled = false;
  if (step === 3) updateWzFree();
  updateWzTotal();
  $(".wizard").scrollTop = 0;
}
$("#wzBack").onclick = () => wzGo(Math.max(0, WZ.step - 1));
$("#wzSkip").onclick = () => (WZ.step === 3 ? finishWizard(true) : wzGo(WZ.step + 1));
$("#wzNext").onclick = async () => {
  if (WZ.step === 1) {
    const md = WZ.modelsDir(); if (!md) { toast("Выберите папку моделей", "err"); return; }
    await api("/api/settings", { models_dir: md, output_dir: $("#wzOutDir").value.trim() });
    await reloadSettings();
    const rs = await api("/api/models/rescan", {});
    showFoundModels(rs);
    await WZ.reloadCatalog();
  }
  if (WZ.step === 2) await WZ.reloadCatalog();
  if (WZ.step < 3) return wzGo(WZ.step + 1);
  finishWizard(false);
};
async function finishWizard(none) {
  const downloads = [];
  if (!none) for (const m of WZ.catalog.models) {
    const s = WZ.sel[m.id]; if (!s || !s.on) continue;
    const exSel = s.extras || (m.extras || []).filter((e) => e.default_selected && !e.installed).map((e) => e.id);
    downloads.push({ model_id: m.id, variant_id: s.variant, extras: exSel });
  }
  const r = await api("/api/setup/finish", { models_dir: WZ.modelsDir(), output_dir: $("#wzOutDir").value.trim(), downloads });
  WZ.active = false;
  setVisible($("#wizard"), false);
  if (location.hash === "#setup") history.replaceState(null, "", "#create");
  await reloadSettings();
  if (r.added && r.added.length) toast("Модели скачиваются в фоне. Уже готовые можно использовать сразу, остальные появятся в списке сами.", "ok");
  switchTab("create");
}

// ====================== закрытие окна во время генерации ======================
GS.onCloseBlocked = async () => {
  const ok = await confirmDlg("Идёт генерация. Закрыть GenStudio и прервать её?", "Закрыть", true);
  if (ok && window.pywebview && window.pywebview.api.force_close) window.pywebview.api.force_close();
};

// ====================== старт ======================
async function boot() {
  let b;
  for (let i = 0; i < 40; i++) {
    try { b = await api("/api/boot", undefined, { quiet: true }); break; } catch (e) { await new Promise((r) => setTimeout(r, 500)); }
  }
  if (!b) { document.body.innerHTML = '<div class="empty"><h3>Не удалось связаться с приложением</h3></div>'; return; }
  S.boot = b; S.hw = b.hardware; S.settings = b.config;
  let saved = b.ui && Object.keys(b.ui).length ? b.ui : null;
  if (!saved) { try { saved = JSON.parse(localStorage.getItem("gs_ui") || "null"); } catch (e) { /* */ } }
  if (saved) F = { ...F, ...saved, files: saved.files || {}, filesMeta: saved.filesMeta || {}, loras: saved.loras || [] };
  onLive(b.state);
  startEvents();
  $$(".import-box").forEach((el) => makeImportBox(el));
  await loadLoras();
  await loadInstalled();
  writeForm();
  loadHistory();
  const tab = (location.hash || "#create").slice(1);
  if (b.setup_needed || tab === "setup") { switchTab("create"); openWizard(); }
  else switchTab(["create", "scene", "models", "settings"].includes(tab) ? tab : "create");
}
boot();


// ------------------------------------------------------------------ перевод промпта в обе стороны прямо в поле
// «На английский» — когда текст в основном русский, «На русский» — когда английский, при смеси — обе кнопки.
// Сервер помнит сегменты: при переводе обратно неизменённые предложения/теги возвращаются ДОСЛОВНО
// (английский не портится от «туда-обратно»), переводятся только изменённые и новые; удалённые исчезают.
const CYR_RE = /[А-Яа-яЁёІіЇїЄєҚқҒғҮүҰұӨөҺһӘә]/;
const TR = { busy: false, st: new Map() };
// те же «неприкасаемые» куски, что на сервере (prompt_tr.PROTECT) — для определения языка
const TR_PROTECT = /«[^»]*»|"[^"\n]*"|<[^<>\n]{1,200}>|\([^()\n]{1,120}:\s*-?\d+(?:\.\d+)?\)|@[\w.\-]+|\b[A-Za-z0-9]+(?:_[A-Za-z0-9()]+)+\b|\b\d+(?:girl|boy|other)s?\b|\bf\/\d+(?:\.\d+)?\b|\b\d+(?:[.,]\d+)?\s?(?:mm|cm|km|m|K|k|fps|px|MP|%|ms|s|sec|x)\b|\bISO\s?\d+\b|\b\d{3,4}p\b/g;
function trDetect(text) {
  let t = text || "";
  const s = t.trim();
  if (s.startsWith("{") || s.startsWith("[")) {
    try { const vals = []; const walk = (x) => { if (typeof x === "string") vals.push(x); else if (x && typeof x === "object") Object.values(x).forEach(walk); }; walk(JSON.parse(s)); t = vals.join(" "); } catch (e) { /* не JSON */ }
  }
  t = t.replace(TR_PROTECT, " ");
  const c = (t.match(/[А-Яа-яЁёІіЇїЄєҚқҒғҮүҰұӨөҺһӘә]/g) || []).length, l = (t.match(/[A-Za-z]/g) || []).length;
  if (c + l === 0) return "none";
  if (c >= 0.75 * (c + l)) return "ru";
  if (l >= 0.75 * (c + l)) return "en";
  return "mixed";
}
function setFieldText(el, text) {
  el.focus();
  el.select();
  // execCommand сохраняет историю, поэтому Ctrl+Z тоже возвращает прежний текст
  let done = false;
  try { done = document.execCommand("insertText", false, text); } catch (e) { done = false; }
  if (!done || el.value !== text) el.value = text;
  el.dispatchEvent(new Event("input", { bubbles: true }));
}
function trSt(el) { if (!TR.st.has(el)) TR.st.set(el, { mem: null, undo: null }); return TR.st.get(el); }
const TR_LABEL = { "ru-en": "На английский", "en-ru": "На русский" };
// ui: {btn, alt?, undo, status?, onDone?} — кнопки уже в разметке; подписи и видимость ставит trRefresh
function trRefresh(el, ui) {
  const lang = trDetect(el.value), st = trSt(el);
  const main = lang === "en" ? "en-ru" : "ru-en";
  ui.btn.dataset.dir = main; ui.btn.textContent = TR_LABEL[main];
  ui.btn.title = main === "ru-en" ? "Перевести на английский прямо в поле (Ctrl+Shift+E)" : "Перевести на русский, чтобы прочитать или поправить; потом «На английский» вернёт неизменённое дословно";
  ui.btn.disabled = TR.busy || lang === "none" || undefined;
  if (ui.alt) { ui.alt.dataset.dir = "en-ru"; ui.alt.textContent = TR_LABEL["en-ru"]; setVisible(ui.alt, lang === "mixed"); ui.alt.disabled = TR.busy || undefined; }
  const showUndo = !!(st.undo && el.value === st.undo.ours);
  if (ui.undo) { setVisible(ui.undo, showUndo); if (showUndo) { ui.undo.textContent = st.undo.back; ui.undo.title = "Вернуть текст до перевода"; } }
}
async function trRun(el, direction, ui) {
  if (TR.busy) return;
  const text = el.value;
  const lang = trDetect(text);
  if (lang === "none") { toast("В поле нечего переводить"); return; }
  if ((direction === "ru-en" && !CYR_RE.test(text)) || (direction === "en-ru" && lang === "ru")) { toast(direction === "ru-en" ? "В поле нет русского текста — переводить нечего" : "Текст уже по-русски"); return; }
  const st = trSt(el);
  const pairs = st.mem && st.mem.direction !== direction ? st.mem.pairs : undefined;
  TR.busy = true;
  const btn = ui.btn.dataset.dir === direction || !ui.alt ? ui.btn : ui.alt;
  const label = btn.textContent; btn.textContent = "Перевожу…"; btn.disabled = true;
  const stEl = ui.status;
  const poll = stEl ? setInterval(async () => {
    try {
      const s = await api("/api/translate/status", undefined, { quiet: true });
      if (s.status === "downloading" || s.status === "loading") { stEl.textContent = s.message; setVisible(stEl, true); }
    } catch (e) { /* */ }
  }, 700) : null;
  try {
    const r = await api("/api/translate", { text, direction, pairs });
    st.mem = { direction, pairs: r.pairs };
    if (r.changed) {
      st.undo = { text, ours: r.text, back: direction === "en-ru" ? "Вернуть английский" : "Вернуть русский" };
      setFieldText(el, r.text);
    }
    if (ui.onDone) ui.onDone(r);
  } catch (e) { /* toast уже показан */ }
  finally {
    if (poll) clearInterval(poll);
    if (stEl) setVisible(stEl, false);
    btn.textContent = label; TR.busy = false;
    trRefresh(el, ui); updateLangHint();
  }
}
function trUndo(el, ui) {
  const st = trSt(el); if (!st.undo) return;
  setFieldText(el, st.undo.text);
  st.undo = null; st.mem = null;
  trRefresh(el, ui); updateLangHint();
}
function trBind(el, ui) {
  ui.btn.onclick = () => trRun(el, ui.btn.dataset.dir || "ru-en", ui);
  if (ui.alt) ui.alt.onclick = () => trRun(el, "en-ru", ui);
  if (ui.undo) ui.undo.onclick = () => trUndo(el, ui);
  el.addEventListener("input", () => trRefresh(el, ui));
  el._trUi = ui;
  trRefresh(el, ui);
  return ui;
}
const TR_UI = {
  prompt: trBind($("#prompt"), { btn: $("#trPrompt"), alt: $("#trPromptAlt"), undo: $("#undoPrompt"), status: $("#trStatus") }),
  negative: trBind($("#negative"), { btn: $("#trNegative"), alt: $("#trNegativeAlt"), undo: $("#undoNegative"), status: $("#trStatus") }),
};
function translateField(id) { return trRun($("#" + id), "ru-en", TR_UI[id]); }
function updateLangHint() {
  updateNsfwHint();
  const hint = $("#langHint");
  if (!hint) return;
  const m = typeof curModel === "function" ? curModel() : null;
  const need = m && m.prompt_lang && m.prompt_lang !== "multi";
  const cyr = CYR_RE.test($("#prompt").value) || CYR_RE.test($("#negative").value);
  if (need && cyr) {
    hint.innerHTML = "";
    hint.append(document.createTextNode(m.prompt_lang_note || "Эта модель плохо понимает русский — переведите промпт."));
    const b = document.createElement("button");
    b.type = "button"; b.className = "btn small"; b.textContent = "Перевести всё";
    b.onclick = async () => {
      if (CYR_RE.test($("#prompt").value)) await translateField("prompt");
      if (CYR_RE.test($("#negative").value)) await translateField("negative");
    };
    hint.append(b);
    setVisible(hint, true);
  } else setVisible(hint, false);
}
for (const id of ["prompt", "negative"]) $("#" + id).addEventListener("input", updateLangHint);
$("#modelSelect").addEventListener("change", updateLangHint);
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.code === "KeyE")) {
    const a = document.activeElement;
    const el = a && a._trUi ? a : $("#prompt");
    e.preventDefault();
    trRun(el, el._trUi.btn.dataset.dir || "ru-en", el._trUi);
  }
});
setTimeout(updateLangHint, 500);


// ------------------------------------------------------------------ найденные в папке моделей файлы
function showFoundModels(rs) {
  const found = (rs && rs.found) || [];
  const n = (rs && rs.installed_count) || 0;
  if (!found.length && !n) {
    toast("В выбранной папке готовых файлов моделей не найдено — их можно скачать на шаге «Модели» или подключить на шаге «Импорт».");
    return;
  }
  const moved = found.filter((f) => f.action === "moved");
  const rows = found.map((f) => h("div", { class: "list-row" },
    h("div", { class: "p" }, f.file, h("div", { class: "muted small" },
      f.action === "moved" ? `перенесён в подпапку ${f.dir}` : f.action === "duplicate" ? `уже есть в ${f.dir} — копия в корне оставлена` : `ошибка: ${f.error || ""}`)),
    h("div", { class: "muted small" }, fmtGB(f.size_gb))));
  const body = h("div", {},
    h("p", {}, `Найдено файлов моделей: ${n}.` + (moved.length ? ` ${moved.length} из них лежали не в своих подпапках — я разложил их по подпапкам этой же папки (без копирования, мгновенно).` : "")),
    rows.length ? h("div", { class: "list" }, rows) : null,
    h("p", { class: "muted small" }, "На шаге «Модели» они будут отмечены как установленные — скачивать их заново не нужно."));
  modal("Модели найдены", body, [{ text: "Понятно", value: true, cls: "primary" }]);
}

$("#btnRescan").onclick = async () => {
  const b = $("#btnRescan"); b.disabled = true; const t = b.textContent; b.textContent = "Ищу…";
  try { const rs = await api("/api/models/rescan", {}); showFoundModels(rs); if (typeof refreshCatalog === "function") refreshCatalog(); if (typeof loadInstalled === "function") loadInstalled(); }
  catch (e) { /* */ } finally { b.disabled = false; b.textContent = t; }
};
$("#btnImportOther").onclick = () => {
  const hd = $("#importHeader"); if (hd) hd.scrollIntoView({ behavior: "smooth", block: "start" });
  const box = document.querySelector('.import-box[data-import="models"]');
  const add = box && box.querySelector("button"); if (add) setTimeout(() => add.click(), 400);
};


// ------------------------------------------------------------------ докачивающиеся модели на вкладке «Создать»
let pendingBusy = false, pendingLast = 0;
async function refreshPending(force) {
  const now = Date.now();
  if (pendingBusy || (!force && now - pendingLast < 1500)) return;
  pendingBusy = true; pendingLast = now;
  let p;
  try { p = await api("/api/models/pending", undefined, { quiet: true }); } catch (e) { pendingBusy = false; return; }
  pendingBusy = false;
  S.pending = p.models || [];
  // неактивные пункты в выпадающем списке
  const sel = $("#modelSelect");
  sel.querySelectorAll("option[data-pending]").forEach((o) => o.remove());
  const stName = { downloading: "скачивается", queued: "в очереди", paused: "пауза", error: "ошибка загрузки" };
  for (const m of S.pending) {
    const o = h("option", { value: "__pending__" + m.id, disabled: true, dataset: { pending: "1" } },
      `⏳ ${m.name} — ${stName[m.status] || m.status} ${m.pct}%`);
    sel.append(o);
  }
  // полоска прогресса
  const strip = $("#dlStrip");
  strip.innerHTML = "";
  if (!S.pending.length) { setVisible(strip, false); return; }
  const head = h("div", { class: "dl-head" },
    h("b", {}, S.installed && S.installed.length ? "Докачиваются модели — можно работать с уже готовыми" : "Модели скачиваются — форма откроется сама, как только первая будет готова"),
    h("span", { class: "muted small" }, (p.speed ? `${(p.speed / 1048576).toFixed(1)} МБ/с` : "") + (p.eta ? ` · осталось ${fmtDur(p.eta)}` : "")));
  strip.append(head);
  for (const m of S.pending) {
    strip.append(h("div", { class: "dl-row" },
      h("div", { class: "t" }, h("span", {}, m.name), h("span", { class: "muted" }, `${stName[m.status] || m.status} · ${m.pct}% · ${fmtGB(m.done / 1e9)} из ${fmtGB(m.total / 1e9)}`)),
      h("div", { class: "bar" }, h("i", { style: `width:${m.pct}%` }))));
  }
  strip.append(h("div", {}, h("button", { class: "btn small", onclick: () => switchTab("models") }, "Подробнее о загрузках")));
  setVisible(strip, true);
}


// ====================== поиск LoRA на Civitai ======================
var CV = { pending: new Map(), cursor: null, model: null, busy: false, items: [] };
const CV_STATUS = { queued: "в очереди", downloading: "скачивается", paused: "пауза", error: "ошибка", done: "готово" };
function addTriggerWords(words) {
  if (!words || !words.length) return;
  const el = $("#prompt");
  const cur = el.value;
  const low = cur.toLowerCase();
  const add = words.filter((w) => !low.includes(w.toLowerCase()));
  if (!add.length) return;
  const text = cur.trim() ? cur.replace(/\s*$/, "") + ", " + add.join(", ") : add.join(", ");
  setFieldText(el, text);
}
function attachLora(fileName, words, title) {
  const l = (S.loras || []).find((x) => x.path && (x.path.replace(/\\/g, "/").toLowerCase().endsWith("/" + fileName.toLowerCase())));
  if (!l) return false;
  if (!F.loras.find((x) => x.file === l.file)) F.loras.push({ file: l.file, strength: 1.0 });
  renderLoras(); saveUi();
  const wrap = $("#loraWrap"); if (wrap) wrap.open = true;
  if (CV.addWords !== false) addTriggerWords(words);
  toast(`LoRA «${title || l.title || l.name}» подключена` + (words && words.length && CV.addWords !== false ? ", слова-триггеры добавлены в промпт" : ""), "ok");
  return true;
}
async function cvWatch(items) {
  for (const [fid, p] of CV.pending) {
    const it = items.find((i) => i.file_id === fid);
    if (!it) continue;
    p.status = it.status; p.percent = it.percent; p.error = it.error;
    if (it.status === "done") {
      CV.pending.delete(fid);
      await loadLoras();
      if (p.attach === false) toast(`LoRA «${p.title}» скачана (для модели «${p.model_name}»)`, "ok");
      else attachLora(p.file, p.words, p.title);
    } else if (it.status === "error") {
      CV.pending.delete(fid);
      toast(`LoRA «${p.title}»: ${it.error}`, "err");
    }
    cvUpdateCard(fid, p);
  }
}
function cvUpdateCard(fid, p) {
  const st = document.querySelector(`[data-lbfid="${fid}"]`);
  if (!st) return;
  if (p.status === "error") { st.className = "lb-status err"; st.textContent = p.error || "ошибка"; return; }
  st.className = "lb-status muted";
  st.textContent = p.status === "done" ? (p.attach === false ? "Скачана ✓" : "Скачана и подключена ✓") : `${CV_STATUS[p.status] || p.status}${p.percent != null ? " · " + Math.round(p.percent) + "%" : ""}`;
}
function cvPreview(v, blurOn) {
  const img = (v.images || [])[0];
  const box = h("div", { class: "lb-prev" + (img && img.nsfw && blurOn ? " blur" : "") });
  if (!img) { box.append(h("div", { class: "muted small", style: "padding:12px" }, "без превью")); return box; }
  const isVid = img.type === "video" || /\.(mp4|webm)(\?|$)/i.test(img.url);
  box.append(isVid ? h("video", { src: img.url, muted: true, loop: true, autoplay: true, playsinline: true, preload: "metadata" })
                   : h("img", { src: img.url, loading: "lazy", alt: "" }));
  if (img.nsfw) box.append(h("span", { class: "tag18" }, "18+"));
  box.onclick = () => box.classList.toggle("blur");
  return box;
}
function cvCard(it, blurOn) {
  let v = it.versions[0];
  const card = h("div", { class: "lb-card" });
  const render = () => {
    card.innerHTML = "";
    const fid = "civitai:" + v.version_id;
    const pend = CV.pending.get(fid);
    card.append(cvPreview(v, blurOn));
    const body = h("div", { class: "lb-body" },
      h("div", { class: "nm" }, it.name),
      h("div", { class: "muted small" }, [it.creator ? "автор " + it.creator : "", v.base, v.size_mb ? v.size_mb + " МБ" : "", "↓ " + (it.downloads || 0).toLocaleString("ru-RU")].filter(Boolean).join(" · ")));
    if (it.versions.length > 1) {
      const sel = h("select", { onchange: (e) => { v = it.versions.find((x) => String(x.version_id) === e.target.value) || v; render(); } },
        it.versions.map((x) => h("option", { value: x.version_id, selected: x === v }, (x.name || ("версия " + x.version_id)) + (x.early_access ? " — ранний доступ (Buzz)" : ""))));
      body.append(sel);
    }
    if (v.early_access) body.append(h("div", { class: "lb-status err", style: "padding:0" },
      "Ранний доступ: сейчас только за Buzz" + (v.early_access_ends ? `, бесплатно с ${new Date(v.early_access_ends).toLocaleDateString("ru-RU")}` : "") + (it.versions.some((x) => !x.early_access) ? ". Выберите другую версию." : ".")));
    if (v.trained_words.length) body.append(h("div", { class: "lb-words", title: "Слова-триггеры — добавятся в промпт" }, v.trained_words.slice(0, 8).map((w) => h("span", {}, w))));
    card.append(body);
    const acts = h("div", { class: "lb-actions" });
    if (v.installed) {
      acts.append(h("button", { class: "btn small primary", onclick: async () => { await loadLoras(); if (!attachLora(v.file, v.trained_words, it.name)) toast("Файл не найден в папке loras — нажмите «Обновить список»", "err"); } }, "Подключить (уже скачана)"));
    } else {
      acts.append(h("button", { class: "btn small primary", disabled: !!pend, onclick: async (e) => {
        e.target.disabled = true;
        try {
          const r = await api("/api/civitai/download", { model_id: CV.model.id, model: { name: it.name, page: it.page, creator: it.creator }, version: v });
          if (r.exists) { await loadLoras(); if (CV.model.id === F.model) attachLora(v.file, v.trained_words, it.name); v.installed = true; render(); return; }
          CV.pending.set(fid, { file: v.file, words: v.trained_words, title: it.name, status: "queued", attach: CV.model.id === F.model, model_name: CV.model.name });
          cvUpdateCard(fid, CV.pending.get(fid));
        } catch (err) { e.target.disabled = false; }
      } }, CV.model.id === F.model ? "Скачать и подключить" : "Скачать"));
    }
    acts.append(h("button", { class: "btn small", onclick: () => api("/api/open_url", { url: it.page }) }, "Страница"));
    card.append(acts);
    const st = h("div", { class: "lb-status muted", dataset: { lbfid: fid } }, "");
    card.append(st);
    if (pend) cvUpdateCard(fid, pend);
  };
  render();
  return card;
}
async function cvSearch(reset) {
  if (CV.busy) return;
  CV.busy = true;
  const grid = $("#lbGrid"), more = $("#lbMore"), note = $("#lbNote");
  if (reset) { grid.innerHTML = ""; CV.cursor = null; }
  note.textContent = "Ищу на Civitai…";
  const q = new URLSearchParams({ model_id: CV.model.id, query: $("#lbQuery").value.trim(), sort: $("#lbSort").value, period: $("#lbPeriod").value });
  if (CV.cursor) q.set("cursor", CV.cursor);
  try {
    const r = await api("/api/civitai/search?" + q.toString());
    CV.cursor = r.next;
    let hidden = 0;
    for (const it of r.items) {
      if (CV.hideEarly !== false && it.versions.every((x) => x.early_access)) { hidden++; continue; }
      grid.append(cvCard(it, r.blur));
    }
    CV.hiddenTotal = (reset ? 0 : (CV.hiddenTotal || 0)) + hidden;
    note.textContent = r.note || ((grid.children.length ? `Для: ${r.bases.join(", ")}` : "Ничего не найдено — попробуйте другой запрос или период «За всё время».")
      + (CV.hiddenTotal ? ` · скрыто LoRA только с ранним доступом (за Buzz): ${CV.hiddenTotal}` : ""));
    setVisible(more, !!r.next && r.items.length > 0);
  } catch (e) { note.textContent = "Civitai недоступен. Проверьте интернет и попробуйте ещё раз."; }
  finally { CV.busy = false; }
}
async function cvModelBanner() {
  const box = $("#lbModelNote"); if (!box) return;
  box.innerHTML = "";
  if (CV.model.installed) return;
  try {
    const info = await api("/api/models/base_info?model_id=" + encodeURIComponent(CV.model.id), undefined, { quiet: true });
    if (info.installed) return;
    box.append(h("div", { class: "note warn" }, `LoRA ищутся для модели «${CV.model.name}» — она не установлена. Скачанные LoRA не подключаются к текущей модели.`,
      baseDownloadRow(info, CV.model.name)));
  } catch (e) { /* */ }
}
async function openLoraBrowser() {
  const m = curModel();
  if (!m) { toast("Сначала выберите модель", "err"); return; }
  CV.model = { id: m.id, name: m.name, installed: true };
  if (!S.catalog) { try { S.catalog = await api("/api/catalog"); } catch (e) { /* */ } }
  const instIds = new Set((S.installed || []).map((x) => x.id));
  const cms = ((S.catalog && S.catalog.models) || []).filter((x) => x.supported !== false);
  const mSel = h("select", { id: "lbModel", onchange: () => {
    const x = cms.find((c) => c.id === mSel.value) || m;
    CV.model = { id: x.id, name: x.name, installed: instIds.has(x.id) };
    cvModelBanner(); cvSearch(true);
  } },
    h("optgroup", { label: "Установленные" }, cms.filter((x) => instIds.has(x.id)).map((x) => h("option", { value: x.id }, x.name))),
    h("optgroup", { label: "Не установлены" }, cms.filter((x) => !instIds.has(x.id)).map((x) => h("option", { value: x.id }, x.name + " (не установлена)"))));
  mSel.value = m.id;
  const addWords = h("input", { type: "checkbox", checked: CV.addWords !== false, onchange: (e) => { CV.addWords = e.target.checked; } });
  const body = h("div", {},
    h("div", { class: "lb-controls" }, h("label", { class: "inline" }, "Модель", mSel)),
    h("div", { id: "lbModelNote" }),
    h("div", { class: "lb-controls" },
      h("input", { type: "search", id: "lbQuery", placeholder: "Поиск: стиль, персонаж, движение камеры…", onkeydown: (e) => { if (e.key === "Enter") cvSearch(true); } }),
      h("select", { id: "lbSort" }, h("option", { value: "popular" }, "Популярные"), h("option", { value: "rated" }, "Лучший рейтинг"), h("option", { value: "liked" }, "Больше лайков"), h("option", { value: "new" }, "Новые")),
      h("select", { id: "lbPeriod" }, h("option", { value: "AllTime" }, "За всё время"), h("option", { value: "Year" }, "За год"), h("option", { value: "Month" }, "За месяц"), h("option", { value: "Week" }, "За неделю")),
      h("button", { class: "btn primary", onclick: () => cvSearch(true) }, "Искать")),
    h("label", { class: "check" }, addWords, " Добавлять слова-триггеры в промпт при подключении"),
    h("label", { class: "check" }, h("input", { type: "checkbox", checked: CV.hideEarly !== false, onchange: (e) => { CV.hideEarly = e.target.checked; cvSearch(true); } }),
      " Скрывать LoRA только с ранним доступом (их сейчас можно скачать лишь за Buzz)"),
    h("div", { class: "muted small", id: "lbNote", style: "margin:6px 0 10px" }, ""),
    h("div", { class: "lb-grid", id: "lbGrid" }),
    h("div", { style: "text-align:center;margin-top:12px" }, h("button", { class: "btn hidden", id: "lbMore", onclick: () => cvSearch(false) }, "Показать ещё")));
  $("#modal").classList.add("wide");
  const p = modal("LoRA с Civitai", body, [{ text: "Готово", value: true, cls: "primary" }]);
  $("#lbSort").onchange = () => cvSearch(true);
  $("#lbPeriod").onchange = () => cvSearch(true);
  cvSearch(true);
  await p;
  $("#modal").classList.remove("wide");
}
$("#loraFind").onclick = openLoraBrowser;
async function checkCivitaiKey() {
  const info = $("#civitaiInfo"); info.textContent = "Проверяю ключ на Civitai…";
  try { const r = await api("/api/civitai/check"); info.textContent = r.message; toast(r.message, r.ok ? "ok" : "err"); return r.ok; }
  catch (e) { info.textContent = "Не удалось проверить ключ"; return false; }
}
$("#setCivitaiSave").onclick = async () => {
  const v = $("#setCivitai").value.trim();
  if (!v) { toast("Вставьте ключ в поле", "err"); return; }
  await api("/api/settings", { civitai_token: v }); $("#setCivitai").value = "";
  await renderSettings();
  if (await checkCivitaiKey()) {
    // повторить LoRA, которые упали из-за ключа
    const st = await api("/api/downloads", undefined, { quiet: true }).catch(() => null);
    const items = (st && st.items) || [];
    let n = 0;
    for (const it of items) if (it.status === "error" && String(it.file_id).startsWith("civitai:")) { await api("/api/downloads/resume", { file_id: it.file_id }).catch(() => null); n++; }
    if (n) toast(`Перезапущено загрузок LoRA: ${n}`, "ok");
  }
};
$("#setCivitaiCheck").onclick = checkCivitaiKey;
$("#setCivitaiGet").onclick = () => api("/api/open_url", { url: "https://civitai.com/user/account" });
$("#setCivitaiNsfw").onchange = (e) => api("/api/settings", { civitai_nsfw: e.target.checked });
$("#setCivitaiBlur").onchange = (e) => api("/api/settings", { civitai_blur: e.target.checked });


// ------------------------------------------------------------------ «Вернуть рекомендуемые» и энкодер на CPU
function recommendedFor(mode) {
  const d = (mode && mode.defaults) || {}, rec = (mode && mode.recommended) || {};
  return { steps: rec.steps || d.steps || 20, cfg: d.cfg ?? 5, fps: mode.fps || d.fps || 16 };
}
function updateAdvResetInfo() {
  const mode = typeof curMode === "function" ? curMode() : null;
  const info = $("#advResetInfo"); if (!info || !mode) return;
  const r = recommendedFor(mode);
  const changed = F.steps !== r.steps || +F.cfg !== +r.cfg || (mode.is_video && +F.fps !== +r.fps) || !F.seedRandom;
  info.textContent = changed ? `Рекомендуемые: шаги ${r.steps}, CFG ${r.cfg}${mode.is_video ? ", " + r.fps + " кадров/с" : ""}` : "Сейчас стоят рекомендуемые значения";
}
$("#advReset").onclick = () => {
  const mode = curMode(); if (!mode) return;
  const r = recommendedFor(mode);
  F.steps = r.steps; F.cfg = r.cfg; F.fps = r.fps; F.seedRandom = true;
  $("#steps").value = F.steps; $("#cfg").value = F.cfg; $("#fps").value = F.fps;
  $("#seedRandom").checked = true; $("#seedRandom").dispatchEvent(new Event("change"));
  saveUi(); estimate(); updateAdvResetInfo();
  toast("Вернул рекомендуемые настройки для этой модели", "ok");
};
for (const id of ["steps", "cfg", "fps", "seedRandom"]) $("#" + id).addEventListener("input", updateAdvResetInfo);
$("#seedRandom").addEventListener("change", updateAdvResetInfo);
$("#modeTabs").addEventListener("click", () => setTimeout(updateAdvResetInfo, 50));
$("#modelSelect").addEventListener("change", () => setTimeout(updateAdvResetInfo, 50));
setTimeout(updateAdvResetInfo, 800);
function teCpuDefault() {
  // по умолчанию — включено на картах до 12 ГБ при 16+ ГБ ОЗУ
  const hw = S.hw || {}; const g = (hw.gpus || [])[0] || hw.gpu || {};
  const vram = g.vram_gb || hw.vram_gb || 0, ram = hw.ram_gb || (hw.memory && hw.memory.total_gb) || 0;
  return vram > 0 && vram <= 12 && ram >= 16;
}
$("#teCpu").addEventListener("change", (e) => { F.teCpu = e.target.checked; saveUi(); });
setTimeout(() => { if (F.teCpu === null || F.teCpu === undefined) F.teCpu = teCpuDefault(); $("#teCpu").checked = !!F.teCpu; }, 900);


// ------------------------------------------------------------------ параметры готового результата
function genInfoRows(it) {
  const p = it.params || {};
  const m = (S.installed || []).find((x) => x.id === it.model_id);
  const mode = m && (m.modes || []).find((x) => x.id === it.mode_id);
  const rows = [
    ["Модель", (it.model_name || it.model_id) + (p.model_file ? " (свои веса)" : "")],
    ["Режим", (mode && mode.title) || it.mode_id || "—"],
    ["Размер", `${p.width}×${p.height}`],
  ];
  if (p.frames > 1) rows.push(["Длительность", (p.fps ? `${(p.frames / p.fps).toFixed(1)} с · ` : "") + `кадров: ${p.frames}` + (p.fps ? ` · ${p.fps} к/с` : "")]);
  rows.push(["Шаги", p.steps ?? "—"], ["CFG", p.cfg ?? "—"], ["Seed", p.seed ?? "—"]);
  for (const k of ["lightx2v", "turbo", "lightning", "quality"]) if (p[k]) rows.push(["Ускорение", k === "quality" ? "качество" : k]);
  if (p.control_preprocess && p.control_preprocess !== "none") rows.push(["Обработка примера", { pose: "поза", depth: "глубина", canny: "контуры" }[p.control_preprocess] || p.control_preprocess]);
  if (p.ref_strength != null) rows.push(["Сила примера", p.ref_strength]);
  if (p.te_device === "cpu") rows.push(["Энкодер", "на процессоре"]);
  if (it.duration) rows.push(["Время", fmtClock ? fmtClock(it.duration) : it.duration + " с"]);
  if (it.ts) rows.push(["Создано", fmtDate(it.ts)]);
  return rows;
}
function genInfoText(it) {
  const p = it.params || {};
  const lines = [`Промпт: ${(p.prompt_user != null ? p.prompt_user : p.prompt) || ""}`];
  if (p.camera_clause) lines.push(`Камера: ${p.camera_clause}`, `Итоговый промпт: ${p.prompt}`);
  if (p.negative) lines.push(`Негатив: ${p.negative}`);
  for (const [k, v] of genInfoRows(it)) lines.push(`${k}: ${v}`);
  for (const l of p.loras || []) lines.push(`LoRA: ${l.file} (${l.strength})`);
  return lines.join("\n");
}
function renderGenInfo(hid) {
  const box = $("#genInfo"); if (!box) return;
  const it = (S.history || []).find((x) => x.id === hid);
  box.innerHTML = "";
  if (!it) { setVisible(box, false); return; }
  const p = it.params || {};
  box.append(h("div", {}, h("b", { class: "muted small" }, "Промпт"), h("div", { class: "gi-prompt" }, (p.prompt_user != null ? p.prompt_user : p.prompt) || "(без промпта)")));
  if (p.camera_clause) {
    box.append(h("div", {}, h("b", { class: "muted small" }, "Камера"), h("div", { class: "gi-prompt" }, p.camera_clause)));
    box.append(h("div", {}, h("b", { class: "muted small" }, "Итоговый промпт (отправлен модели)"), h("div", { class: "gi-prompt muted" }, p.prompt)));
  }
  if (p.negative) box.append(h("div", {}, h("b", { class: "muted small" }, "Негативный промпт"), h("div", { class: "gi-neg" }, p.negative)));
  box.append(h("div", { class: "gi-grid" }, genInfoRows(it).map(([k, v]) => h("div", {}, h("b", {}, k), String(v)))));
  if ((p.loras || []).length) box.append(h("div", {}, h("b", { class: "muted small" }, "LoRA"), h("div", {}, p.loras.map((l) => {
    const meta = (S.loras || []).find((x) => x.file === l.file) || {};
    return `${meta.title || meta.name || l.file} — ${l.strength}`;
  }).join("; "))));
  box.append(h("div", { class: "gi-acts" },
    h("button", { class: "btn small", onclick: () => { copyText(p.prompt || ""); toast("Промпт скопирован", "ok"); } }, "Копировать промпт"),
    h("button", { class: "btn small", onclick: () => { copyText(String(p.seed)); toast("Seed скопирован", "ok"); } }, "Копировать seed"),
    h("button", { class: "btn small", onclick: () => { copyText(genInfoText(it)); toast("Все параметры скопированы", "ok"); } }, "Копировать всё"),
    h("button", { class: "btn small primary", onclick: () => rerun(it), title: "Загрузить промпт и все настройки этой работы в форму (с тем же seed)" }, "Повторить с этими настройками")));
  setVisible(box, true);
}


// ------------------------------------------------------------------ очередь генераций
function renderQueue(q) {
  renderTasks(S.job, q);
  updateGenButton();
}

// ------------------------------------------------------------------ «Задачи»: живые карточки
// Карточка текущей работы (с процентом) и карточки очереди («В ожидании») стоят
// в начале сетки «Задачи», перед готовыми работами.
function taskLiveBox() {
  if (!S.taskBox) S.taskBox = h("div", { class: "task-live", id: "taskLive" });
  return S.taskBox;
}
function taskWhat(m) {
  return [m.model_name, m.mode_title, m.width && m.height ? `${m.width}×${m.height}` : "",
    m.photo ? "фото" : m.seconds ? `${m.seconds} с` : "",
    m.steps ? `шаги ${m.steps}` : "", m.cfg != null && m.cfg !== undefined ? `CFG ${m.cfg}` : "",
    m.seed != null && Number(m.seed) >= 0 ? `seed ${m.seed}` : m.seed != null ? "seed случайный" : ""].filter(Boolean).join(" · ");
}
function renderTasks(job, q) {
  q = q || [];
  const box = taskLiveBox();
  const active = job && !["done", "error", "stopped"].includes(job.status) && job.kind !== "calibrate";
  const showErr = job && job.status === "error" && job.kind !== "calibrate" && S.hiddenErrJob !== job.id;
  const showDesc = job && ["describe", "describe_edit", "describe_gloss", "enhance"].includes(job.kind) && job.status === "done" && S.hiddenDescJob !== job.id;
  const pct = active && job.percent != null ? Math.max(0, Math.min(100, Math.round(job.percent))) : null;
  // структура не изменилась — обновляем только цифры, чтобы кнопки не пересоздавались под курсором
  const sig = (active || showErr || showDesc ? `${job.id}:${job.status}:${pct == null}` : "-") + "|" + q.map((x) => [x.id, x.prompt, x.est_seconds].join("/")).join(",");
  if (sig === S.taskSig && box.isConnected && S.taskRefs && active) {
    const r = S.taskRefs;
    r.pct.textContent = pct == null ? "…" : pct + "%";
    r.ph.textContent = job.phase || "Подготовка";
    r.bar.style.width = (pct || 0) + "%";
    r.time.textContent = `прошло ${fmtClock(job.elapsed)}` + (job.eta != null ? ` · осталось ${fmtDur(job.eta)}` : "");
    return;
  }
  if (sig === S.taskSig && box.isConnected) return;
  S.taskSig = sig; S.taskRefs = null;
  box.innerHTML = "";
  if (showDesc && !active && job.kind === "enhance") {
    const res = (job.extra || {}).result || {};
    const v = (res.versions || [])[res.current] || {};
    const open = () => openEnhance({ jobId: job.id });
    box.append(h("div", { class: "hcard task done-desc" },
      h("div", { class: "hthumb tthumb enh-card", onclick: open }, h("div", { class: "twait" }, "Промпт готов"),
        h("div", { class: "tph enh-snip" }, (v.prompt || "").slice(0, 160)), h("span", { class: "kind" }, "промпт")),
      h("div", { class: "hmeta" }, h("div", { class: "pr", title: res.idea || "" }, "Улучшенный промпт — открыть"),
        h("div", {}, ["Улучшить промпт", (res.style || {}).model_name, v.fixed ? "исправлен при проверке" : ""].filter(Boolean).join(" · "))),
      h("div", { class: "hact" },
        h("button", { class: "btn small primary", onclick: open }, "Открыть"),
        h("button", { class: "btn small", onclick: () => { S.hiddenDescJob = job.id; renderTasks(S.job, S.live && S.live.queue); } }, "Скрыть"))));
  } else if (showDesc && !active) {
    const res = (job.extra || {}).result || {};
    const img = (job.extra || {}).image;
    const th = h("div", { class: "hthumb", onclick: () => openDescribe({ jobId: job.id }) },
      img ? h("img", { src: "/api/input/" + encodeURIComponent(img), alt: "" }) : null,
      h("span", { class: "kind" }, job.kind === "describe_gloss" ? "перевод" : job.kind === "describe_edit" ? "правка" : "описание"));
    box.append(h("div", { class: "hcard task done-desc" }, th,
      h("div", { class: "hmeta" }, h("div", { class: "pr" }, job.kind === "describe_gloss" ? "Пункты по-русски готовы — открыть" : (job.kind === "describe_edit" || (job.extra.edit && job.extra.root !== job.id)) ? ((job.extra.edit || {}).ok ? "Правка применена — открыть" : "Правка не применена — открыть")
        : res.ok ? "Описание готово — открыть" : "Готово, но не в JSON — открыть"),
        h("div", {}, ["Промпт с референса (JSON)", `${(res.sections || []).length} разделов`, res.detail === "brief" ? "кратко" : "подробно"].join(" · "))),
      h("div", { class: "hact" },
        h("button", { class: "btn small primary", onclick: () => openDescribe({ jobId: job.id }) }, "Открыть"),
        h("button", { class: "btn small", onclick: () => { S.hiddenDescJob = job.id; renderTasks(S.job, S.live && S.live.queue); } }, "Скрыть"))));
  }
  if (active || showErr) {
    const m = job.meta || {};
    const th = h("div", { class: "hthumb tthumb" + (showErr ? " err" : "") });
    const refs = {};
    if (active) {
      refs.pct = h("div", { class: "tpct" }, pct == null ? "…" : pct + "%");
      refs.ph = h("div", { class: "tph" }, job.phase || "Подготовка");
      refs.bar = h("div", { class: "bar", style: `width:${pct || 0}%` });
      th.append(refs.pct, refs.ph, h("div", { class: "progress" + (pct == null ? " indet" : "") }, refs.bar));
      th.append(h("span", { class: "kind run" }, job.kind === "bake" ? "вшивание" : job.kind === "describe" ? "описание" : job.kind === "describe_edit" ? "правка" : job.kind === "describe_gloss" ? "перевод" : job.kind === "enhance" ? "промпт" : "идёт"));
    } else {
      th.append(h("div", { class: "tph" }, "Ошибка"), h("span", { class: "kind errk" }, "ошибка"));
    }
    box.append(h("div", { class: "hcard task" + (active ? " running" : " failed") }, th,
      h("div", { class: "hmeta" }, h("div", { class: "pr", title: m.prompt || "" }, m.prompt || "(без промпта)"),
        h("div", {}, taskWhat(m) || ""),
        active ? (refs.time = h("div", { class: "hp" }, `прошло ${fmtClock(job.elapsed)}` + (job.eta != null ? ` · осталось ${fmtDur(job.eta)}` : "")))
          : h("div", { class: "hp terr" }, job.error || "Не удалось")),
      h("div", { class: "hact" }, active
        ? h("button", { class: "btn small", onclick: () => api("/api/stop", {}) }, "Остановить")
        : h("button", { class: "btn small", onclick: () => { S.hiddenErrJob = job.id; renderTasks(S.job, S.live && S.live.queue); } }, "Скрыть"))));
    if (active) S.taskRefs = refs;
  }
  q.forEach((x, i) => {
    box.append(h("div", { class: "hcard task waiting" },
      h("div", { class: "hthumb tthumb" },
        h("div", { class: "twait" }, "В ожидании"),
        h("div", { class: "tph" }, `№${i + 1} в очереди` + (x.est_seconds ? ` · ${fmtDur(x.est_seconds)}` : "")),
        h("span", { class: "kind" }, x.kind === "bake" ? "вшивание" : x.kind === "describe" ? "описание" : x.kind === "describe_edit" ? "правка" : x.kind === "describe_gloss" ? "перевод" : x.kind === "enhance" ? "промпт" : "очередь")),
      h("div", { class: "hmeta" }, h("div", { class: "pr", title: x.prompt || "" }, x.prompt || "(без промпта)"),
        h("div", {}, taskWhat(x))),
      h("div", { class: "hact" },
        i > 0 ? h("button", { class: "btn small", title: "Выше в очереди", onclick: () => api("/api/queue/up", { id: x.id }) }, "↑ Выше") : null,
        i < q.length - 1 ? h("button", { class: "btn small", title: "Ниже в очереди", onclick: () => api("/api/queue/down", { id: x.id }) }, "↓ Ниже") : null,
        h("button", { class: "btn small", title: "Убрать из очереди", onclick: () => api("/api/queue/remove", { id: x.id }) }, "Убрать"))));
  });
  if (q.length > 1) box.append(h("div", { class: "task-qbar" },
    h("span", { class: "muted small" }, `В очереди ${q.length}` + (q.reduce((a, x) => a + (x.est_seconds || 0), 0) ? ` · ${fmtDur(q.reduce((a, x) => a + (x.est_seconds || 0), 0))} на всю очередь` : "")),
    h("button", { class: "btn small", onclick: async () => { if (await confirmDlg("Убрать все работы из очереди? Текущая генерация продолжится.", "Очистить очередь", true)) api("/api/queue/clear", {}); } }, "Очистить очередь")));
  const g = $("#histGrid");
  if (g && box.parentElement !== g) g.prepend(box);
  if (g) { const ph = g.querySelector(":scope > .muted"); if (ph) setVisible(ph, !box.childElementCount); }
}

// ====================== «Вшить LoRA в модель» ======================
const PREC_T = { fp16: "FP16", bf16: "BF16", fp32: "FP32", fp8: "FP8", int8: "INT8", nvfp4: "NVFP4", gguf: "GGUF" };
function renderBakeStatus(job) {
  const box = $("#bakeStatus"); if (!box) return;
  const on = job && job.kind === "bake";
  const active = on && !["done", "error", "stopped"].includes(job.status);
  box.className = "bake-status";
  setVisible(box, !!on && (active || job.status === "error"));
  if (!on) return;
  box.innerHTML = "";
  box.append(h("div", { class: "row between wrap gap" }, h("b", {}, `Вшивание LoRA: ${(job.extra || {}).name || ""}`),
    active ? h("button", { class: "btn small", onclick: () => api("/api/stop", {}) }, "Остановить") : null));
  if (active) {
    const pr = h("div", { class: "progress" + (job.percent == null ? " indet" : "") }, h("div", { class: "bar", style: `width:${job.percent || 0}%` }));
    box.append(pr, h("div", { class: "muted small mt" }, `${job.phase || ""} · прошло ${fmtClock(job.elapsed)}` + (job.eta != null ? ` · осталось ${fmtDur(job.eta)}` : "")));
  } else if (job.status === "error") box.append(h("div", { class: "note err" }, job.error || "Ошибка"));
}

async function openBake(pre = {}) {
  let opts;
  try { [opts] = await Promise.all([api("/api/bake/options"), loadLoras()]); } catch (e) { return; }
  if (!opts.models.length) { toast("Нет установленных моделей — сначала скачайте модель на вкладке «Модели»", "err"); return; }
  if (!(S.loras || []).length) { toast("Нет LoRA — скачайте их с Civitai или добавьте свой файл", "err"); return; }
  const B = { model: null, variant: null, part: null, sel: new Map(), name: "", nameTouched: false, plan: null };
  const first = opts.models.find((m) => m.id === pre.model) || opts.models.find((m) => m.supported) || opts.models[0];
  B.model = first.id;
  B.variant = pre.variant && first.variants.find((v) => v.id === pre.variant) ? pre.variant : (first.installed_variant || (first.variants[0] || {}).id);
  for (const l of pre.loras || []) B.sel.set(l.file, { strength: l.strength ?? 1, target: l.target || "both" });
  const mSel = h("select", { class: "grow" }, opts.models.map((m) => h("option", { value: m.id }, m.name + (m.supported ? "" : " — вшивание недоступно"))));
  mSel.value = B.model;
  // варианты и части — переключатели, а не выпадающие списки: длинные названия переносятся, а не обрезаются
  const vSel = h("div", { class: "bake-radios" });
  const pSel = h("div", { class: "bake-radios" });
  const pField = h("div", { class: "field" }, h("label", {}, "Какую часть модели менять"), pSel);
  const radio = (group, value, checked, disabled, text, onpick) => h("label", { class: "check bake-radio" + (disabled ? " dim" : "") },
    h("input", { type: "radio", name: group, value, checked, disabled, onchange: onpick }), h("span", {}, text));
  const loraBox = h("div", { class: "bake-loras" });
  const nameIn = h("input", { type: "text", class: "grow", maxlength: "120", oninput: () => { B.nameTouched = true; B.name = nameIn.value; replan(); } });
  const info = h("div", { class: "bake-info" });
  const mdl = () => opts.models.find((m) => m.id === B.model);
  const varObj = () => (mdl().variants || []).find((v) => v.id === B.variant);
  function fillVariants() {
    const m = mdl(); vSel.innerHTML = "";
    if (!m.variants.find((v) => v.id === B.variant)) B.variant = m.installed_variant || (m.variants[0] || {}).id;
    for (const v of m.variants) vSel.append(radio("bkVar", v.id, v.id === B.variant, false, `${v.title}` + (v.precision ? ` · ${PREC_T[v.precision] || v.precision}` : ""),
      () => { B.variant = v.id; fillParts(); replan(); }));
    fillParts();
  }
  function fillParts() {
    const v = varObj(); pSel.innerHTML = "";
    const parts = (v && v.parts) || [];
    if (!parts.find((p) => p.id === B.part && p.installed)) B.part = (parts.find((p) => p.installed) || parts[0] || {}).id;
    for (const p of parts) pSel.append(radio("bkPart", p.id, p.id === B.part, !p.installed, p.title + ` (${fmtGB(p.size_gb)})` + (p.installed ? "" : " — не скачана"),
      () => { B.part = p.id; replan(); }));
    setVisible(pField, parts.length > 1);
    renderLoraPick();
  }
  function renderLoraPick() {
    const m = mdl(); loraBox.innerHTML = "";
    const g = loraGroups(S.loras, m.id);
    const row = (l, kind) => {
      const st = B.sel.get(l.file);
      const cb = h("input", { type: "checkbox", checked: !!st, onchange: () => { if (cb.checked) B.sel.set(l.file, { strength: 1, target: "both" }); else B.sel.delete(l.file); renderLoraPick(); replan(); } });
      const r = h("div", { class: "bake-lora" + (st ? " on" : "") },
        h("label", { class: "check nm" }, cb, h("span", {}, loraTitle(l))),
        kind === "this" ? h("span", { class: "badge ok" }, "для этой модели") : kind === "other" ? h("span", { class: "badge warn" }, `для другой модели: ${l.for_model_name || l.for_model}`) : h("span", { class: "badge" }, "модель неизвестна"));
      if (st) {
        const num = h("input", { type: "number", min: "-2", max: "2", step: "0.05", value: st.strength });
        const rng = h("input", { type: "range", min: "-2", max: "2", step: "0.05", value: st.strength });
        const sync = (v) => { st.strength = Math.round(+v * 100) / 100; num.value = st.strength; rng.value = st.strength; replan(); };
        num.oninput = () => sync(num.value); rng.oninput = () => sync(rng.value);
        const sl = h("div", { class: "sl" }, h("span", { class: "muted small" }, "Сила"), rng, num);
        if (m.lora_target) {
          const t = h("select", { onchange: () => { st.target = t.value; replan(); } },
            h("option", { value: "both" }, "в обе (high + low)"), h("option", { value: "high" }, "только high noise"), h("option", { value: "low" }, "только low noise"));
          t.value = st.target || "both"; sl.append(t);
        }
        r.append(sl);
      }
      return r;
    };
    if (g.this.length) loraBox.append(h("div", { class: "bake-grp" }, `Для этой модели (${m.name})`), ...g.this.map((l) => row(l, "this")));
    const rest = [...g.other, ...g.unknown];
    if (rest.length) {
      loraBox.append(h("div", { class: "bake-grp" }, "Для других моделей / неизвестно"),
        h("div", { class: "note warn" }, "LoRA от другой модели обычно портит результат или не применяется вовсе. Вшивайте только LoRA, сделанные для выбранной модели."),
        ...g.other.map((l) => row(l, "other")), ...g.unknown.map((l) => row(l, "unknown")));
    }
  }
  const replan = debounce(async () => {
    const m = mdl();
    const body = { model_id: B.model, variant_id: B.variant, part_id: B.part, name: B.nameTouched ? B.name : "",
      loras: [...B.sel.entries()].map(([file, v]) => ({ file, strength: v.strength, target: v.target })) };
    info.innerHTML = "";
    if (!m.supported) { info.append(h("div", { class: "note err" }, m.reason)); B.plan = null; updBtn(); return; }
    if (!body.loras.length) { info.append(h("div", { class: "note" }, "Отметьте LoRA, которые нужно вшить.")); B.plan = null; updBtn(); return; }
    let p;
    try { p = await api("/api/bake/plan", body, { quiet: true }); } catch (e) { info.append(h("div", { class: "note err" }, e.message)); return; }
    B.plan = p;
    if (!B.nameTouched && p.default_name) { nameIn.value = p.default_name; }
    if (p.blocked) info.append(h("div", { class: "note err" }, p.blocked));
    for (const w of p.warnings || []) info.append(h("div", { class: "note warn" }, w));
    for (const n of p.notes || []) info.append(h("div", { class: "note" }, n));
    if (!p.blocked) {
      const kv = h("div", { class: "kv" });
      const add = (k, v) => kv.append(h("div", {}, k), h("div", {}, v));
      add("Размер файла", `≈ ${fmtGB(p.size_gb)}` + ((p.slots || []).length > 1 ? " (high + low)" : ""));
      add("Свободно на диске моделей", p.free_models_gb != null ? fmtGB(p.free_models_gb) : "—");
      if (!p.same_disk) add("Свободно в папке результатов", p.free_output_gb != null ? fmtGB(p.free_output_gb) : "—");
      add("Оперативная память", `${fmtGB(p.ram_gb)} (нужно ≥ ${fmtGB(p.need_ram_gb)})`);
      add("Займёт по времени", `${fmtDur(p.est_seconds)} — ${p.est_note}`);
      add("Куда", p.dest_dir);
      add("Где появится", `«Создать» → «Модель»: ${p.model_name} · свои веса: ${nameIn.value}` + ((p.modes || []).length ? ` (режимы: ${(p.modes || []).map((x) => ({ t2v: "текст → видео", t2i: "текст → фото", i2v: "кадр → видео", depth: "управление", flf: "первый + последний кадр" }[x] || x)).join(", ")})` : ""));
      info.append(kv);
    }
    updBtn();
  }, 250);
  let startBtn = null;
  const updBtn = () => { if (startBtn) startBtn.disabled = !B.plan || !!B.plan.blocked; };
  mSel.onchange = () => { B.model = mSel.value; B.variant = null; B.part = null; B.nameTouched = false; B.sel.clear(); fillVariants(); replan(); };
  const body = h("div", { class: "bake-dlg" },
    h("p", { class: "muted small" }, "LoRA будут навсегда вписаны в копию весов модели — получатся «свои веса», которые не нужно подключать при каждой генерации. Исходная модель не меняется."),
    h("div", { class: "field" }, h("label", {}, "Модель"), h("div", { class: "row gap wrap" }, mSel)),
    h("div", { class: "field" }, h("label", {}, "Вариант весов (установленные)"), vSel),
    pField,
    h("div", { class: "field" }, h("label", {}, "LoRA и сила"), loraBox),
    h("div", { class: "field" }, h("label", {}, "Название"), h("div", { class: "row gap wrap" }, nameIn)),
    info);
  fillVariants();
  replan();
  $("#modal").classList.add("wide");
  const p = modal("Вшить LoRA в модель", body, [
    { text: "Отмена", value: false },
    { text: "Создать", value: true, cls: "primary", onClick: async () => {
      if (!B.plan || B.plan.blocked) return false;
      try {
        const r = await api("/api/bake/start", { model_id: B.model, variant_id: B.variant, part_id: B.part, name: nameIn.value,
          loras: [...B.sel.entries()].map(([file, v]) => ({ file, strength: v.strength, target: v.target })) });
        toast(r && r.queued ? `Вшивание поставлено в очередь: №${r.position}. Начнётся само после текущей работы.` : "Вшивание LoRA началось — прогресс в «Моделях» и на вкладке «Создать»", "ok");
      } catch (e) { return false; }
      return true;
    } }]);
  startBtn = $$("#modalFoot .btn").pop();
  updBtn();
  await p;
  $("#modal").classList.remove("wide");
}
$("#bakeOpen").onclick = () => openBake({});


// ====================== «Промпт с референса (JSON)» ======================
// Модель Qwen3.5 VL смотрит на фото-референс и пишет дизайн-скрипт на английском в JSON. Разделы — галочки
// (группы с «Все»/«Ничего»), выбор запоминается. Работа идёт в общей очереди (kind "describe").
const DS_LS = "gs_describe";
function dsLoad() {
  try { return JSON.parse(localStorage.getItem(DS_LS) || "null") || {}; } catch (e) { return {}; }
}
function dsSave() {
  try { localStorage.setItem(DS_LS, JSON.stringify({ sel: [...DS.sel], detail: DS.detail, notes: DS.notes })); } catch (e) { /* */ }
}
function dsJobActive(job) { return job && job.kind === "describe" && !["done", "error", "stopped"].includes(job.status); }
async function openDescribe(opts = {}) {
  let info;
  try { info = await api("/api/describe/info"); } catch (e) { return; }
  DS.info = info;
  const saved = dsLoad();
  const known = new Set(info.sections.map((x) => x.key));
  DS.sel = new Set((saved.sel || info.selected).filter((k) => known.has(k)));
  info.sections.filter((x) => x.locked).forEach((x) => DS.sel.add(x.key));
  DS.detail = saved.detail || info.detail || "detailed";
  DS.notes = saved.notes !== undefined ? saved.notes : (info.notes || "");
  DS.result = null; DS.jobId = null; DS.path = null; DS.editing = false; DS.manualText = null; DS.editText = ""; DS.editNote = ""; DS.handled = null;
  DS.showSetup = false; DS.rowEdit = null; DS.rowDraft = null; DS.rowAsk = {}; DS.glossOn = {}; DS.addSel = new Set(); DS.fullJson = false;
  if (opts.path) { DS.path = opts.path; DS.token = null; DS.name = opts.name || ""; }
  if (opts.jobId) {
    DS.jobId = opts.jobId;
    try { DS.result = await api("/api/describe/result?id=" + encodeURIComponent(opts.jobId), undefined, { quiet: true }); } catch (e) { DS.result = null; }
    if (DS.result) {
      DS.token = DS.result.image; DS.path = null; DS.name = DS.result.name || "";
      DS.sel = new Set(DS.result.sections); DS.detail = DS.result.detail; DS.notes = DS.result.notes || "";
    }
  } else if (S.job && DS_KINDS.includes(S.job.kind) && !["done", "error", "stopped"].includes(S.job.status)) DS.jobId = S.job.id;
  const body = h("div", { class: "desc-dlg" });
  DS.root = body;
  dsRender();
  DS.isOpen = true;
  $("#modal").classList.add("wide");
  const p = modal("Промпт с референса (JSON)", body, []);
  describeLive(S.job);
  await p;
  DS.isOpen = false;
  $("#modal").classList.remove("wide");
}
$("#descOpen").onclick = () => openDescribe({});

function dsRefUrl() { return DS.token ? "/api/input/" + encodeURIComponent(DS.token) : DS.path ? fileUrl(DS.path) : null; }
function dsRender() {
  const info = DS.info, body = DS.root;
  body.innerHTML = "";
  // --- модель
  const mbox = h("div", { class: "desc-model" });
  if (!info.installed) {
    const d = info.download || {};
    const live = (S.live && S.live.downloads && S.live.downloads.items || []).filter((i) => (d.files || []).includes(i.file_id));
    const going = d.downloading || live.some((i) => ["queued", "downloading", "paused"].includes(i.status));
    mbox.append(h("div", { class: "note warn" },
      h("div", {}, h("b", {}, "Нужна модель «" + (info.name || "Описание референса") + "»"), " — она смотрит на картинку и пишет описание. Скачивается один раз."),
      d.variant_title ? h("div", { class: "muted small" }, "Рекомендуется для вашего компьютера: " + d.variant_title + (d.verdict && d.verdict.reason ? " — " + d.verdict.reason : "")) : null,
      h("div", { class: "row gap wrap mt" },
        going ? h("span", { class: "badge" }, "Скачивается… прогресс — в «Моделях»")
          : h("button", { class: "btn primary", id: "descDownload", onclick: async () => {
            try { await api("/api/models/download_base", { model_id: info.model_id }); toast("Модель скачивается — прогресс в «Моделях» и в полосе загрузок", "ok"); } catch (e) { return; }
            DS.info = await api("/api/describe/info"); dsRender();
          } }, `Скачать модель (${fmtGB(d.need_gb)})`),
        h("button", { class: "btn", onclick: () => { closeModal(undefined); switchTab("models"); } }, "Другие варианты — во вкладке «Модели»"))));
  } else {
    const v = info.variants.find((x) => x.id === info.variant) || {};
    mbox.append(h("div", { class: "muted small" }, "Модель: " + (info.variant_title || info.variant) + (v.verdict && v.verdict.level !== "ok" ? " · " + v.verdict.text : "")));
  }
  body.append(mbox);

  // --- референс
  const refBox = h("div", { class: "desc-ref" });
  const url = dsRefUrl();
  if (url) {
    refBox.append(h("div", { class: "desc-thumb" }, h("img", { src: url, alt: "" })),
      h("div", { class: "desc-refside" }, h("div", { class: "small" }, DS.name || "Референс"),
        h("button", { class: "btn small", onclick: () => { DS.token = null; DS.path = null; DS.name = ""; dsRender(); } }, "Заменить картинку")));
  } else {
    refBox.append(dropZone({ title: "Фото-референс", hint: "PNG, JPG, WEBP", accept: "image", required: true,
      onFiles: async (files) => {
        const f = files[0];
        if (f.gsOut) { DS.path = f.gsOut.path; DS.token = null; DS.name = f.gsOut.name; dsRender(); return; }
        const r = await uploadFile(f); DS.token = r.token; DS.path = null; DS.name = r.name; dsRender();
      } }));
  }
  body.append(h("div", { class: "field" }, h("label", {}, "Референс"), refBox));

  const setup = h("div", { class: "desc-setup" });
  // --- подробность
  const seg = h("div", { class: "seg wrap", role: "radiogroup" });
  for (const [id, t] of Object.entries(info.details)) {
    seg.append(h("button", { type: "button", class: DS.detail === id ? "on" : "", onclick: () => { DS.detail = id; dsSave(); dsRender(); } }, t));
  }
  setup.append(h("div", { class: "field" }, h("label", {}, "Подробность"), seg));

  // --- разделы
  const secs = info.sections;
  const allBtn = (keys, on) => () => { keys.forEach((k) => { const s = secs.find((x) => x.key === k); if (s.locked) return; on ? DS.sel.add(k) : DS.sel.delete(k); }); dsSave(); dsRender(); };
  const narrow = window.innerWidth <= 720;
  const groups = h("div", { class: "desc-groups" });
  info.groups.forEach((g, gi) => {
    const gs = secs.filter((x) => x.group === g.id);
    const n = gs.filter((x) => DS.sel.has(x.key)).length;
    DS.openGroups = DS.openGroups || {};
    const open = DS.openGroups[g.id] !== undefined ? DS.openGroups[g.id] : (!narrow || gi < 2);
    const det = h("details", { class: "desc-group", open: open || undefined });
    det.addEventListener("toggle", () => { DS.openGroups[g.id] = det.open; });
    det.append(h("summary", {}, h("span", { class: "gt" }, g.title), h("span", { class: "muted small" }, ` ${n} из ${gs.length}`)));
    const chips = h("div", { class: "chips" });
    for (const x of gs) {
      const cb = h("input", { type: "checkbox", checked: DS.sel.has(x.key) || undefined, disabled: x.locked || undefined,
        onchange: (e) => { e.target.checked ? DS.sel.add(x.key) : DS.sel.delete(x.key); dsSave(); dsRender(); } });
      chips.append(h("label", { class: "chip" + (DS.sel.has(x.key) ? " on" : "") + (x.locked ? " locked" : ""), title: x.locked ? "Всегда входит в описание" : "" }, cb, h("span", {}, x.title)));
    }
    det.append(h("div", { class: "row gap wrap gbtns" },
      h("button", { type: "button", class: "btn small", onclick: allBtn(gs.map((x) => x.key), true) }, "Все"),
      h("button", { type: "button", class: "btn small", onclick: allBtn(gs.map((x) => x.key), false) }, "Ничего")), chips);
    groups.append(det);
  });
  const total = DS.sel.size;
  setup.append(h("div", { class: "field" },
    h("div", { class: "lblrow" }, h("label", {}, `Что описать · выбрано ${total} из ${secs.length}`),
      h("div", { class: "trbtns" },
        h("button", { type: "button", class: "btn small", onclick: allBtn(secs.map((x) => x.key), true) }, "Все"),
        h("button", { type: "button", class: "btn small", onclick: allBtn(secs.map((x) => x.key), false) }, "Ничего"),
        h("button", { type: "button", class: "btn small", onclick: () => { DS.sel = new Set(secs.filter((x) => x.on || x.locked).map((x) => x.key)); dsSave(); dsRender(); } }, "По умолчанию"))),
    groups));

  // --- что учесть
  const ta = h("textarea", { rows: 2, placeholder: "Необязательно: на что обратить внимание (можно по-русски), например «подробно про свет и плёночный грейдинг»" });
  ta.value = DS.notes || "";
  ta.addEventListener("input", () => { DS.notes = ta.value; dsSave(); });
  setup.append(h("div", { class: "field" }, h("label", {}, "Что учесть"), ta));

  // --- запуск
  const est = (info.estimate || {})[DS.detail] || {};
  const hasRef = !!(DS.token || DS.path);
  const busyOther = S.job && !["done", "error", "stopped"].includes(S.job.status) && S.job.kind !== "describe";
  const run = h("div", { class: "row gap wrap desc-run" },
    h("button", { class: "btn primary", id: "descStart", disabled: (!info.installed || !hasRef || dsJobActive(S.job)) || undefined,
      onclick: dsStart }, "Создать описание"),
    h("span", { class: "muted small" }, !info.installed ? "Сначала скачайте модель" : !hasRef ? "Загрузите фото-референс"
      : (est.seconds ? `Прогноз ${fmtDur(est.seconds)}` : "") + (busyOther ? " · начнётся после текущей работы" : "")));
  setup.append(run);
  if (DS.result && DS.result.versions && DS.result.versions.length && !DS.showSetup) {
    body.append(h("div", { class: "row gap wrap desc-sum" },
      h("span", {}, `${DS.sel.size} пунктов · ${DS.detail === "brief" ? "кратко" : "подробно"}`),
      h("button", { class: "btn small", onclick: () => { DS.showSetup = true; dsRender(); } }, "Изменить выбор и описать заново")));
  } else body.append(setup);
  DS.refs = { live: h("div", { class: "desc-live hidden" }), out: h("div", { class: "desc-out" }) };
  body.append(DS.refs.live, DS.refs.out);
  dsRenderResult();
}
async function dsStart() {
  const b = { detail: DS.detail, notes: DS.notes, sections: [...DS.sel], name: DS.name };
  if (DS.token) b.image = DS.token; else if (DS.path) b.path = DS.path;
  let r;
  try { r = await api("/api/describe/start", b); } catch (e) { return; }
  DS.result = null;
  if (r && r.queued) { toast(`Описание в очереди: №${r.position}. Начнётся само после текущей работы.`, "ok"); DS.jobId = "queued"; }
  else if (r) { DS.jobId = r.id; if (r.extra && r.extra.image) { DS.token = r.extra.image; DS.path = null; } }
  dsRender();
  describeLive(S.job);
}
const DS_KINDS = ["describe", "describe_edit", "describe_gloss"];
function dsSig(r) { return r ? `${r.id}:${(r.versions || []).length}:${r.current}:${r.ts}` : ""; }
function describeLive(job) {
  if (!DS.isOpen || !DS.refs) return;
  if (job && DS_KINDS.includes(job.kind) && DS.jobId === "queued" && job.status !== "done") DS.jobId = job.id;
  const mine = job && DS_KINDS.includes(job.kind) && job.id === DS.jobId;
  const allLive = [DS.refs.live, DS.refs.elive, ...Object.values(DS.refs.rowlive || {})].filter(Boolean);
  if (!mine) { allLive.forEach((x) => setVisible(x, false)); return; }
  const ex = job.extra || {};
  const onBase = job.kind !== "describe" || (ex.root && ex.root !== job.id);   // правка / перевод / добавление пункта
  const live = (job.kind === "describe_edit" && ex.section && (DS.refs.rowlive || {})[ex.section])
    || (onBase && DS.refs.elive) || DS.refs.live;
  allLive.filter((x) => x !== live).forEach((x) => setVisible(x, false));
  if (!["done", "error", "stopped"].includes(job.status)) {
    setVisible(live, true);
    const pct = job.percent != null ? Math.round(job.percent) : null;
    if (!live.firstChild) {
      live.append(h("div", { class: "row between wrap gap" }, h("span", { class: "dph" }), h("button", { class: "btn small", onclick: () => api("/api/stop", {}) }, "Остановить")),
        h("div", { class: "progress" }, h("div", { class: "bar" })), h("pre", { class: "json-out stream" }));
    }
    live.querySelector(".dph").textContent = (job.phase || "Подготовка…") + ` · прошло ${fmtClock(job.elapsed)}` + (job.eta != null ? ` · осталось ${fmtDur(job.eta)}` : "");
    live.querySelector(".progress").classList.toggle("indet", pct == null);
    live.querySelector(".bar").style.width = (pct || 0) + "%";
    const pre = live.querySelector("pre");
    const part = ex.partial || "";
    pre.textContent = part; setVisible(pre, !!part);
    pre.scrollTop = pre.scrollHeight;
    $$("#descStart, .ds-apply").forEach((b) => { b.disabled = true; });
    return;
  }
  setVisible(live, false); live.innerHTML = "";
  if (DS.handled === job.id + job.status) return;
  DS.handled = job.id + job.status;
  if (job.status === "done" && ex.result) {
    const ed = ex.edit;
    DS.editNote = ed && !ed.ok ? ed.note : "";
    if (ed && ed.ok) { DS.editText = ""; if (ex.section && DS.rowAsk) delete DS.rowAsk[ex.section]; }
    if (job.kind === "describe" && !onBase) DS.showSetup = false;
    DS.result = ex.result; DS.editing = false; DS.rowEdit = null; dsRender();
  } else if (job.status === "error") {
    const box = onBase && DS.refs.enote ? DS.refs.enote : DS.refs.out;
    if (box === DS.refs.out) box.innerHTML = "";
    box.append(h("div", { class: "note err" }, job.error || "Не удалось"));
    $$("#descStart, .ds-apply").forEach((b) => { b.disabled = false; });
  } else if (job.status === "stopped") $$("#descStart, .ds-apply").forEach((b) => { b.disabled = false; });
}
function dsCur() { const r = DS.result; return r && r.versions && r.versions.length ? r.versions[r.current] : null; }
function dsText() { const r = DS.result; const v = dsCur(); return v ? v.json : r ? (r.json || r.raw || "") : ""; }
// JSON с подсветкой изменённых значений (пути как в describe.deep_diff: a.b[0].c)
function jsonHtml(v, path, ind, chg) {
  const pad = "  ".repeat(ind + 1), end = "  ".repeat(ind);
  const leaf = (x) => { const t = esc(JSON.stringify(x)); return chg.has(path) ? `<span class="jchg" title="изменено">${t}</span>` : t; };
  if (Array.isArray(v)) {
    if (!v.length) return leaf(v);
    return "[\n" + v.map((x, i) => pad + jsonHtml(x, `${path}[${i}]`, ind + 1, chg)).join(",\n") + "\n" + end + "]";
  }
  if (v && typeof v === "object") {
    const ks = Object.keys(v);
    if (!ks.length) return leaf(v);
    return "{\n" + ks.map((k) => pad + esc(JSON.stringify(k)) + ": " + jsonHtml(v[k], path ? `${path}.${k}` : k, ind + 1, chg)).join(",\n") + "\n" + end + "}";
  }
  return leaf(v);
}
function jsonErrText(text) {
  try { const v = JSON.parse(text); return v && typeof v === "object" && !Array.isArray(v) ? "" : "нужен JSON-объект {…}"; } catch (e) {
    const lc = /line (\d+) column (\d+)/.exec(e.message || "");
    if (lc) return `строка ${lc[1]}, столбец ${lc[2]}`;
    const m = /position (\d+)/.exec(e.message || "");
    if (m) { const pos = +m[1]; const before = text.slice(0, pos).split("\n"); return `строка ${before.length}, столбец ${before[before.length - 1].length + 1}: ${e.message}`; }
    return e.message || "ошибка JSON";
  }
}
async function dsVersion(op, extra = {}) {
  try { DS.result = await api("/api/describe/version", { id: DS.result.id, op, ...extra }); } catch (e) { return false; }
  DS.editing = false; dsRender(); return true;
}
async function dsApplyEdit(section) {
  const instr = ((section ? (DS.rowAsk || {})[section] : DS.editText) || "").trim();
  if (!instr) { toast("Напишите, что изменить", "err"); return; }
  let r;
  try { r = await api("/api/describe/edit", { id: DS.result.id, instruction: instr, section: section || undefined }); } catch (e) { return; }
  DS.editNote = "";
  if (r && r.queued) { toast(`Правка в очереди: №${r.position}. Начнётся сама после текущей работы.`, "ok"); DS.jobId = "queued"; }
  else if (r) DS.jobId = r.id;
  dsRender(); describeLive(S.job);
}
async function dsStartJob(path, body, what) {
  let r;
  try { r = await api(path, body); } catch (e) { return null; }
  if (r && r.cached) { DS.result = r.result; dsRender(); return r; }
  if (r && r.queued) { toast(`${what} в очереди: №${r.position}. Начнётся сама после текущей работы.`, "ok"); DS.jobId = "queued"; }
  else if (r) DS.jobId = r.id;
  dsRender(); describeLive(S.job);
  return r;
}
// «По-русски» у пункта: быстрый перевод значений переводчиком (Opus-MT, ключи не трогаются);
// «Пересказ моделью» — прежний вариант: Qwen пишет связный русский пересказ всех пунктов версии (медленнее)
DS.mt = {};
function dsMtLines(v, path, out) {
  if (typeof v === "string") out.push([path, v]);
  else if (Array.isArray(v)) v.forEach((x) => dsMtLines(x, path, out));
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) dsMtLines(x, path ? path + " · " + k.replace(/_/g, " ") : k.replace(/_/g, " "), out);
  return out;
}
async function dsMtGloss(key, value) {
  const src = JSON.stringify(value);
  const c = DS.mt[key];
  if (c && c.src === src && (c.text || c.busy)) { dsRender(); return; }
  DS.mt[key] = { src, busy: true };
  dsRender();
  try {
    const r = await api("/api/translate", { text: JSON.stringify({ v: value }), direction: "en-ru" });
    DS.mt[key] = { src, text: dsMtLines(JSON.parse(r.text).v, "", []) };
  } catch (e) { DS.mt[key] = { src, error: true }; }
  dsRender();
}
function dsGlossBox(key, value, cur, gl) {
  const c = DS.mt[key];
  const box = h("div", { class: "dsrow-gloss small" });
  if (!c || c.busy) box.append(h("div", { class: "muted" }, "Перевожу…"));
  else if (c.error) box.append(h("div", { class: "muted" }, "Переводчик недоступен — попробуйте «Пересказ моделью»"));
  else if (c.text) c.text.forEach(([p, t]) => box.append(h("div", {}, p ? h("span", { class: "muted" }, p + ": ") : null, t)));
  if (gl) box.append(h("div", { class: "dsrow-llm" }, h("span", { class: "muted" }, "Пересказ моделью: "), gl));
  else box.append(h("button", { class: "btn small", disabled: dsBusy() || undefined, title: "Связный русский пересказ всех пунктов этой версии моделью описания (медленнее, по смыслу, а не дословно)",
    onclick: () => dsStartJob("/api/describe/gloss", { id: DS.result.id }, "Пересказ") }, cur.gloss ? "Пересказ моделью: —" : "Пересказ моделью"));
  return box;
}
function dsFragment(key, value) {
  return JSON.stringify({ [key]: value }, null, 2).slice(2, -2).split("\n").map((l) => l.replace(/^ {2}/, "")).join("\n").trim();
}
function dsAutoGrow(ta) { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight + 4, 900) + "px"; }
function dsBusy() { return !!(S.job && DS_KINDS.includes(S.job.kind) && !["done", "error", "stopped"].includes(S.job.status)); }
function dsSecMap() { const m = {}; ((DS.info || {}).sections || []).forEach((x) => { m[x.key] = x; }); return m; }
function dsGroupTitle(gid) { const g = ((DS.info || {}).groups || []).find((x) => x.id === gid); return g ? g.title : ""; }

function dsRow(key, value, cur, secs) {
  const sec = secs[key] || { title: key, group: "" };
  const chg = new Set((cur.n > 1 ? cur.changed || [] : []).filter((p) => p === key || p.startsWith(key + ".") || p.startsWith(key + "[")));
  const changedHere = cur.n > 1 && (cur.sections_changed || []).includes(key);
  const badges = h("div", { class: "badges" });
  if (changedHere) {
    if (cur.kind === "edit" && cur.scope && cur.scope !== key) badges.append(h("span", { class: "badge warn" }, `изменено из‑за правки «${(secs[cur.scope] || {}).title || cur.scope}»`));
    else if (cur.kind === "manual") badges.append(h("span", { class: "badge warn" }, "вручную"));
    else if (cur.kind === "add") badges.append(h("span", { class: "badge ok" }, "добавлено"));
    else badges.append(h("span", { class: "badge warn" }, "изменено"));
  }
  DS.glossOn = DS.glossOn || {};
  const gl = (cur.gloss || {})[key];
  const left = h("div", { class: "dsrow-l" },
    h("div", { class: "dsrow-t" }, sec.title), sec.group ? h("div", { class: "muted small" }, dsGroupTitle(sec.group)) : null, badges,
    h("div", { class: "row gap wrap dsrow-btns" },
      h("button", { class: "btn small", onclick: () => copyText(dsFragment(key, value), "пункт «" + sec.title + "»") }, "Копировать"),
      sec.locked ? null : h("button", { class: "btn small", onclick: () => dsVersion("remove", { key }) }, "Убрать пункт"),
      h("label", { class: "check small" }, h("input", { type: "checkbox", checked: DS.glossOn[key] || undefined, onchange: (e) => {
        DS.glossOn[key] = e.target.checked;
        if (e.target.checked) dsMtGloss(key, value); else dsRender();
      } }), "По-русски")),
    DS.glossOn[key] ? dsGlossBox(key, value, cur, gl) : null);
  const right = h("div", { class: "dsrow-r" });
  const err = h("div", { class: "note err hidden" });
  if (DS.rowEdit === key) {
    const ta = h("textarea", { class: "json-out json-edit dsrow-code", spellcheck: "false" });
    ta.value = DS.rowDraft != null ? DS.rowDraft : dsFragment(key, value);
    const done = async (apply) => {
      if (!apply) { DS.rowEdit = null; DS.rowDraft = null; dsRender(); return; }
      if (ta.value.trim() === dsFragment(key, value).trim()) { DS.rowEdit = null; DS.rowDraft = null; dsRender(); return; }
      const chk = await api("/api/describe/version", { id: DS.result.id, op: "check_section", key, text: ta.value }, { quiet: true }).catch((e) => ({ error: e.message }));
      if (chk.error) { err.textContent = chk.error; setVisible(err, true); return; }
      try { DS.result = await api("/api/describe/version", { id: DS.result.id, op: "manual_section", key, text: ta.value }, { quiet: true }); }
      catch (e) { err.textContent = e.message; setVisible(err, true); return; }
      DS.rowEdit = null; DS.rowDraft = null; dsRender();
    };
    ta.addEventListener("input", () => { DS.rowDraft = ta.value; dsAutoGrow(ta); setVisible(err, false); });
    ta.addEventListener("blur", () => setTimeout(() => { if (DS.rowEdit === key && document.activeElement !== ta) done(true); }, 120));
    ta.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(false); } if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); e.stopPropagation(); done(true); } });
    right.append(ta, err, h("div", { class: "muted small" }, "Правка JSON этого пункта: проверяется при выходе из поля (Esc — отменить)."));
    setTimeout(() => { dsAutoGrow(ta); ta.focus(); }, 0);
  } else {
    const pre = h("pre", { class: "json-out dsrow-code", tabindex: "0", title: "Нажмите, чтобы править",
      html: esc(JSON.stringify(key)) + ": " + jsonHtml(value, key, 0, chg) });
    const edit = () => { if (dsBusy()) return; DS.rowEdit = key; DS.rowDraft = null; dsRender(); };
    pre.addEventListener("click", edit);
    pre.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); edit(); } });
    right.append(pre);
  }
  DS.rowAsk = DS.rowAsk || {};
  const ask = h("input", { type: "text", placeholder: "Попросить ИИ изменить этот пункт", title: "Можно по-русски; Enter — применить", value: DS.rowAsk[key] || "" });
  ask.addEventListener("input", () => { DS.rowAsk[key] = ask.value; });
  ask.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); dsApplyEdit(key); } });
  DS.refs.rowlive[key] = h("div", { class: "desc-live hidden" });
  const askMic = h("span", {});
  const aiRow = h("div", { class: "dsrow-ai" }, ask, askMic,
    h("button", { class: "btn small ds-apply", disabled: (!(DS.info || {}).installed || dsBusy()) || undefined, onclick: () => dsApplyEdit(key) }, "Применить"));
  attachMic(ask, askMic);
  return h("div", { class: "dsrow" + (changedHere ? " chg" : ""), dataset: { key } }, left, h("div", { class: "dsrow-rc" }, right, aiRow, DS.refs.rowlive[key]));
}

function dsRenderResult() {
  const out = DS.refs.out; out.innerHTML = "";
  DS.refs.rowlive = {};
  const r = DS.result; if (!r) return;
  const cur = dsCur();
  const secs = dsSecMap();
  if (!r.ok) out.append(h("div", { class: "note warn" }, r.note || "Ответ модели не в формате JSON — показан как есть."));
  if (cur) {
    const vs = r.versions;
    const sel = h("select", { "aria-label": "Версия", onchange: (e) => dsVersion("goto", { index: +e.target.value }) },
      vs.map((v, i) => h("option", { value: i, selected: i === r.current || undefined }, `v${v.n} · ${v.label}`)));
    out.append(h("div", { class: "row gap wrap desc-vers" },
      h("button", { class: "btn small", disabled: r.current <= 0 || undefined, onclick: () => dsVersion("undo"), title: "Предыдущая версия" }, "↶ Отменить"),
      h("button", { class: "btn small", disabled: r.current >= vs.length - 1 || undefined, onclick: () => dsVersion("redo"), title: "Следующая версия" }, "↷ Вернуть"),
      h("span", { class: "muted small" }, "Версия:"), sel));
    if (cur.pending) {
      const d = cur.diff || {};
      const why = [d.ratio != null ? `изменено ${Math.round(d.ratio * 100)}% значений` : "",
        (d.added_sections || []).length ? "добавлены разделы: " + d.added_sections.join(", ") : "",
        (d.removed_sections || []).length ? "удалены разделы: " + d.removed_sections.join(", ") : "",
        cur.scope && (cur.dependent || []).length ? "задеты пункты: " + cur.dependent.map((k) => (secs[k] || {}).title || k).join(", ") : ""].filter(Boolean).join("; ");
      out.append(h("div", { class: "note warn" }, h("div", {}, h("b", {}, "Правка изменила больше, чем просили"), " — " + why + ". Проверьте подсвеченные места."),
        h("div", { class: "row gap wrap mt" }, h("button", { class: "btn small primary", onclick: () => dsVersion("keep") }, "Оставить"),
          h("button", { class: "btn small", onclick: () => dsVersion("discard") }, "Отменить правку"))));
    }
    if (cur.n > 1 && (cur.changed || []).length) {
      const ch = cur.changed, shown = ch.slice(0, 12);
      out.append(h("div", { class: "small desc-changed" }, h("b", {}, "Изменено: "), shown.join(", ") + (ch.length > shown.length ? ` и ещё ${ch.length - shown.length}` : "")));
    } else if (cur.n > 1 && cur.kind !== "remove") out.append(h("div", { class: "small muted" }, "Изменений нет — модель вернула тот же JSON."));
    // --- «Изменить всё» (правка сразу нескольких пунктов)
    const est = r.edit_estimate || {};
    const ta = h("textarea", { rows: 2, placeholder: "Изменить всё описание: «замени платье на чёрное», «свет — закат, контровой», «грейдинг холоднее в тенях». Можно по-русски." });
    ta.value = DS.editText || "";
    ta.addEventListener("input", () => { DS.editText = ta.value; });
    ta.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); e.stopPropagation(); if (!$("#descApply").disabled) dsApplyEdit(); } });
    const busyOther = S.job && !["done", "error", "stopped"].includes(S.job.status) && !DS_KINDS.includes(S.job.kind);
    DS.refs.enote = h("div", {});
    if (DS.editNote) DS.refs.enote.append(h("div", { class: "note warn" }, DS.editNote));
    DS.refs.elive = h("div", { class: "desc-live hidden" });
    const allMic = h("span", {});
    out.append(h("div", { class: "field desc-edit" }, h("div", { class: "lblrow" }, h("label", {}, "Изменить всё"), allMic), ta,
      h("div", { class: "row gap wrap desc-run" },
        h("button", { class: "btn primary ds-apply", id: "descApply", disabled: (!(DS.info || {}).installed || dsBusy()) || undefined, onclick: () => dsApplyEdit(), title: "Ctrl+Enter" }, "Применить"),
        h("span", { class: "muted small" }, !(DS.info || {}).installed ? "Сначала скачайте модель" : (est.seconds ? `≈ ${fmtDur(est.seconds, false)} на правку` : "") + (busyOther ? " · начнётся после текущей работы" : "")),
        h("label", { class: "check small desc-full" }, h("input", { type: "checkbox", checked: DS.fullJson || undefined, onchange: (e) => { DS.fullJson = e.target.checked; DS.editing = false; dsRender(); } }), "Весь JSON")),
      DS.refs.enote, DS.refs.elive));
    attachMic(ta, allMic);
  }
  // --- пункты (строки) или весь JSON
  if (!cur || DS.fullJson) {
    if (DS.editing && cur) {
      const ta = h("textarea", { class: "json-out json-edit", spellcheck: "false", rows: 18 });
      ta.value = DS.manualText != null ? DS.manualText : cur.json;
      const errBox = h("div", { class: "note err hidden" });
      const check = async () => {
        const res = await api("/api/describe/version", { id: r.id, op: "check", text: ta.value }, { quiet: true }).catch((x) => ({ error: "JSON с ошибкой — " + jsonErrText(ta.value) || x.message }));
        errBox.textContent = res.error || ""; setVisible(errBox, !!res.error); return !res.error;
      };
      ta.addEventListener("input", () => { DS.manualText = ta.value; });
      ta.addEventListener("blur", check);
      out.append(ta, h("div", { class: "row gap wrap" },
        h("button", { class: "btn primary", onclick: async () => {
          if (!(await check())) return;
          try { DS.result = await api("/api/describe/version", { id: r.id, op: "manual", text: ta.value }, { quiet: true }); }
          catch (e) { errBox.textContent = e.message; setVisible(errBox, true); return; }
          DS.editing = false; DS.manualText = null; dsRender();
        } }, "Готово"),
        h("button", { class: "btn", onclick: () => { DS.editing = false; DS.manualText = null; dsRender(); } }, "Отмена")), errBox);
    } else {
      let html;
      try { html = cur ? jsonHtml(JSON.parse(cur.json), "", 0, new Set(cur.n > 1 ? cur.changed || [] : [])) : esc(dsText()); } catch (e) { html = esc(dsText()); }
      out.append(h("pre", { class: "json-out", tabindex: "0", html }));
      if (cur) out.append(h("div", { class: "row gap wrap" }, h("button", { class: "btn small", onclick: () => { DS.editing = true; DS.manualText = null; dsRender(); } }, "Править весь JSON вручную")));
    }
  } else {
    const obj = JSON.parse(cur.json);
    const list = h("div", { class: "dsrows" });
    for (const k of Object.keys(obj)) list.append(dsRow(k, obj[k], cur, secs));
    out.append(list);
    // --- «Добавить пункт»: невыбранные пункты описываются по исходной картинке
    const missing = ((DS.info || {}).sections || []).filter((x) => !(x.key in obj));
    if (missing.length) {
      DS.addSel = DS.addSel || new Set();
      const det = h("details", { class: "desc-group desc-add", open: DS.addOpen || undefined });
      det.addEventListener("toggle", () => { DS.addOpen = det.open; });
      det.append(h("summary", {}, h("span", { class: "gt" }, "Добавить пункт"), h("span", { class: "muted small" }, ` ещё ${missing.length} — описать по исходному фото`)));
      const chips = h("div", { class: "chips" });
      for (const x of missing) {
        chips.append(h("label", { class: "chip" + (DS.addSel.has(x.key) ? " on" : "") }, h("input", { type: "checkbox", checked: DS.addSel.has(x.key) || undefined,
          onchange: (e) => { e.target.checked ? DS.addSel.add(x.key) : DS.addSel.delete(x.key); dsRender(); } }), h("span", {}, x.title)));
      }
      det.append(chips, h("div", { class: "row gap wrap mt" },
        h("button", { class: "btn primary ds-apply", disabled: (!DS.addSel.size || dsBusy() || !(DS.info || {}).installed) || undefined,
          onclick: async () => { const r2 = await dsStartJob("/api/describe/add", { id: r.id, sections: [...DS.addSel] }, "Добавление пунктов"); if (r2) DS.addSel = new Set(); } },
          DS.addSel.size ? `Описать по фото и добавить (${DS.addSel.size})` : "Отметьте пункты")));
      out.append(det);
    }
  }
  const setPrompt = (v) => { const el = $("#prompt"); el.value = v; F.prompt = v; el.dispatchEvent(new Event("input")); saveUi(); };
  // включена «Камера», а в JSON есть кадр/ракурс/объектив — спросить, чья камера (по умолчанию — панель)
  const CAM_KEYS = ["framing", "camera_angle", "lens"];
  const guard = (fn) => {
    let obj = null; try { obj = JSON.parse(dsText()); } catch (e) { /* не JSON */ }
    const clash = obj && F.camera && F.camera.enabled ? CAM_KEYS.filter((k) => k in obj) : [];
    if (!clash.length) { fn(dsText()); return; }
    const box = h("div", { class: "note warn desc-camq" }, h("div", {}, h("b", {}, "Камера из JSON или из панели?"),
      ` В описании есть пункты о камере (${clash.join(", ")}), а на «Создать» включена панель «Камера».`),
      h("div", { class: "row gap wrap mt" },
        h("button", { class: "btn small primary", onclick: () => { const o = { ...obj }; clash.forEach((k) => delete o[k]); fn(JSON.stringify(o, null, 2)); } }, "Из панели (убрать из JSON)"),
        h("button", { class: "btn small", onclick: () => { F.camera.enabled = false; camChanged(); if (CAM.built) camBuildControls(); fn(dsText()); } }, "Из JSON (выключить панель)")));
    const old = out.querySelector(".desc-camq"); if (old) old.remove();
    out.querySelector(".desc-acts").before(box);
  };
  out.append(h("div", { class: "row gap wrap desc-acts" },
    h("button", { class: "btn primary", onclick: () => guard((t) => { setPrompt(t); closeModal(true); switchTab("create"); toast("Описание вставлено в промпт", "ok"); }) }, "Вставить в промпт"),
    h("button", { class: "btn", onclick: () => guard((t) => { const c = $("#prompt").value.trim(); setPrompt(c ? c + "\n\n" + t : t); closeModal(true); switchTab("create"); toast("Описание добавлено к промпту", "ok"); }) }, "Добавить к промпту"),
    h("button", { class: "btn", onclick: () => copyText(dsText(), "описание (JSON)") }, "Копировать"),
    h("button", { class: "btn", onclick: async () => { try { const s2 = await api("/api/describe/save", { text: dsText(), name: DS.name || "reference", open: true }); toast("Сохранено: " + s2.path, "ok"); } catch (e) { /* */ } } }, "Сохранить .json"),
    h("button", { class: "btn", disabled: dsBusy() || undefined, onclick: dsStart }, "Ещё раз (с фото)")));
}


// ====================== «Улучшить промпт» ======================
// Идея из поля промпта → английский промпт под выбранную модель (2 прохода: написать и проверить), версии.
function enhImageToken() {
  const mode = curMode(); if (!mode) return null;
  for (const [role, tok] of Object.entries(F.files || {})) {
    if (!tok || !/image/.test(role)) continue;
    if ((F.filesMeta[tok] || {}).kind === "video") continue;
    if (modeInputs(mode).some((i) => i.alts.includes(role)) || (mode.reference && (mode.reference.roles || []).includes(role))) return tok;
  }
  return null;
}
function enhCur() { const r = ES.res; return r && r.versions && r.versions.length ? r.versions[r.current] : null; }
function enhBusy() { return !!(S.job && S.job.kind === "enhance" && !["done", "error", "stopped"].includes(S.job.status)); }
async function openEnhance(opts = {}) {
  ES.res = null; ES.jobId = null; ES.editText = ""; ES.handled = null; ES.err = "";
  ES.idea = $("#prompt").value.trim();
  if (opts.jobId) {
    try { ES.res = await api("/api/enhance/result?id=" + encodeURIComponent(opts.jobId), undefined, { quiet: true }); } catch (e) { ES.res = null; }
    if (ES.res) ES.idea = ES.res.idea;
    ES.jobId = opts.jobId;
  } else if (S.job && S.job.kind === "enhance" && !["done", "error", "stopped"].includes(S.job.status)) ES.jobId = S.job.id;
  const mid = ES.res ? ES.res.model_id : F.model, mode = ES.res ? ES.res.mode_id : F.mode;
  try { ES.info = await api(`/api/enhance/info?model_id=${encodeURIComponent(mid || "")}&mode_id=${encodeURIComponent(mode || "")}`); } catch (e) { return; }
  ES.root = h("div", { class: "desc-dlg enh-dlg" });
  enhRender();
  ES.isOpen = true;
  $("#modal").classList.add("wide");
  const p = modal("Улучшить промпт", ES.root, []);
  enhanceLive(S.job);
  await p;
  ES.isOpen = false;
  $("#modal").classList.remove("wide");
}
$("#enhOpen").onclick = () => openEnhance({});

function enhRender() {
  const info = ES.info, body = ES.root; body.innerHTML = "";
  const st = info.style;
  if (!info.installed) {
    const d = info.download || {};
    body.append(h("div", { class: "note warn" },
      h("div", {}, h("b", {}, "Нужна модель «Описание референса (Qwen3.5 VL)»"), " — она же пишет и проверяет промпты. Скачивается один раз."),
      h("div", { class: "row gap wrap mt" }, h("button", { class: "btn primary", onclick: async () => {
        try { await api("/api/models/download_base", { model_id: info.model_id }); toast("Модель скачивается — прогресс в «Моделях»", "ok"); } catch (e) { /* */ }
      } }, `Скачать модель (${fmtGB(d.need_gb)})`))));
  } else if (info.recommend) {
    const r = info.recommend;
    body.append(h("div", { class: "note warn" },
      h("div", {}, "2B путается на длинных промптах — для «Улучшить промпт» лучше 4B" + (r.verdict && r.verdict.level !== "ok" ? ` (на этом компьютере: ${r.verdict.text.toLowerCase()})` : "") + "."),
      h("div", { class: "row gap wrap mt" }, r.downloading ? h("span", { class: "badge" }, "4B скачивается…")
        : h("button", { class: "btn small", onclick: async () => {
          try { await api("/api/models/download", { model_id: info.model_id, variant_id: r.variant_id }); toast("4B скачивается — после загрузки будет использоваться она", "ok"); } catch (e) { /* */ }
        } }, `Скачать 4B (${fmtGB(r.need_gb)})`))));
  }
  if (!st) { body.append(h("div", { class: "note warn" }, "Сначала выберите модель генерации на вкладке «Создать».")); return; }
  body.append(h("div", { class: "muted small" }, `Для модели: ${st.model_name} · стиль: ${st.title}` + (st.negative ? " · с негативным промптом" : "")));
  const ta = h("textarea", { rows: 3, placeholder: "Короткая идея по-русски или по-английски, например: «девушка в красном платье на крыше вечером, ветер»" });
  ta.value = ES.idea;
  ta.addEventListener("input", () => { ES.idea = ta.value; });
  const ideaMic = h("span", {});
  body.append(h("div", { class: "field" }, h("div", { class: "lblrow" }, h("label", {}, "Идея"), ideaMic), ta));
  attachMic(ta, ideaMic);
  const img = !ES.res ? enhImageToken() : null;
  if (img) body.append(h("label", { class: "check" }, h("input", { type: "checkbox", checked: ES.useImage || undefined, onchange: (e) => { ES.useImage = e.target.checked; } }),
    h("img", { class: "enh-thumb", src: "/api/input/" + encodeURIComponent(img), alt: "" }), "Учесть картинку из режима"));
  const est = info.estimate || {};
  body.append(h("div", { class: "row gap wrap desc-run" },
    h("button", { class: "btn primary ds-apply", id: "enhStart", disabled: (!info.installed || enhBusy()) || undefined, onclick: enhStart }, ES.res ? "Улучшить заново" : "Улучшить"),
    h("span", { class: "muted small" }, est.seconds ? `≈ ${fmtDur(est.seconds, false)} (написать + проверить)` : "")));
  ES.live = h("div", { class: "desc-live hidden" });
  ES.out = h("div", { class: "desc-out" });
  body.append(ES.live, ES.out);
  enhRenderResult();
}
async function enhStart() {
  if (!ES.idea.trim()) { toast("Напишите идею", "err"); return; }
  const img = enhImageToken();
  let r;
  try { r = await api("/api/enhance/start", { idea: ES.idea, model_id: F.model, mode_id: F.mode, image: img || "", use_image: !!(img && ES.useImage), camera_on: !!(F.camera && F.camera.enabled) }); } catch (e) { return; }
  ES.res = null;
  if (r && r.queued) { toast(`В очереди: №${r.position}. Начнётся само после текущей работы.`, "ok"); ES.jobId = "queued"; }
  else if (r) ES.jobId = r.id;
  enhRender(); enhanceLive(S.job);
}
async function enhAgain(instruction) {
  let r;
  try { r = await api("/api/enhance/again", { id: ES.res.id, instruction: instruction || "" }); } catch (e) { return; }
  if (r && r.queued) { toast(`В очереди: №${r.position}.`, "ok"); ES.jobId = "queued"; } else if (r) ES.jobId = r.id;
  enhRender(); enhanceLive(S.job);
}
async function enhVersion(op, extra = {}, render = true) {
  try { ES.res = await api("/api/enhance/version", { id: ES.res.id, op, ...extra }); } catch (e) { return; }
  if (render) enhRender();
}
function enhanceLive(job) {
  if (!ES.isOpen || !ES.live) return;
  if (job && job.kind === "enhance" && ES.jobId === "queued" && job.status !== "done") ES.jobId = job.id;
  const mine = job && job.kind === "enhance" && job.id === ES.jobId;
  if (!mine) { setVisible(ES.live, false); return; }
  const live = ES.live;
  if (!["done", "error", "stopped"].includes(job.status)) {
    setVisible(live, true);
    const pct = job.percent != null ? Math.round(job.percent) : null;
    if (!live.firstChild) live.append(h("div", { class: "row between wrap gap" }, h("span", { class: "dph" }), h("button", { class: "btn small", onclick: () => api("/api/stop", {}) }, "Остановить")),
      h("div", { class: "progress" }, h("div", { class: "bar" })), h("pre", { class: "json-out stream" }));
    live.querySelector(".dph").textContent = (job.phase || "Подготовка…") + ` · прошло ${fmtClock(job.elapsed)}` + (job.eta != null ? ` · осталось ${fmtDur(job.eta)}` : "");
    live.querySelector(".progress").classList.toggle("indet", pct == null);
    live.querySelector(".bar").style.width = (pct || 0) + "%";
    const pre = live.querySelector("pre"); const part = (job.extra || {}).partial || "";
    pre.textContent = part; setVisible(pre, !!part); pre.scrollTop = pre.scrollHeight;
    $$(".enh-dlg .ds-apply").forEach((b) => { b.disabled = true; });
    return;
  }
  setVisible(live, false); live.innerHTML = "";
  if (ES.handled === job.id + job.status) return;
  ES.handled = job.id + job.status;
  if (job.status === "done" && (job.extra || {}).result) { ES.res = job.extra.result; ES.editText = ""; enhRender(); }
  else if (job.status === "error") { ES.out.prepend(h("div", { class: "note err" }, job.error || "Не удалось")); $$(".enh-dlg .ds-apply").forEach((b) => { b.disabled = false; }); }
  else $$(".enh-dlg .ds-apply").forEach((b) => { b.disabled = false; });
}
function enhRenderResult() {
  const out = ES.out; out.innerHTML = "";
  const r = ES.res, v = enhCur(); if (!r || !v) return;
  const vs = r.versions;
  out.append(h("div", { class: "row gap wrap desc-vers" },
    h("button", { class: "btn small", disabled: r.current <= 0 || undefined, onclick: () => enhVersion("undo") }, "↶ Отменить"),
    h("button", { class: "btn small", disabled: r.current >= vs.length - 1 || undefined, onclick: () => enhVersion("redo") }, "↷ Вернуть"),
    h("span", { class: "muted small" }, "Версия:"),
    h("select", { "aria-label": "Версия", onchange: (e) => enhVersion("goto", { index: +e.target.value }) },
      vs.map((x, i) => h("option", { value: i, selected: i === r.current || undefined }, `v${x.n} · ${x.label}`)))));
  const ta = h("textarea", { class: "json-out enh-text", spellcheck: "false" });
  ta.value = v.prompt;
  const grow = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight + 4, 700) + "px"; };
  ta.addEventListener("input", grow);
  // ручная правка — новая версия «вручную» без перерисовки (чтобы не «съесть» нажатие кнопки под полем)
  // пока текст переведён на русский (читать/править), новая версия не создаётся — только после «На английский»
  ta.addEventListener("blur", () => { const t = ta.value.trim(); if (t && t !== (enhCur() || {}).prompt && trDetect(t) !== "ru" && trDetect(t) !== "mixed") enhVersion("manual", { text: t }, false); });
  setTimeout(grow, 0);
  const trB = h("button", { type: "button", class: "btn small" }, "На русский"), trA = h("button", { type: "button", class: "btn small hidden" }, "На русский");
  const trU = h("button", { type: "button", class: "btn small hidden" }, "Вернуть английский");
  out.append(h("div", { class: "lblrow" }, h("label", {}, "Промпт (английский) — можно править"),
    h("span", { class: "muted small" }, `${(v.prompt.match(/\S+/g) || []).length} слов · ${r.style.model_name}`)), ta,
    h("div", { class: "row gap wrap trbtns enh-tr" }, trB, trA, trU,
      h("span", { class: "muted small" }, "Переведите, поправьте по-русски и верните — неизменённое останется дословно")));
  trBind(ta, { btn: trB, alt: trA, undo: trU, onDone: () => { grow(); const t = ta.value.trim(); if (trDetect(t) === "en" && t !== (enhCur() || {}).prompt) enhVersion("manual", { text: t }, false); } });
  // --- что проверено
  const list = h("ul", { class: "enh-checks" });
  if (v.check_parsed === false) list.append(h("li", { class: "warn" }, "Проверка моделью не удалась — показан черновик без исправлений"));
  else if (v.fixed) list.append(h("li", { class: "warn" }, "Проверка нашла недочёты и исправила промпт:"));
  for (const i of v.issues || []) list.append(h("li", { class: "warn sub" }, i));
  if (v.check_parsed !== false && v.label !== "вручную") list.append(h("li", { class: "ok" }, ((v.issues || []).length ? "Рецензент проверил: " : "Рецензент: замечаний нет. Проверено: ") + (r.checks || []).join(", ")));
  for (const c of v.local || []) list.append(h("li", { class: c.ok ? "ok" : "warn" }, c.title));
  out.append(h("div", { class: "field" }, h("label", {}, "Что проверено"), list));
  // --- негатив
  if (v.negative) out.append(h("div", { class: "field" }, h("label", {}, "Предложение для негативного промпта"),
    h("div", { class: "enh-neg" }, h("code", {}, v.negative),
      h("button", { class: "btn small", onclick: () => { const el = $("#negative"); el.value = v.negative; F.negative = v.negative; el.dispatchEvent(new Event("input")); $("#negWrap").open = true; saveUi(); toast("Негативный промпт заменён", "ok"); } }, "В негатив"))));
  // --- правка словами
  const ed = h("textarea", { rows: 2, placeholder: "Изменить словами: «сделай ночь и дождь», «крупнее план», «добавь контровой свет»" });
  ed.value = ES.editText || "";
  ed.addEventListener("input", () => { ES.editText = ed.value; });
  ed.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); e.stopPropagation(); if (ES.editText.trim()) enhAgain(ES.editText); } });
  const edMic = h("span", {});
  out.append(h("div", { class: "field desc-edit" }, h("div", { class: "lblrow" }, h("label", {}, "Изменить словами"), edMic), ed,
    h("div", { class: "row gap wrap desc-run" },
      h("button", { class: "btn primary ds-apply", disabled: (!ES.info.installed || enhBusy()) || undefined, onclick: () => { if (ES.editText.trim()) enhAgain(ES.editText); else toast("Напишите, что изменить", "err"); }, title: "Ctrl+Enter" }, "Применить"))));
  attachMic(ed, edMic);
  const setPrompt = (t) => { const el = $("#prompt"); el.value = t; F.prompt = t; el.dispatchEvent(new Event("input")); saveUi(); };
  const txt = () => ta.value.trim() || v.prompt;
  out.append(h("div", { class: "row gap wrap desc-acts" },
    h("button", { class: "btn primary", onclick: () => { setPrompt(txt()); closeModal(true); switchTab("create"); toast("Промпт заменён", "ok"); } }, "Заменить промпт"),
    h("button", { class: "btn", onclick: () => { const c = $("#prompt").value.trim(); setPrompt(c ? c + "\n\n" + txt() : txt()); closeModal(true); switchTab("create"); toast("Добавлено к промпту", "ok"); } }, "Добавить к промпту"),
    h("button", { class: "btn", onclick: () => copyText(txt(), "промпт") }, "Копировать"),
    h("button", { class: "btn ds-apply", disabled: enhBusy() || undefined, onclick: () => enhAgain("") }, "Ещё вариант")));
}


// ====================== «Камера» ======================
// 3D-выбор камеры: в поле промпта остаётся только описание, текст о кадре сервер добавит при отправке.
// Хранится только текущая камера (F.camera) — пробные положения не накапливаются.
const CAM = { info: null, view: null, desc: null, built: false, refs: {}, peek: false, descSeq: 0 };
function camAspect() { return (F.width && F.height) ? F.width / F.height : 1.5; }
function camIsVideo() { const m = curModel(), md = curMode(); return !!(m && m.kind === "video" && md && md.is_video && !F.photo); }
function camLocked() { return !!(CAM.desc && CAM.desc.target && CAM.desc.target.image_conditioned); }
async function camInit() {
  try { CAM.info = await api("/api/camera/info", undefined, { quiet: true }); } catch (e) { return; }
  if (!F.camera || typeof F.camera !== "object") F.camera = { ...CAM.info.default };
  camDescribe();
  $("#camWrap").addEventListener("toggle", () => { if ($("#camWrap").open) camBuild(); });
}
const camDescribe = debounce(async () => {
  if (!CAM.info) return;
  const seq = ++CAM.descSeq;
  let d;
  try { d = await api("/api/camera/describe", { camera: F.camera, model_id: F.model, mode_id: F.mode, width: F.width, height: F.height }, { quiet: true }); } catch (e) { return; }
  if (seq !== CAM.descSeq) return;
  CAM.desc = d;
  camRenderCaption();
  if (CAM.built) camRenderDyn();
}, 120);
function camChanged(save = true) { camDescribe(); if (save) saveUi(); }
function camRenderCaption() {
  const cap = $("#camCaption"), on = F.camera && F.camera.enabled, d = CAM.desc;
  $("#camSum").textContent = on && d ? "· " + d.caption : on ? "" : "· выключена";
  cap.innerHTML = "";
  setVisible(cap, !!(on && d));
  if (!on || !d) return;
  cap.append(h("span", { class: "cam-cap-t" }, "Камера: " + (d.caption || "только движение")),
    h("button", { type: "button", class: "btn small", onclick: () => { F.camera.enabled = false; camChanged(); if (CAM.built) camBuildControls(); } }, "Выкл"),
    h("button", { type: "button", class: "btn small", onclick: () => { CAM.peek = !CAM.peek; camRenderCaption(); } }, CAM.peek ? "Скрыть текст" : "Показать текст"));
  if (CAM.peek) {
    const fin = h("code", {}, "…");
    cap.append(h("div", { class: "cam-peek" }, h("div", { class: "muted small" }, "Будет добавлено к промпту при отправке:"), h("code", {}, d.clause || "—"),
      h("div", { class: "muted small" }, "Модель получит целиком (метки примеров заменены):"), fin));
    fetchFinalPrompt().then((r) => { fin.textContent = r.prompt || "—"; }).catch(() => { fin.textContent = "—"; });
  }
}
function camBuild() {
  if (CAM.built || !CAM.info) return;
  if (!window.GSCam3D) { window.addEventListener("gscam3d-ready", camBuild, { once: true }); return; }
  const box = $("#camPanel"); box.innerHTML = "";
  CAM.refs.orbit = h("div", { class: "cam-view", title: "Тяните — облёт; колесо или щипок — расстояние; правая кнопка, Shift или два пальца вверх-вниз — высота" });
  CAM.refs.pipCap = h("div", { class: "cam-pip-cap" });
  CAM.refs.pip = h("div", { class: "cam-pip" }, h("div", { class: "cam-thirds" }), CAM.refs.pipCap);
  CAM.refs.controls = h("div", { class: "cam-controls" });
  box.append(h("div", { class: "cam-views" }, CAM.refs.orbit,
    h("div", { class: "cam-pip-wrap" }, h("div", { class: "muted small" }, "Что видит камера"), CAM.refs.pip)),
    h("div", { class: "cam-legend muted small" }, h("span", { class: "lg-item" }, h("span", { class: "lg-arrow" }), "куда смотрит объект"),
      h("span", { class: "lg-item" }, h("span", { class: "lg-cone" }), "что попадает в кадр (от камеры)")),
    CAM.refs.controls);
  try {
    CAM.view = window.GSCam3D.create({ orbitEl: CAM.refs.orbit, pipEl: CAM.refs.pip, subjects: CAM.info.subjects,
      onChange: (st) => { Object.assign(F.camera, { az: st.az, el: st.el, dist: st.dist, focal: st.focal, roll: st.roll }); camSyncSliders(); camChanged(); } });
  } catch (e) {
    box.innerHTML = ""; box.append(h("div", { class: "note warn" }, "3D-просмотр недоступен на этом компьютере (WebGL выключен). Камеру можно задать кнопками и ползунками ниже."));
    box.append(CAM.refs.controls); CAM.view = null;
  }
  CAM.built = true;
  if (CAM.view) { CAM.view.setAspect(camAspect()); CAM.view.setState(F.camera); }
  camBuildControls();
}
function camSet(patch, animate) {
  Object.assign(F.camera, patch);
  if (CAM.view) { if (animate) CAM.view.animateTo({ ...F.camera }); else CAM.view.setState(F.camera); }
  camSyncSliders(); camChanged();
}
async function camPreset(kind, value) {
  let st;
  try { st = await api("/api/camera/preset", { camera: F.camera, kind, value, model_id: F.model, mode_id: F.mode, width: F.width, height: F.height }); } catch (e) { return; }
  const keep = { enabled: F.camera.enabled, move: F.camera.move, start: F.camera.start, end: F.camera.end };
  Object.assign(F.camera, st, keep);   // тот же объект: обработчики панели держат ссылку на него
  if (CAM.view) CAM.view.animateTo({ ...F.camera });
  camSyncSliders(); camChanged();
}
const CAM_SLIDERS = [
  ["az", "Азимут (сторона)", -180, 180, 1, (v) => `${Math.round(v)}°`],
  ["el", "Угол (подъём камеры)", -89, 89, 1, (v) => `${Math.round(v)}°`],
  ["height", "Высота камеры", 0, 30, 0.01, (v) => `${v.toFixed(2)} м`],
  ["dist", "Расстояние", 0.2, 80, 0.01, (v) => `${v < 10 ? v.toFixed(2) : v.toFixed(1)} м`],
  ["focal", "Фокусное расстояние", 14, 200, 1, (v) => `${Math.round(v)} мм`],
  ["roll", "Голландский угол (наклон)", -45, 45, 1, (v) => `${Math.round(v)}°`],
];
function camTargetY() { const sub = CAM.info.subjects[F.camera.subject]; return (sub && sub.targets[F.camera.target]) || 0.9; }
function camHeight() { return camTargetY() + F.camera.dist * Math.sin(F.camera.el * Math.PI / 180); }
function camSyncSliders() {
  for (const [k, , , , , fmt] of CAM_SLIDERS) {
    const r = CAM.refs["s_" + k]; if (!r) continue;
    let v = k === "height" ? camHeight() : F.camera[k];
    if (k === "dist") r.input.value = Math.log(Math.max(0.2, v)); else r.input.value = v;
    r.val.textContent = fmt(v);
  }
}
function camChip(label, on, onclick, title) { return h("button", { type: "button", class: "chipbtn" + (on ? " on" : ""), onclick, title }, label); }
function camBuildControls() {
  const c = CAM.refs.controls; if (!c) return;
  c.innerHTML = "";
  const info = CAM.info, cam = F.camera, video = camIsVideo(), locked = camLocked();
  c.append(h("div", { class: "row gap wrap" },
    h("label", { class: "check" }, h("input", { type: "checkbox", id: "camEnabled", checked: cam.enabled || undefined, onchange: (e) => { cam.enabled = e.target.checked; camChanged(); } }), "Учитывать камеру"),
    h("span", { class: "muted small" }, "Текст о кадре добавится к промпту только при отправке")));
  if (locked) c.append(h("div", { class: "note" }, "В этом режиме кадр задаёт картинка (стартовый кадр / пример): крупность и ракурс не меняются, учитывается только движение камеры."));
  const fixed = h("div", { class: "cam-fixed" + (locked ? " cam-locked" : "") });
  fixed.append(h("div", { class: "cam-group" }, h("div", { class: "cam-gt" }, "Что в кадре"), h("div", { class: "chips-row" },
    Object.entries(info.subjects).map(([k, v]) => camChip(v.title, cam.subject === k, () => {
      const t = Object.keys(info.subjects[k].targets).includes(cam.target) ? cam.target : "center";
      cam.subject = k; cam.target = t; if (CAM.view) CAM.view.setState(cam); camBuildControls(); camChanged();
    })))));
  const groups = [["Крупность", "shot", info.shots], ["Ракурс", "angle", info.angles], ["Сторона", "side", info.sides.filter((x) => x[0] !== "ots" || cam.subject === "two")],
    ["Объектив", "lens", info.lenses.map((l) => [String(l), l + " мм"])]];
  for (const [title, kind, list] of groups) {
    fixed.append(h("div", { class: "cam-group" }, h("div", { class: "cam-gt" }, title), h("div", { class: "chips-row" },
      list.map(([id, t]) => camChip(t, false, () => camPreset(kind, id))))));
  }
  const sl = h("div", { class: "cam-sliders" });
  for (const [k, label, min, max, step, fmt] of CAM_SLIDERS) {
    const isLog = k === "dist";
    const input = h("input", { type: "range", min: isLog ? Math.log(min) : min, max: isLog ? Math.log(max) : max, step: isLog ? 0.01 : step });
    const val = h("span", { class: "cam-val" });
    input.addEventListener("input", () => {
      let v = isLog ? Math.exp(+input.value) : +input.value;
      if (k === "height") {
        const ty = camTargetY(), el0 = cam.el * Math.PI / 180, horiz = Math.max(0.05, cam.dist * Math.cos(el0)), hh = Math.max(0.02, v) - ty;
        cam.dist = Math.hypot(horiz, hh); cam.el = Math.atan2(hh, horiz) * 180 / Math.PI;
      } else cam[k] = v;
      if (CAM.view) CAM.view.setState(cam);
      camSyncSliders(); camChanged();
    });
    CAM.refs["s_" + k] = { input, val };
    sl.append(h("label", { class: "cam-slider" }, h("span", { class: "cam-sl-t" }, label, val), input));
  }
  const tsel = h("select", { onchange: (e) => camSet({ target: e.target.value }) },
    Object.keys(info.subjects[cam.subject].targets).map((t) => h("option", { value: t, selected: cam.target === t || undefined }, info.target_titles[t] || t)));
  const asel = h("select", { onchange: (e) => camSet({ aperture: e.target.value ? +e.target.value : null }) },
    [["", "не указывать"], ["1.4", "f/1.4"], ["2", "f/2"], ["2.8", "f/2.8"], ["4", "f/4"], ["5.6", "f/5.6"], ["8", "f/8"], ["11", "f/11"]]
      .map(([v, t]) => h("option", { value: v, selected: String(cam.aperture || "") === v || undefined }, t)));
  sl.append(h("label", { class: "cam-slider" }, h("span", { class: "cam-sl-t" }, "Точка наводки"), tsel),
    h("label", { class: "cam-slider" }, h("span", { class: "cam-sl-t" }, "Диафрагма (глубина резкости)"), asel));
  fixed.append(sl);
  c.append(fixed);
  if (video) {
    const mv = cam.move || (cam.move = { type: "static", amount: 0.5 });
    const amount = h("input", { type: "range", min: 0.05, max: 1, step: 0.05, value: mv.amount, oninput: (e) => { mv.amount = +e.target.value; amountVal.textContent = Math.round(mv.amount * 100) + "%"; camChanged(); } });
    const amountVal = h("span", { class: "cam-val" }, Math.round(mv.amount * 100) + "%");
    c.append(h("div", { class: "cam-group cam-video" }, h("div", { class: "cam-gt" }, "Движение камеры (видео)"),
      h("div", { class: "chips-row" }, info.moves.map(([id, t]) => camChip(t, mv.type === id, () => { mv.type = id; if (id !== "custom") cam.end = null; camBuildControls(); camChanged(); }))),
      h("label", { class: "cam-slider" }, h("span", { class: "cam-sl-t" }, "Сила движения", amountVal), amount),
      h("div", { class: "row gap wrap" },
        h("button", { type: "button", class: "btn small", title: "Текущее положение камеры — начало кадра", onclick: () => { cam.start = { az: cam.az, el: cam.el, dist: cam.dist, focal: cam.focal, roll: cam.roll, target: cam.target }; toast("Начало запомнено", "ok"); camChanged(); } }, "Задать начало"),
        h("button", { type: "button", class: "btn small", title: "Текущее положение — конец кадра; камера вернётся к началу", onclick: () => {
          cam.end = { az: cam.az, el: cam.el, dist: cam.dist, focal: cam.focal, roll: cam.roll, target: cam.target };
          mv.type = "custom"; const st = cam.start || cam.end; Object.assign(cam, { az: st.az, el: st.el, dist: st.dist, focal: st.focal, roll: st.roll });
          if (CAM.view) CAM.view.animateTo({ ...cam }); camBuildControls(); camChanged();
        } }, "Задать конец"),
        h("button", { type: "button", class: "btn small primary", id: "camPlay", onclick: camPlay }, "▶ Проиграть"))));
  }
  c.append(h("div", { class: "row gap wrap mt" },
    h("button", { type: "button", class: "btn small", onclick: () => { const en = cam.enabled; for (const k of Object.keys(cam)) delete cam[k]; Object.assign(cam, { ...info.default, enabled: en }); if (CAM.view) CAM.view.animateTo({ ...F.camera }); camBuildControls(); camChanged(); } }, "Сбросить"),
    h("button", { type: "button", class: "btn small", onclick: () => {
      const it = (S.history || []).find((x) => x.params && x.params.camera);
      if (!it) { toast("В последних работах камера не задавалась", "err"); return; }
      for (const k of Object.keys(cam)) delete cam[k]; Object.assign(cam, { ...it.params.camera, enabled: true });
      if (CAM.view) CAM.view.animateTo({ ...F.camera }); camBuildControls(); camChanged();
    } }, "Как на последней генерации"),
    h("button", { type: "button", class: "btn small", title: "Камера текущего шота из вкладки «Сцена» (тот же движок и те же слова): положение относительно героя, объектив, завал, движение", onclick: camFromScene }, "Из «Сцены»: текущий шот")));
  camSyncSliders();
  camRenderDyn();
}
function camRenderDyn() {
  const d = CAM.desc; if (!d || !CAM.refs.pipCap) return;
  CAM.refs.pipCap.textContent = d.caption || "";
  if (CAM.view) CAM.view.setAspect(camAspect());
  const locked = camLocked(), fx = CAM.refs.controls && CAM.refs.controls.querySelector(".cam-fixed");
  if (fx) fx.classList.toggle("cam-locked", locked);
}
function camPlay() {
  if (!CAM.view || !CAM.desc) return;
  const cam = F.camera, mv = cam.move || {}, secs = Math.max(1, +F.seconds || 3);
  const start = { az: cam.az, el: cam.el, dist: cam.dist, focal: cam.focal, roll: cam.roll };
  const done = () => { CAM.view.setState(cam); };
  if (["pan_left", "pan_right", "tilt_up", "tilt_down", "truck_left", "truck_right"].includes(mv.type)) CAM.view.panPreview(mv.type, mv.amount, secs, done);
  else CAM.view.playMove(start, CAM.desc.end_pose || start, secs, done, mv.type === "handheld");
}
// режим/модель/размер меняются — подпись и блок видео пересчитываются
function camOnFormChange() {
  if (!CAM.info) return;
  camDescribe();
  if (CAM.built) { const v = camIsVideo(); if (v !== CAM.lastVideo) { CAM.lastVideo = v; camBuildControls(); } if (CAM.view) CAM.view.setAspect(camAspect()); }
}
camInit();


// ====================== «Голосовой ввод» ======================
// Запись в странице (getUserMedia → PCM → WAV 16 кГц моно) → /api/voice/transcribe (Whisper на процессоре) →
// вставка у курсора через execCommand("insertText") — работает Ctrl+Z, поле не заменяется. Web Speech API не нужен.
const VOICE = { st: null, active: null };
async function voiceLoadStatus() { try { VOICE.st = await api("/api/voice/status", undefined, { quiet: true }); } catch (e) { /* */ } return VOICE.st; }
function micErrorText(e) {
  const n = (e && e.name) || "";
  if (n === "NotAllowedError" || n === "SecurityError") return "Нет доступа к микрофону. Windows: Параметры → Конфиденциальность и защита → Микрофон → включите «Доступ к микрофону» и «Разрешить классическим приложениям доступ к микрофону», затем нажмите кнопку ещё раз.";
  if (n === "NotFoundError" || n === "OverconstrainedError") return "Микрофон не найден. Подключите микрофон или гарнитуру и проверьте, что он выбран в Windows: Параметры → Система → Звук → Ввод.";
  if (n === "NotReadableError") return "Микрофон занят другой программой (например, Zoom или OBS). Закройте её и попробуйте снова.";
  return "Микрофон недоступен: " + ((e && e.message) || n || "неизвестная ошибка");
}
function encodeWav16k(chunks, sr) {
  let n = 0; for (const c of chunks) n += c.length;
  const all = new Float32Array(n); let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
  const ratio = sr / 16000, m = Math.floor(n / ratio), pcm = new Int16Array(m);
  for (let i = 0; i < m; i++) {   // усреднение по окну — простой фильтр от наложения частот
    const a = Math.floor(i * ratio), b = Math.min(n, Math.floor((i + 1) * ratio)); let sum = 0;
    for (let j = a; j < b; j++) sum += all[j];
    const v = Math.max(-1, Math.min(1, sum / Math.max(1, b - a))); pcm[i] = v < 0 ? v * 32768 : v * 32767;
  }
  const buf = new ArrayBuffer(44 + pcm.length * 2), dv = new DataView(buf);
  const w = (p, str) => { for (let i = 0; i < str.length; i++) dv.setUint8(p + i, str.charCodeAt(i)); };
  w(0, "RIFF"); dv.setUint32(4, 36 + pcm.length * 2, true); w(8, "WAVE"); w(12, "fmt "); dv.setUint32(16, 16, true);
  dv.setUint16(20, 1, true); dv.setUint16(22, 1, true); dv.setUint32(24, 16000, true); dv.setUint32(28, 32000, true);
  dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); w(36, "data"); dv.setUint32(40, pcm.length * 2, true);
  new Int16Array(buf, 44).set(pcm);
  return new Blob([buf], { type: "audio/wav" });
}
function insertAtCursor(field, text, sel) {
  field.focus();
  if (sel && typeof field.setSelectionRange === "function") { try { field.setSelectionRange(sel[0], sel[1]); } catch (e) { /* */ } }
  const before = field.value.slice(0, field.selectionStart || 0);
  const pre = before && !/\s$/.test(before) ? " " : "";
  const after = field.value.slice(field.selectionEnd || 0);
  if (after && !/^[\s.,;:!?)]/.test(after)) text += " ";
  if (!document.execCommand("insertText", false, pre + text)) {   // запасной путь (без истории Ctrl+Z)
    const s0 = field.selectionStart, s1 = field.selectionEnd;
    field.value = field.value.slice(0, s0) + pre + text + field.value.slice(s1);
    field.setSelectionRange(s0 + pre.length + text.length, s0 + pre.length + text.length);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
}
function micButton(field) {
  const lvl = h("span", { class: "mic-lvl" }, h("i", {}));
  const label = h("span", { class: "mic-t" }, "🎤 Голос");
  const note = h("div", { class: "note small mic-note hidden" });
  const btn = h("button", { type: "button", class: "btn small mic", title: "Голосовой ввод: нажмите и говорите; ещё раз — стоп, Esc — отмена" }, label, lvl);
  btn._note = note;
  btn.addEventListener("click", () => (VOICE.active && VOICE.active.btn === btn ? VOICE.active.stop() : micStart(btn, field, label, lvl, note)));
  return btn;
}
async function micStart(btn, field, label, lvl, note) {
  if (VOICE.active) VOICE.active.cancel();
  setVisible(note, false);
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { note.textContent = micErrorText({ name: "NotFoundError" }); setVisible(note, true); return; }
  const st = VOICE.st || await voiceLoadStatus() || { settings: { auto_stop: 2, language: "auto" } };
  const sel = [field.selectionStart ?? field.value.length, field.selectionEnd ?? field.value.length];
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); }
  catch (e) { note.textContent = micErrorText(e); setVisible(note, true); return; }
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const src = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks = []; const t0 = performance.now(); let heard = false, quietSince = null, done = false;
  const autoStop = Number(st.settings && st.settings.auto_stop) || 0;
  proc.onaudioprocess = (ev) => {
    const d = ev.inputBuffer.getChannelData(0); chunks.push(new Float32Array(d));
    let s = 0; for (let i = 0; i < d.length; i++) s += d[i] * d[i];
    const rms = Math.sqrt(s / d.length), now = performance.now();
    lvl.firstChild.style.width = Math.min(100, Math.round(rms * 400)) + "%";
    if (rms > 0.02) { heard = true; quietSince = null; } else if (heard && quietSince === null) quietSince = now;
    label.textContent = "■ " + fmtClock((now - t0) / 1000);
    if (autoStop > 0 && heard && quietSince !== null && now - quietSince > autoStop * 1000) finish(true);
    if (now - t0 > 5 * 60 * 1000) finish(true);
  };
  src.connect(proc); proc.connect(ctx.destination);
  btn.classList.add("rec");
  const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(false); } };
  document.addEventListener("keydown", onKey, true);
  const cleanup = () => {
    document.removeEventListener("keydown", onKey, true);
    try { proc.disconnect(); src.disconnect(); } catch (e) { /* */ }
    stream.getTracks().forEach((t) => t.stop()); ctx.close();
    btn.classList.remove("rec"); lvl.firstChild.style.width = "0";
    VOICE.active = null;
  };
  async function finish(send) {
    if (done) return; done = true;
    const sr = ctx.sampleRate; cleanup();
    if (!send || !chunks.length) { label.textContent = "🎤 Голос"; return; }
    btn.classList.add("busy"); btn.disabled = true; label.textContent = "Распознаю…";
    const poll = setInterval(async () => {   // первая запись: скачивание модели с прогрессом
      const s2 = await voiceLoadStatus();
      if (s2 && s2.status === "downloading") { note.textContent = `Голосовой ввод: скачивание модели ${Math.round((s2.done || 0) / 1e6)} из ${s2.size_mb} МБ (один раз)…`; setVisible(note, true); }
      else if (s2 && s2.status === "loading") { note.textContent = "Голосовой ввод: загрузка модели…"; setVisible(note, true); }
    }, 1000);
    try {
      const r = await fetch("/api/voice/transcribe?lang=" + encodeURIComponent((st.settings && st.settings.language) || "auto"), { method: "POST", body: encodeWav16k(chunks, sr), headers: { "Content-Type": "audio/wav" } });
      const j = await r.json();
      if (!j.ok) throw new Error(j.error || "ошибка");
      const text = (j.data.text || "").trim();
      setVisible(note, false);
      if (text) insertAtCursor(field, text, sel); else { note.textContent = "Ничего не расслышал — попробуйте ещё раз ближе к микрофону."; setVisible(note, true); }
    } catch (e) { note.textContent = "Голосовой ввод: " + e.message; setVisible(note, true); }
    finally { clearInterval(poll); btn.classList.remove("busy"); btn.disabled = false; label.textContent = "🎤 Голос"; }
  }
  VOICE.active = { btn, stop: () => finish(true), cancel: () => finish(false) };
}
function attachMic(field, slot) {
  if (!field || !slot) return null;
  const b = micButton(field);
  slot.append(b);
  const host = field.parentElement; if (host && !host.querySelector(":scope > .mic-note")) field.after(b._note); else if (host) host.append(b._note);
  return b;
}
attachMic($("#prompt"), $("#micPromptSlot"));
attachMic($("#negative"), $("#micNegSlot"));
async function renderVoiceSettings() {
  const box = $("#voiceSettings"); if (!box) return;
  const st = await voiceLoadStatus(); if (!st) return;
  const s = st.settings, save = async (patch) => { VOICE.st = await api("/api/voice/settings", patch); renderVoiceSettings(); };
  const sel = (opts, val, key, conv = (x) => x) => h("select", { onchange: (e) => save({ [key]: conv(e.target.value) }) },
    opts.map(([v, t]) => h("option", { value: v, selected: String(val) === String(v) || undefined }, t)));
  box.innerHTML = "";
  box.append(h("div", { class: "kv" },
    h("div", {}, "Модель"), sel([["auto", `Авто (сейчас: ${st.model_title})`], ...Object.entries(st.models)], s.model, "model"),
    h("div", {}, "Язык"), sel(Object.entries(st.langs), s.language, "language"),
    h("div", {}, "Автостоп после тишины"), sel([["0", "выключен (только кнопкой)"], ["1", "1 с"], ["2", "2 с"], ["3", "3 с"], ["5", "5 с"]], s.auto_stop, "auto_stop", Number),
    h("div", {}, "Выгружать модель из памяти"), sel([["5", "через 5 мин без использования"], ["15", "через 15 мин"], ["60", "через час"], ["0", "никогда"]], s.unload_min, "unload_min", Number),
    h("div", {}, "Состояние"), h("div", {}, (st.installed ? "модель скачана" : `скачается при первой записи (${st.size_mb} МБ)`) + (st.loaded ? " · загружена в память" : ""))));
  if (st.loaded) box.append(h("div", { class: "row gap wrap mt" }, h("button", { class: "btn small", onclick: async () => { await api("/api/voice/unload", {}); renderVoiceSettings(); } }, "Выгрузить сейчас")));
}


// ====================== метки примеров «@image1» в промпте ======================
// Добавили картинку-пример — в промпт (у курсора или в конец) вставляется «@imageN» по номеру слота. Метки подсвечены
// (подложка за прозрачным textarea — родные Ctrl+Z, IME, голос, перевод работают как раньше), удаляются целиком,
// «@» открывает список примеров. При отправке сервер заменяет метки на формат модели (catalog ref_tag).
const TAG_RE = /@image(\d{1,2})\b/gi;
const TAGS = { sel: null, pick: null, tip: null };
function tagSlots(mode) {
  mode = mode || (typeof curMode === "function" ? curMode() : null);
  if (!mode) return [];
  const ref = mode.reference;
  const list = ref && ref.kind === "images" ? ref.roles.map((r) => [r])
    : modeInputs(mode).map((i) => i.alts);
  return list.map((roles, i) => { const role = roles.find((r) => F.files[r]); return { n: i + 1, roles, role, token: role ? F.files[role] : null }; });
}
function tagRanges(text) { const out = []; let m; TAG_RE.lastIndex = 0; while ((m = TAG_RE.exec(text))) out.push([m.index, m.index + m[0].length, +m[1]]); return out; }
function tagEsc(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
// текст поля без прокрутки страницы и с историей Ctrl+Z
function tagSetText(ta, text, caret) {
  const y = window.scrollY, ctl = $("#controls"), cy = ctl ? ctl.scrollTop : 0;
  ta.focus({ preventScroll: true }); ta.select();
  let done = false;
  try { done = document.execCommand("insertText", false, text); } catch (e) { done = false; }
  if (!done || ta.value !== text) ta.value = text;
  if (caret != null) ta.setSelectionRange(caret, caret);
  ta.dispatchEvent(new Event("input", { bubbles: true }));
  window.scrollTo(window.scrollX, y); if (ctl) ctl.scrollTop = cy;
}
function tagInsertAt(ta, text, sel) {
  const y = window.scrollY, ctl = $("#controls"), cy = ctl ? ctl.scrollTop : 0;
  ta.focus({ preventScroll: true });
  const [s0, s1] = sel || [ta.value.length, ta.value.length];
  ta.setSelectionRange(s0, s1);
  const before = ta.value.slice(0, s0), after = ta.value.slice(s1);
  let t = (before && !/\s$/.test(before) ? " " : "") + text;
  if (after && !/^[\s.,;:!?)]/.test(after)) t += " ";
  if (!document.execCommand("insertText", false, t)) {
    ta.value = before + t + after; ta.setSelectionRange(s0 + t.length, s0 + t.length);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  }
  TAGS.sel = [ta.selectionStart, ta.selectionEnd];
  window.scrollTo(window.scrollX, y); if (ctl) ctl.scrollTop = cy;
}
// вызвать после того, как пример положили в слот роли role (загрузка, бросок, «В референс ▸»)
function tagOnAdd(role) {
  const mode = curMode(); if (!mode || !mode.reference) return;
  const s = tagSlots(mode).find((x) => x.roles.includes(role)); if (!s) return;
  const ta = $("#prompt");
  if (tagRanges(ta.value).some((r) => r[2] === s.n)) return;      // метка уже есть
  tagInsertAt(ta, "@image" + s.n, TAGS.sel);
  toast(`В промпт добавлена метка @image${s.n} — так модель поймёт, о какой картинке речь`, "ok");
}
function tagRenumberText(text, map) {
  const out = text.replace(TAG_RE, (m, n) => (+n in map ? (map[+n] == null ? "\u0000" : "@image" + map[+n]) : m));
  return out.replace(/[ \t]*\(\s*\u0000\s*\)/g, "").replace(/(^|\n)[ \t]*\u0000[ \t]*(?:[,;][ \t]*)?/g, "$1").replace(/[ \t]*\u0000[ \t]*(?=[,.;:!?)]|$|\n)/g, "")
    .replace(/(^|\n|\()[ \t]*\u0000[ \t]*/g, "$1").replace(/[ \t]*\u0000[ \t]*/g, " ");
}
// слоты поменялись (убрали/переставили примеры): map {старый номер: новый | null}
async function tagRenumber(map) {
  const ta = $("#prompt"), text = ta.value;
  const gone = Object.entries(map).filter(([, v]) => v == null).map(([k]) => +k);
  const goneCount = tagRanges(text).filter((r) => gone.includes(r[2])).length;
  if (goneCount > 1 && !(await confirmDlg(`В промпте ${goneCount} упоминания убранного примера (${gone.map((n) => "@image" + n).join(", ")}). Убрать их из промпта? Остальные метки перенумеруются.`, "Убрать"))) {
    const keep = { ...map }; gone.forEach((n) => delete keep[n]);
    map = keep;
  }
  const next = tagRenumberText(text, map);
  if (next !== text) { tagSetText(ta, next); F.prompt = next; saveUi(); }
}
function tagMapRemove(n, total) { const m = { [n]: null }; for (let k = n + 1; k <= total; k++) m[k] = k - 1; return m; }

// --- подсветка: подложка за textarea
function tagOverlay(ta) {
  const wrap = h("div", { class: "tagwrap" });
  ta.parentNode.insertBefore(wrap, ta);
  const back = h("div", { class: "tag-back", "aria-hidden": "true" });
  wrap.append(back, ta);
  ta.classList.add("tag-ta");
  const sync = () => {
    const slots = tagSlots();
    const text = ta.value;
    let html = "", pos = 0;
    for (const [a, b, n] of tagRanges(text)) {
      const s = slots[n - 1];
      html += tagEsc(text.slice(pos, a)) + `<mark class="${s && s.token ? "" : "miss"}" data-n="${n}">${tagEsc(text.slice(a, b))}</mark>`;
      pos = b;
    }
    back.innerHTML = html + tagEsc(text.slice(pos)) + "\n";
    back.style.height = ta.offsetHeight + "px";
    back.scrollTop = ta.scrollTop;
  };
  ta._tagSync = sync;
  ta.addEventListener("input", sync);
  ta.addEventListener("scroll", () => { back.scrollTop = ta.scrollTop; });
  new ResizeObserver(sync).observe(ta);
  const remember = () => { TAGS.sel = [ta.selectionStart, ta.selectionEnd]; };
  for (const ev of ["keyup", "click", "select", "blur", "input"]) ta.addEventListener(ev, remember);
  // метка удаляется целиком
  ta.addEventListener("keydown", (e) => {
    if (TAGS.pick && tagPickKey(e)) return;
    if ((e.key !== "Backspace" && e.key !== "Delete") || ta.selectionStart !== ta.selectionEnd) return;
    const p = ta.selectionStart;
    const r = tagRanges(ta.value).find(([a, b]) => (e.key === "Backspace" ? p > a && p <= b : p >= a && p < b));
    if (r) ta.setSelectionRange(r[0], r[1]);   // дальше — обычное удаление выделения (с историей Ctrl+Z)
  });
  // наведение на метку — миниатюра примера
  ta.addEventListener("mousemove", (e) => {
    // подложка не ловит мышь (pointer-events: none) — ищем метку по координатам её прямоугольников
    const mk = [...back.querySelectorAll("mark")].find((x) => [...x.getClientRects()].some((r) => e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom));
    tagTip(mk ? +mk.dataset.n : 0, e.clientX, e.clientY);
  });
  ta.addEventListener("mouseleave", () => tagTip(0));
  // «@» — список примеров
  ta.addEventListener("input", (e) => {
    if (e.inputType === "insertText" && e.data === "@") tagPickOpen(ta, back);
    else if (TAGS.pick) tagPickClose();
  });
  ta.addEventListener("blur", () => setTimeout(() => { if (TAGS.pick && !TAGS.pick.el.contains(document.activeElement)) tagPickClose(); }, 150));
  sync();
  return sync;
}
function tagTip(n, x, y) {
  if (!TAGS.tip) { TAGS.tip = h("div", { class: "tag-tip hidden" }); document.body.append(TAGS.tip); }
  const t = TAGS.tip;
  const s = n ? tagSlots()[n - 1] : null;
  if (!n) { t.classList.add("hidden"); t.dataset.n = ""; return; }
  if (t.dataset.n !== String(n)) {
    t.innerHTML = ""; t.dataset.n = String(n);
    if (s && s.token) t.append(mediaThumb(s.token));
    t.append(h("div", { class: "small" }, s && s.token ? `@image${n} · ${(F.filesMeta[s.token] || {}).name || ""}` : `@image${n} — такого примера сейчас нет`));
  }
  t.classList.remove("hidden");
  t.style.left = Math.min(window.innerWidth - 190, x + 12) + "px"; t.style.top = (y + 16) + "px";
}
function tagCaretXY(ta, back, pos) {
  const save = back.innerHTML;
  back.innerHTML = tagEsc(ta.value.slice(0, pos)) + '<span class="tag-caret">|</span>';
  const sp = back.querySelector(".tag-caret");
  const r = { x: sp.offsetLeft, y: sp.offsetTop + sp.offsetHeight - back.scrollTop };
  back.innerHTML = save;
  return r;
}
function tagPickOpen(ta, back) {
  tagPickClose();
  const at = ta.selectionStart - 1;
  const slots = tagSlots().filter((s) => s.token);
  const el = h("div", { class: "tag-pick", role: "listbox" });
  if (!slots.length) el.append(h("div", { class: "muted small tp-empty" }, "Примеров пока нет — добавьте картинку в «Пример»"));
  slots.forEach((s, i) => el.append(h("button", { type: "button", class: "tp-item" + (i ? "" : " on"), role: "option",
    onmousedown: (e) => { e.preventDefault(); tagPickChoose(s.n); } }, mediaThumb(s.token), h("span", {}, "@image" + s.n),
    h("span", { class: "muted small" }, (F.filesMeta[s.token] || {}).name || ""))));
  const xy = tagCaretXY(ta, back, ta.selectionStart);
  el.style.left = Math.max(0, Math.min(xy.x, ta.clientWidth - 220)) + "px"; el.style.top = (xy.y + 4) + "px";
  ta.parentNode.append(el);
  TAGS.pick = { el, ta, at, slots, i: 0 };
}
function tagPickClose() { if (TAGS.pick) { TAGS.pick.el.remove(); TAGS.pick = null; } }
function tagPickChoose(n) {
  const { ta, at } = TAGS.pick; tagPickClose();
  if (ta.value[at] !== "@") return;
  ta.focus({ preventScroll: true }); ta.setSelectionRange(at, at + 1);
  let t = "@image" + n; const after = ta.value.slice(at + 1);
  if (after && !/^[\s.,;:!?)]/.test(after)) t += " ";
  document.execCommand("insertText", false, t) || (ta.value = ta.value.slice(0, at) + t + after);
  ta.dispatchEvent(new Event("input", { bubbles: true }));
}
function tagPickKey(e) {
  const p = TAGS.pick, items = [...p.el.querySelectorAll(".tp-item")];
  if (e.key === "Escape") { e.preventDefault(); tagPickClose(); return true; }
  if (!items.length) return false;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault(); p.i = (p.i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length;
    items.forEach((x, i) => x.classList.toggle("on", i === p.i)); return true;
  }
  if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); tagPickChoose(p.slots[p.i].n); return true; }
  return false;
}
const tagSyncPrompt = () => { const ta = $("#prompt"); if (ta && ta._tagSync) ta._tagSync(); tagCaption(); };
tagOverlay($("#prompt"));

// --- под промптом: что получит модель вместо меток + «Показать текст» (итоговый промпт с сервера)
const TAGP = { peek: false, seq: 0 };
function finalParams() {
  const p = { prompt: F.prompt, negative: F.negative, width: F.width, height: F.height };
  if (F.camera && F.camera.enabled) p.camera = { ...F.camera };
  return p;
}
async function fetchFinalPrompt() {
  const files = {}; for (const [k, v] of Object.entries(F.files)) if (v) files[k] = v;
  return api("/api/prompt/final", { model_id: F.model, mode_id: F.mode, params: finalParams(), files }, { quiet: true });
}
const tagCaption = debounce(async () => {
  const box = $("#tagCaption"); if (!box) return;
  const tags = tagRanges(F.prompt || "");
  const camOn = !!(F.camera && F.camera.enabled);
  if (!tags.length) { setVisible(box, false); box.innerHTML = ""; return; }
  const seq = ++TAGP.seq;
  let r; try { r = await fetchFinalPrompt(); } catch (e) { return; }
  if (seq !== TAGP.seq) return;
  box.innerHTML = "";
  const slots = tagSlots();
  const used = [...new Set(tags.map((t) => t[2]))].sort((a, b) => a - b);
  const miss = used.filter((n) => !(slots[n - 1] && slots[n - 1].token));
  box.append(h("span", { class: "tag-cap-t" }, "Метки примеров: " + used.map((n) => "@image" + n).join(", ") +
    (miss.length ? ` · нет примера для ${miss.map((n) => "@image" + n).join(", ")} — метка будет убрана` : "")),
    camOn ? null : h("button", { type: "button", class: "btn small", onclick: () => { TAGP.peek = !TAGP.peek; tagCaption(); } }, TAGP.peek ? "Скрыть текст" : "Показать текст"));
  if (TAGP.peek && !camOn) box.append(h("div", { class: "cam-peek" }, h("div", { class: "muted small" }, "Модель получит:"), h("code", {}, r.prompt || "—")));
  setVisible(box, true);
}, 200);
$("#prompt").addEventListener("input", tagCaption);
$("#modelSelect").addEventListener("change", () => setTimeout(tagSyncPrompt, 80));
$("#modeTabs").addEventListener("click", () => setTimeout(tagSyncPrompt, 80));
setTimeout(tagSyncPrompt, 600);


// ====================== мост для «Сцены» (iframe previz/) ======================
// Сцена берёт отсюда модель/режим/размер с «Создать» и ставит шоты в общую очередь.
window.GSBridge = {
  form() { return JSON.parse(JSON.stringify(F)); },
  target() {
    const m = curModel(), md = curMode();
    return { model_id: F.model, mode_id: F.mode, model_name: m ? m.name : F.model, mode_title: md ? md.title : F.mode,
      is_video: !!(md && md.is_video), width: F.width, height: F.height, control: !!(md && md.reference && md.reference.kind === "control") };
  },
  // параметры генерации как у кнопки «Создать», но с промптом шота
  params(prompt, seconds) {
    const md = curMode(), m = curModel();
    const p = { prompt, negative: F.negative, width: F.width, height: F.height, steps: F.steps, cfg: F.cfg, seed: F.seedRandom ? -1 : F.seed,
      loras: F.loras.map((l) => ({ file: l.file, strength: l.strength })), te_device: F.teCpu ? "cpu" : "default" };
    if (md && md.is_video) { p.fps = F.fps; p.seconds = Math.max(1, Math.min(10, +seconds || F.seconds)); } else p.photo = true;
    if (F.custom && m) { const c = (m.custom || []).find((x) => x.id === F.custom); if (c) { p.model_file = c.comfy_name; p.custom_id = c.id; } }
    for (const o of (md && md.options) || []) if (F.opts[o.id] !== undefined) p[o.id] = F.opts[o.id];
    return p;
  },
  // режим управления (поза/глубина) у выбранной модели — для «Подсказки из 3D»
  controlTarget() {
    const m = curModel(); if (!m) return null;
    const cm = (m.modes || []).find((x) => x.reference && x.reference.kind === "control" && !x.missing_mb);
    return cm ? { mode_id: cm.id, title: cm.title, is_video: !!cm.is_video, accept: cm.reference.accept || "media", roles: cm.reference.roles } : null;
  },
  // «Сцена» снимает только кадры (фото): модель с «Создать», если она фото; иначе Z-Image-Turbo, иначе любая фото-модель
  photoTarget() {
    const photoMode = (m) => m && (m.modes || []).find((x) => !x.is_video && !(x.inputs || []).some((i) => /image|video/.test(i.id || i)) && !x.missing_mb);
    let m = curModel(), md = photoMode(m), same = !!md;
    if (!md) { m = S.installed.find((x) => x.id === "z_image_turbo" && photoMode(x)) || S.installed.find((x) => photoMode(x)); md = photoMode(m); }
    if (!m || !md) return null;
    const cm = (m.modes || []).find((x) => x.reference && x.reference.kind === "control" && !x.is_video && !x.missing_mb);
    const pr = md.presets || {}, sz = same ? [F.width, F.height] : (pr["720p"] || [md.defaults.width || 1024, md.defaults.height || 1024]);
    const d = md.defaults || {};
    return { model_id: m.id, model_name: m.name, mode_id: md.id, mode_title: md.title, width: sz[0], height: sz[1], same,
      control: cm ? { mode_id: cm.id, title: cm.title, is_video: false, roles: cm.reference.roles } : null,
      steps: same ? F.steps : (d.steps || 8), cfg: same ? F.cfg : (d.cfg ?? 1) };
  },
  photoParams(prompt, tg) {
    const p = { prompt, negative: tg.same ? F.negative : "", width: tg.width, height: tg.height, steps: tg.steps, cfg: tg.cfg, seed: F.seedRandom ? -1 : F.seed, photo: true,
      loras: tg.same ? F.loras.map((l) => ({ file: l.file, strength: l.strength })) : [], te_device: F.teCpu ? "cpu" : "default" };
    return p;
  },
  history() { return S.history || []; },
  fileUrl,
  refresh() { loadHistory(); },
  openTasks() { switchTab("create"); setTimeout(() => { const g = $("#histGrid"); if (g) g.scrollIntoView({ block: "start" }); }, 80); },
};


// «Камера» ← текущий шот «Сцены»: камера превиза → состояние camera.py на сервере (как при «Снять шот»)
async function camFromScene() {
  const fr = $("#sceneFrame"), w = fr && fr.contentWindow;
  const G = w && w.GSShots, PV = w && w.__PV;
  if (!G || !PV || !PV.S) { toast("Откройте вкладку «Сцена» с проектом — камера возьмётся из выбранного там шота", "err"); return; }
  const c = PV.activeCam(); if (!c) { toast("В сцене нет камер", "err"); return; }
  const md = curMode();
  let r;
  try { r = await api("/api/scene/shot_prompt", { model_id: F.model, mode_id: F.mode, width: F.width, height: F.height, shot: G.shotData(c, !(md && md.is_video)) }); } catch (e) { return; }
  const cam = F.camera;
  for (const k of Object.keys(cam)) delete cam[k];
  Object.assign(cam, { ...r.camera, enabled: true });
  if (CAM.view) CAM.view.animateTo({ ...cam });
  camBuildControls(); camChanged();
  const cl = (PV.CLIPS || []).find((x) => x.id === PV.CUR);
  toast(`Камера из «Сцены»: ${cl ? "Блок " + cl.order + " · " : ""}${c.name || c.id}`, "ok");
}
