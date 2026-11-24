"use strict";
// Elnazariy ilovasi — faqat lokal server bilan ishlaydi (tashqi so'rov yo'q).

const $ = (s) => document.querySelector(s);
const state = {
  sessions: [], current: null, ws: null, busy: false, home: "",
  streamEl: null, streamText: "", pendingCards: [], cards: {}, renderQueued: false,
};
const desktop = () => (window.pywebview && window.pywebview.api) || null;

// ---------------- xavfsiz Markdown ----------------
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const renderer = new marked.Renderer();
// Model javobidagi xom HTML HECH QACHON bajarilmaydi — matn sifatida ko'rsatiladi
renderer.html = (html) => escapeHtml(typeof html === "string" ? html : (html && html.text) || "");
// Havolalar bosilmaydi (oyna boshqa sahifaga o'tib ketmasin), faqat ko'rsatiladi
renderer.link = (href, title, text) => `<span class="link" title="${escapeHtml(href || "")}">${text}</span>`;
// Tashqi rasmlar yuklanmaydi
renderer.image = (href, title, text) => `<span class="muted">[rasm: ${escapeHtml(text || href || "")}]</span>`;
marked.setOptions({ renderer, gfm: true, breaks: true });

function protectMath(text) {
  const store = [];
  const out = text.replace(/\$\$[\s\S]+?\$\$|\$[^$\n]+?\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)/g, (m) => {
    store.push(m);
    return `@@MATH${store.length - 1}@@`;
  });
  return { out, store };
}

function renderMarkdown(el, text) {
  const { out, store } = protectMath(text || "");
  let html = marked.parse(out);
  html = html.replace(/@@MATH(\d+)@@/g, (_, i) => escapeHtml(store[+i]));
  el.innerHTML = html;
  try {
    renderMathInElement(el, {
      delimiters: [
        { left: "$$", right: "$$", display: true }, { left: "\\[", right: "\\]", display: true },
        { left: "$", right: "$", display: false }, { left: "\\(", right: "\\)", display: false },
      ],
      throwOnError: false,
    });
  } catch (e) { /* formula chizilmasa matn qoladi */ }
  el.querySelectorAll("pre code").forEach((b) => { try { hljs.highlightElement(b); } catch (e) {} });
}

// ---------------- server bilan aloqa ----------------
async function api(path, opts = {}) {
  const r = await fetch(path, {
    method: opts.method || "GET",
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `Xato ${r.status}`);
  return data;
}
const wsUrl = (path) => `ws://${location.host}${path}`;

function connectEvents() {
  const ev = new WebSocket(wsUrl("/ws/events"));
  ev.onmessage = (m) => {
    const e = JSON.parse(m.data);
    if (e.type === "session_created") { upsertSession(e.session); }
    else if (e.type === "session_updated") { upsertSession(e.session); if (state.current && e.session.id === state.current.id) setCurrentInfo(e.session); }
    else if (e.type === "session_deleted") { state.sessions = state.sessions.filter((s) => s.id !== e.id); renderSessions(); if (state.current && state.current.id === e.id) showWelcome(); }
    else if (e.type === "focus_session") { selectSession(e.id); }
  };
  ev.onclose = () => setTimeout(connectEvents, 1000);
}

function connectSession(id) {
  if (state.ws) { state.ws.onclose = null; state.ws.close(); }
  const ws = new WebSocket(wsUrl(`/ws/${id}`));
  state.ws = ws;
  ws.onmessage = (m) => handleEvent(JSON.parse(m.data));
  ws.onclose = () => { if (state.ws === ws) setTimeout(() => state.current && state.current.id === id && connectSession(id), 1000); };
}
function send(obj) { if (state.ws && state.ws.readyState === 1) state.ws.send(JSON.stringify(obj)); }

// ---------------- suhbatlar ro'yxati ----------------
const baseName = (p) => (p || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;
const SOURCE_ICON = { terminal: "⌨ ", jarvis: "🎙 ", app: "" };

function upsertSession(s) {
  const i = state.sessions.findIndex((x) => x.id === s.id);
  if (i >= 0) state.sessions[i] = s; else state.sessions.unshift(s);
  state.sessions.sort((a, b) => b.updated_at - a.updated_at);
  renderSessions();
}

function renderSessions() {
  const q = $("#search").value.trim().toLowerCase();
  const ul = $("#sessions");
  ul.innerHTML = "";
  for (const s of state.sessions) {
    if (q && !s.title.toLowerCase().includes(q)) continue;
    const li = document.createElement("li");
    if (state.current && s.id === state.current.id) li.className = "active";
    const t = document.createElement("div"); t.className = "t"; t.textContent = s.title;
    const sub = document.createElement("div"); sub.className = "s";
    sub.textContent = `${SOURCE_ICON[s.source] || ""}📁 ${baseName(s.workspace)}`;
    li.append(t, sub);
    li.onclick = () => selectSession(s.id);
    li.oncontextmenu = (ev) => { ev.preventDefault(); openCtxMenu(ev, s); };
    ul.append(li);
  }
}

function setCurrentInfo(s) {
  state.current = s;
  $("#ws-path").textContent = `📁 ${s.workspace}`;
  $("#ws-path").title = `${s.workspace}\n(bosing — papkani almashtirish)`;
  document.title = `${s.title} — Elnazariy`;
  renderSessions();
}

async function selectSession(id) {
  if (state.current && state.current.id === id && state.ws) return;
  const s = state.sessions.find((x) => x.id === id) || (await api(`/api/sessions/${id}`).catch(() => null));
  if (!s) return;
  setCurrentInfo(s);
  $("#welcome").hidden = true;
  clearChat();
  connectSession(id);
  history.replaceState(null, "", `/?s=${id}`);
  $("#input").focus();
}

function showWelcome() {
  state.current = null;
  if (state.ws) { state.ws.onclose = null; state.ws.close(); state.ws = null; }
  clearChat();
  $("#welcome").hidden = false;
  $("#ws-path").textContent = "—";
  renderSessions();
}

async function newSession(workspace) {
  try {
    const s = await api("/api/sessions", { method: "POST", body: { workspace: workspace || (state.current && state.current.workspace) || state.home.replace(/[\\/]\.elnazariy$/, ""), source: "app" } });
    upsertSession(s);
    await selectSession(s.id);
  } catch (e) { addError(e.message); }
}

async function pickFolder(title) {
  const d = desktop();
  if (d) return await d.pick_folder();
  return await askText(title, "Papka yoʻlini kiriting, masalan D:\\Projects", "");
}

// ---------------- chat chizish ----------------
function clearChat() {
  $("#messages").innerHTML = "";
  state.streamEl = null; state.streamText = ""; state.pendingCards = []; state.cards = {};
  $("#todo-panel").hidden = true;
  setBusy(false);
}
function scrollDown() { const c = $("#chat"); c.scrollTop = c.scrollHeight; }
function addEl(cls) { const d = document.createElement("div"); d.className = `msg ${cls}`; $("#messages").append(d); return d; }

function addUser(text) {
  const d = addEl("user"); const b = document.createElement("div"); b.className = "bubble"; b.textContent = text; d.append(b); scrollDown();
}
function addAssistant(text) {
  const d = addEl("assistant"); const md = document.createElement("div"); md.className = "md"; d.append(md); renderMarkdown(md, text); scrollDown(); return md;
}
function addError(text) { const d = addEl("error"); d.textContent = `✗ ${text}`; scrollDown(); }

function argsSummary(args) {
  return Object.values(args || {}).map((v) => (typeof v === "string" ? v : JSON.stringify(v))).join(", ").replace(/\s+/g, " ").slice(0, 160);
}

function addToolCard(id, name, args) {
  const det = document.createElement("details"); det.className = "tool";
  const sum = document.createElement("summary");
  const st = document.createElement("span"); st.className = "st run";
  const nm = document.createElement("span"); nm.className = "name"; nm.textContent = name;
  const ar = document.createElement("span"); ar.className = "args"; ar.textContent = argsSummary(args);
  sum.append(st, nm, ar); det.append(sum);
  const wrap = addEl("toolwrap"); wrap.append(det);
  const card = { det, st, wrap };
  if (id) state.cards[id] = card;
  scrollDown();
  return card;
}

function finishToolCard(card, ok, output, files) {
  if (!card) return;
  card.st.className = `st ${ok === false ? "fail" : "ok"}`;
  const pre = document.createElement("pre"); pre.textContent = output || ""; card.det.append(pre);
  if (files && files.length) {
    const box = document.createElement("div"); box.className = "files";
    for (const f of files) {
      const b = document.createElement("button"); b.textContent = `📄 ${f}`;
      b.onclick = () => openFile(f);
      box.append(b);
    }
    card.wrap.append(box);
  }
  if (ok === false) card.det.open = true;
  scrollDown();
}

function openFile(rel) {
  const d = desktop();
  if (!d || !state.current) return;
  const sep = state.current.workspace.includes("\\") ? "\\" : "/";
  d.open_path(state.current.workspace + sep + rel.replace(/\//g, sep));
}

function addApproval(e) {
  const box = addEl("approval");
  const h = document.createElement("b"); h.textContent = `Ruxsat soʻralmoqda: ${e.tool}`;
  const pre = document.createElement("pre"); pre.textContent = e.summary;
  const row = document.createElement("div"); row.className = "row-end";
  const yes = document.createElement("button"); yes.className = "primary"; yes.textContent = "✓ Ruxsat";
  const no = document.createElement("button"); no.className = "danger"; no.textContent = "✕ Rad etish";
  const done = (allow) => { send({ type: "approve", id: e.id, allow }); row.innerHTML = ""; row.append(Object.assign(document.createElement("span"), { className: "muted", textContent: allow ? "✓ Ruxsat berildi" : "✕ Rad etildi" })); };
  yes.onclick = () => done(true); no.onclick = () => done(false);
  row.append(yes, no); box.append(h, pre, row); scrollDown();
}

function renderTodo(items) {
  const p = $("#todo-panel");
  const mark = { kutilmoqda: "☐", bajarilmoqda: "◐", bajarildi: "☑" };
  p.innerHTML = "";
  const t = document.createElement("b"); t.textContent = "Reja"; p.append(t);
  for (const it of items) {
    const d = document.createElement("div"); d.className = `i ${it.status}`;
    d.textContent = `${mark[it.status] || "•"} ${it.text}`; p.append(d);
  }
  p.hidden = items.every((i) => i.status === "bajarildi");
}

function flushStream() { state.streamEl = null; state.streamText = ""; }

function streamText(t) {
  state.streamText += t;
  if (!state.streamEl) state.streamEl = addAssistant("");
  if (!state.renderQueued) {
    state.renderQueued = true;
    requestAnimationFrame(() => { state.renderQueued = false; if (state.streamEl) { renderMarkdown(state.streamEl, state.streamText); scrollDown(); } });
  }
}

function setBusy(b) {
  state.busy = b;
  $("#status").hidden = !b; $("#stop").hidden = !b; $("#send").hidden = b;
}

function renderHistory(messages) {
  clearChat();
  for (const m of messages) {
    if (m.role === "user") addUser(m.content);
    else if (m.role === "assistant") {
      if (m.content) addAssistant(m.content);
      for (const c of m.tool_calls || []) state.pendingCards.push(addToolCard(null, c.function.name, c.function.arguments));
    } else if (m.role === "tool") {
      const card = state.pendingCards.shift();
      finishToolCard(card, !/^(Xato|Foydalanuvchi tomonidan rad)/.test(m.content || ""), m.content, []);
    }
  }
  state.pendingCards = [];
}

function handleEvent(e) {
  switch (e.type) {
    case "history":
      renderHistory(e.messages); setBusy(e.busy);
      $("#auto").checked = !!e.auto_approve; $("#model-name").textContent = e.model; break;
    case "user_echo": flushStream(); addUser(e.text); setBusy(true); break;
    case "text": streamText(e.text); break;
    case "thinking": break;
    case "tool_start": flushStream(); addToolCard(e.id, e.name, e.args); break;
    case "tool_end": finishToolCard(state.cards[e.id], e.ok, e.output, e.files); break;
    case "approval": flushStream(); addApproval(e); break;
    case "todo": renderTodo(e.items); break;
    case "done":
      if (state.streamEl) renderMarkdown(state.streamEl, e.text);
      else if (e.text) addAssistant(e.text);
      flushStream(); setBusy(false); scrollDown(); break;
    case "error": flushStream(); addError(e.message); setBusy(false); break;
    case "settings": $("#auto").checked = !!e.auto_approve; $("#model-name").textContent = e.model; break;
  }
}

// ---------------- kiritish ----------------
function sendMessage() {
  const el = $("#input");
  const text = el.value.trim();
  if (!text || state.busy) return;
  if (!state.current) { newSession().then(() => setTimeout(() => { el.value = text; sendMessage(); }, 300)); return; }
  send({ type: "user", text });
  el.value = ""; autosize();
}
function autosize() { const el = $("#input"); el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, 240) + "px"; }

// ---------------- dialoglar ----------------
function askText(title, text, value) {
  return new Promise((resolve) => {
    $("#modal-title").textContent = title; $("#modal-text").textContent = text;
    const inp = $("#modal-input"); inp.hidden = value === null; inp.value = value || "";
    $("#modal").hidden = false; if (!inp.hidden) inp.focus();
    const close = (v) => { $("#modal").hidden = true; $("#modal-ok").onclick = null; $("#modal-cancel").onclick = null; inp.onkeydown = null; resolve(v); };
    $("#modal-ok").onclick = () => close(inp.hidden ? true : inp.value.trim() || null);
    $("#modal-cancel").onclick = () => close(null);
    inp.onkeydown = (ev) => { if (ev.key === "Enter") close(inp.value.trim() || null); if (ev.key === "Escape") close(null); };
  });
}

let ctxSession = null;
function openCtxMenu(ev, s) {
  ctxSession = s;
  const m = $("#ctxmenu"); m.style.left = ev.clientX + "px"; m.style.top = ev.clientY + "px"; m.hidden = false;
}
document.addEventListener("click", () => { $("#ctxmenu").hidden = true; });
$("#ctxmenu").addEventListener("click", async (ev) => {
  const act = ev.target.dataset.act; const s = ctxSession; if (!act || !s) return;
  if (act === "rename") {
    const t = await askText("Qayta nomlash", "", s.title);
    if (t) await api(`/api/sessions/${s.id}`, { method: "PATCH", body: { title: t } });
  } else if (act === "delete") {
    const ok = await askText("Suhbatni oʻchirish", `"${s.title}" butunlay oʻchiriladi.`, null);
    if (ok) await api(`/api/sessions/${s.id}`, { method: "DELETE" });
  }
});

// ---------------- sozlamalar ----------------
async function openSettings() {
  $("#settings").hidden = false;
  showTab("model");
}
async function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => { t.hidden = t.id !== `tab-${name}`; });
  if (name === "model") {
    const box = $("#tab-model"); box.textContent = "Yuklanmoqda…";
    const d = await api("/api/models").catch((e) => ({ models: [], error: e.message }));
    box.innerHTML = "";
    const cur = $("#model-name").textContent;
    const p = document.createElement("p"); p.className = "muted";
    p.textContent = d.error || "Oʻrnatilgan Ollama modellari. Tanlangan model joriy suhbatda ishlatiladi."; box.append(p);
    for (const m of d.models) {
      const row = document.createElement("div"); row.className = "model-row";
      const n = document.createElement("span"); n.textContent = `${m.name}  ·  ${m.size_gb} GB`;
      const b = document.createElement("button"); b.textContent = m.name === cur ? "✓ Tanlangan" : "Tanlash";
      b.disabled = m.name === cur || !state.current;
      b.onclick = () => { send({ type: "command", name: "model", arg: m.name }); setTimeout(() => showTab("model"), 300); };
      row.append(n, b); box.append(row);
    }
  } else if (name === "tools") {
    const tools = await api("/api/tools");
    const box = $("#tab-tools"); box.innerHTML = "";
    const tbl = document.createElement("table");
    tbl.innerHTML = "<tr><th>Asbob</th><th>Xavf</th><th>Manba</th><th>Tavsif</th></tr>";
    for (const t of tools) {
      const tr = document.createElement("tr");
      const risk = { read: "oʻqish", write: "yozish", exec: "bajarish" }[t.risk] || t.risk;
      tr.innerHTML = `<td><code>${escapeHtml(t.name)}</code></td><td><span class="badge ${escapeHtml(t.risk)}">${risk}</span></td><td>${escapeHtml(t.source)}</td><td class="muted">${escapeHtml(t.description)}</td>`;
      tbl.append(tr);
    }
    box.append(tbl);
  } else if (name === "skills") {
    const skills = await api("/api/skills");
    const box = $("#tab-skills"); box.innerHTML = "";
    const p = document.createElement("p"); p.className = "muted";
    p.textContent = `Oʻz skillingizni qoʻshish: ${state.home}\\skills\\<nom>\\SKILL.md (frontmatter: name, description).`;
    box.append(p);
    if (desktop()) {
      const b = document.createElement("button"); b.textContent = "📂 Skilllar papkasini ochish";
      b.onclick = () => desktop().open_path(`${state.home}\\skills`); box.append(b);
    }
    const tbl = document.createElement("table");
    for (const s of skills) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td><b>${escapeHtml(s.name)}</b></td><td class="muted">${escapeHtml(s.description)}</td>`;
      tbl.append(tr);
    }
    box.append(tbl);
  } else if (name === "mcp") {
    const d = await api("/api/mcp"); $("#mcp-text").value = d.text; $("#mcp-msg").textContent = "";
    const st = await api("/api/mcp/status").catch(() => ({}));
    const box = $("#mcp-status"); box.innerHTML = "";
    for (const [n, s] of Object.entries(st)) {
      const div = document.createElement("div"); div.textContent = `${s === "ulangan" ? "🟢" : "🔴"} ${n}: ${s}`; box.append(div);
    }
  }
}

// ---------------- boshlash ----------------
function bind() {
  $("#send").onclick = sendMessage;
  $("#stop").onclick = () => send({ type: "command", name: "stop" });
  $("#input").addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); sendMessage(); } });
  $("#input").addEventListener("input", autosize);
  $("#search").addEventListener("input", renderSessions);
  $("#new-chat").onclick = () => newSession();
  $("#welcome-new").onclick = () => newSession();
  const openFolder = async () => { const p = await pickFolder("Papka ochish"); if (p) newSession(p); };
  $("#open-folder").onclick = openFolder; $("#welcome-folder").onclick = openFolder;
  $("#ws-path").onclick = async () => {
    if (!state.current) return;
    const p = await pickFolder("Ish papkasini almashtirish");
    if (p) {
      try { setCurrentInfo(await api(`/api/sessions/${state.current.id}`, { method: "PATCH", body: { workspace: p } })); connectSession(state.current.id); }
      catch (e) { addError(e.message); }
    }
  };
  $("#auto").onchange = (ev) => send({ type: "command", name: "avto", arg: ev.target.checked });
  $("#open-settings").onclick = openSettings;
  $("#close-settings").onclick = () => { $("#settings").hidden = true; };
  document.querySelectorAll(".tabs button").forEach((b) => { b.onclick = () => showTab(b.dataset.tab); });
  $("#mcp-save").onclick = async () => {
    try { await api("/api/mcp", { method: "PUT", body: { text: $("#mcp-text").value } }); $("#mcp-msg").textContent = "✓ Saqlandi (server qayta ishga tushganda kuchga kiradi)"; }
    catch (e) { $("#mcp-msg").textContent = `✗ ${e.message}`; }
  };
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") { $("#settings").hidden = true; $("#ctxmenu").hidden = true; } });
}

async function start() {
  bind();
  const h = await api("/health").catch(() => ({}));
  state.home = h.home || "";
  $("#model-name").textContent = h.model || "";
  state.sessions = await api("/api/sessions").catch(() => []);
  renderSessions();
  connectEvents();
  const want = new URLSearchParams(location.search).get("s");
  if (want) selectSession(want);
  else if (state.sessions.length) selectSession(state.sessions[0].id);
  else showWelcome();
}
start();
