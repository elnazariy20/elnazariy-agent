import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { api, desktop, joinPath, uploadFile, wsUrl } from "./api";
import { chatReducer, initialChat } from "./chat";
import { ChatView, PhaseBar, TodoPanel } from "./components/ChatView";
import { type Attachment, Composer } from "./components/Composer";
import { ContextGauge } from "./components/ContextGauge";
import { Dialog, type DialogRequest } from "./components/Dialog";
import { Palette, type PaletteItem } from "./components/Palette";
import { Preview } from "./components/Preview";
import { Settings } from "./components/Settings";
import { Sidebar } from "./components/Sidebar";
import type { GlobalEvent, ServerEvent, Session, SkillInfo } from "./types";
import { applyTheme, loadTheme, nextTheme, themeLabel, type Theme } from "./theme";
import { useMic, useSpeaker } from "./voice";
import { Icon } from "./components/Icon";

const byRecent = (a: Session, b: Session) => b.updated_at - a.updated_at;

export function App() {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [current, setCurrent] = useState<Session | null>(null);
  const [chat, dispatch] = useReducer(chatReducer, initialChat);
  const [home, setHome] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [dialog, setDialog] = useState<DialogRequest | null>(null);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(0);
  const [dragging, setDragging] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const currentRef = useRef<Session | null>(null);
  currentRef.current = current;
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  const [inject, setInject] = useState<{ text: string; n: number } | null>(null);
  // Ovozli suhbat rejimi: gapirilgan matn o'zi yuboriladi va javob ovozda o'qiladi
  const [voiceMode, setVoiceMode] = useState(() => localStorage.getItem("elnazariy.voiceMode") === "1");
  useEffect(() => { localStorage.setItem("elnazariy.voiceMode", voiceMode ? "1" : "0"); }, [voiceMode]);
  const showError = (message: string) => dispatch({ type: "error", message });
  const voiceModeRef = useRef(voiceMode);
  voiceModeRef.current = voiceMode;
  const sendRef = useRef<(t: string) => void>(() => {});
  const { mic, toggle: toggleMic, cancel: cancelMic } = useMic(
    (text) => (voiceModeRef.current ? sendRef.current(text) : setInject((p) => ({ text, n: (p?.n ?? 0) + 1 }))),
    showError,
  );
  const speaker = useSpeaker(showError);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [previewPath, setPreviewPath] = useState<string | null>(null);
  const [theme, setTheme] = useState<Theme>(loadTheme);
  useEffect(() => { applyTheme(theme); }, [theme]);
  const [reminders, setReminders] = useState<{ id: string; text: string; late: boolean }[]>([]);

  const ask = (title: string, text?: string, value: string | null = "") =>
    new Promise<string | boolean | null>((resolve) => setDialog({ title, text, value, resolve }));

  const upsert = useCallback((s: Session) => {
    setSessions((prev) => [s, ...prev.filter((x) => x.id !== s.id)].sort(byRecent));
    if (currentRef.current?.id === s.id) setCurrent(s);
  }, []);

  // ---------- suhbat WebSocket ----------
  // har ulanishning raqami: eski ulanish hodisalari va qayta ulanishlari e'tiborsiz qoldiriladi
  const connSeq = useRef(0);
  const disconnect = () => { connSeq.current++; wsRef.current?.close(); wsRef.current = null; };

  const connect = useCallback((id: string) => {
    const mine = ++connSeq.current;
    wsRef.current?.close();
    dispatch({ type: "reset" });
    const open = () => {
      if (connSeq.current !== mine) return;
      const ws = new WebSocket(wsUrl(`/ws/${id}`));
      wsRef.current = ws;
      ws.onmessage = (m) => { if (connSeq.current === mine) dispatch(JSON.parse(m.data) as ServerEvent); };
      ws.onclose = () => { if (connSeq.current === mine) setTimeout(open, 1000); };
    };
    open();
  }, []);

  const send = (obj: unknown) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
  };

  const select = useCallback(async (id: string) => {
    if (currentRef.current?.id === id) return;
    const s = await api<Session>(`/api/sessions/${id}`).catch(() => null);
    if (!s) return;
    setCurrent(s);
    currentRef.current = s;
    connect(id);
    history.replaceState(null, "", `/?s=${id}`);
  }, [connect]);

  // ---------- global hodisalar ----------
  useEffect(() => {
    let stop = false;
    let ev: WebSocket;
    const open = () => {
      ev = new WebSocket(wsUrl("/ws/events"));
      ev.onmessage = (m) => {
        const e = JSON.parse(m.data) as GlobalEvent;
        if (e.type === "session_created" || e.type === "session_updated") upsert(e.session);
        else if (e.type === "session_deleted") {
          setSessions((prev) => prev.filter((s) => s.id !== e.id));
          if (currentRef.current?.id === e.id) { disconnect(); setCurrent(null); currentRef.current = null; dispatch({ type: "reset" }); }
        } else if (e.type === "focus_session") select(e.id);
        else if (e.type === "reminder") setReminders((p) => [...p, { id: e.id, text: e.text, late: e.late }]);
        else if (e.type === "server_shutdown") { stop = true; desktop()?.quit(); }
      };
      ev.onclose = () => { if (!stop) setTimeout(open, 1000); };
    };
    open();
    return () => { stop = true; ev.close(); };
  }, [upsert, select]);

  // ---------- boshlash ----------
  useEffect(() => {
    (async () => {
      const h = await api<{ home: string }>("/health").catch(() => ({ home: "" }));
      setHome(h.home);
      api<SkillInfo[]>("/api/skills").then(setSkills).catch(() => {});
      const list = await api<Session[]>("/api/sessions").catch(() => []);
      setSessions(list.sort(byRecent));
      const want = new URLSearchParams(location.search).get("s");
      if (want) select(want);
      else if (list.length) select(list[0].id);
    })();
  }, [select]);

  // ---------- amallar ----------
  const defaultWorkspace = () => currentRef.current?.workspace || home.replace(/[\\/]\.elnazariy$/, "");

  const newSession = async (workspace?: string) => {
    try {
      const s = await api<Session>("/api/sessions", { method: "POST", body: { workspace: workspace || defaultWorkspace(), source: "app" } });
      upsert(s);
      await select(s.id);
      return s;
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
      return null;
    }
  };

  const pickFolder = async (title: string): Promise<string | null> => {
    const d = desktop();
    if (d) return d.pick_folder();
    const v = await ask(title, "Papka yoʻlini kiriting, masalan D:\\Projects");
    return typeof v === "string" ? v : null;
  };

  const openFolder = async () => {
    const p = await pickFolder("Papka ochish");
    if (p) newSession(p);
  };

  const changeWorkspace = async () => {
    if (!current) return;
    const p = await pickFolder("Ish papkasini almashtirish");
    if (!p) return;
    try {
      const s = await api<Session>(`/api/sessions/${current.id}`, { method: "PATCH", body: { workspace: p } });
      setCurrent(s);
      connect(s.id);
    } catch (e) {
      dispatch({ type: "error", message: (e as Error).message });
    }
  };

  const sendText = async (text: string) => {
    const files = attachments.map((a) => a.path);
    setAttachments([]);
    if (!currentRef.current) {
      const s = await newSession();
      if (!s) return;
      setTimeout(() => send({ type: "user", text, files }), 400);
      return;
    }
    send({ type: "user", text, files });
  };

  sendRef.current = sendText;

  // ovozli rejimda: javob tugagach oxirgi javob ovozda o'qiladi
  const wasBusy = useRef(false);
  useEffect(() => {
    if (wasBusy.current && !chat.busy && voiceModeRef.current && mic.ttsAvailable) {
      const last = [...chat.items].reverse().find((i) => i.kind === "assistant");
      if (last && last.kind === "assistant" && last.text.trim()) speaker.speak(String(last.key), last.text);
    }
    wasBusy.current = chat.busy;
  }, [chat.busy]);

  const runCommand = (name: string) => {
    if (name === "yangi") newSession();
    else if (name === "papka") (current ? changeWorkspace() : openFolder());
    else if (name === "avto") { if (current) send({ type: "command", name: "avto", arg: !chat.auto }); }
    else if (name === "mikrofon") toggleMic();
    else if (name === "ovozli") setVoiceMode((v) => !v);
    else if (name === "sozlamalar") setSettingsOpen(true);
  };

  const addFiles = async (list: File[]) => {
    if (!list.length) return;
    let s = currentRef.current;
    if (!s) s = await newSession();
    if (!s) return;
    setUploading((n) => n + list.length);
    for (const f of list) {
      try {
        const path = await uploadFile(s.id, f);
        setAttachments((prev) => [...prev, { name: f.name || path.split("/").pop() || "fayl", path }]);
      } catch (e) {
        dispatch({ type: "error", message: `${f.name}: ${(e as Error).message}` });
      } finally {
        setUploading((n) => n - 1);
      }
    }
  };

  const rename = async (s: Session) => {
    const t = await ask("Qayta nomlash", undefined, s.title);
    if (typeof t === "string") await api(`/api/sessions/${s.id}`, { method: "PATCH", body: { title: t } }).catch(() => {});
  };
  const remove = async (s: Session) => {
    const ok = await ask("Suhbatni oʻchirish", `"${s.title}" butunlay oʻchiriladi.`, null);
    if (ok) await api(`/api/sessions/${s.id}`, { method: "DELETE" }).catch(() => {});
  };

  const shutdown = async () => {
    const ok = await ask("Elnazariy'ni oʻchirish",
      "Server toʻxtaydi, model xotiradan boʻshaydi va oyna yopiladi. Suhbatlar saqlanib qoladi. Qayta ochish: Start menyu → Elnazariy.", null);
    if (ok) await api("/api/shutdown", { method: "POST" }).catch(() => {});
  };

  const openFile = (rel: string) => {
    const d = desktop();
    if (d && currentRef.current) d.open_path(joinPath(currentRef.current.workspace, rel));
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => { setPreviewPath(null); }, [current?.id]);

  const paletteItems: PaletteItem[] = [
    { id: "c:yangi", label: "Yangi suhbat", group: "Buyruqlar", icon: "plus", run: () => { newSession(); } },
    { id: "c:papka", label: "Papka ochish", group: "Buyruqlar", icon: "folderOpen", run: () => { openFolder(); } },
    { id: "c:sozlamalar", label: "Sozlamalar", group: "Buyruqlar", icon: "settings", run: () => setSettingsOpen(true) },
    { id: "c:avto", label: `Avto rejim: ${chat.auto ? "oʻchirish" : "yoqish"}`, group: "Buyruqlar", icon: "zap",
      run: () => { if (current) send({ type: "command", name: "avto", arg: !chat.auto }); } },
    { id: "c:mavzu", label: `Mavzu: ${themeLabel(theme)} → ${themeLabel(nextTheme(theme))}`, group: "Buyruqlar",
      icon: theme === "dark" ? "moon" : theme === "light" ? "sun" : "monitor", run: () => setTheme(nextTheme(theme)) },
    { id: "c:qaytarish", label: "Qaytarish (oxirgi oʻzgarishlarni)", hint: "undo_changes", group: "Buyruqlar", icon: "undo",
      run: () => { if (current) send({ type: "user", text: "Oxirgi oʻzgarishlarni qaytar (undo_changes asbobidan foydalan).", files: [] }); } },
    ...sessions.map((s): PaletteItem => ({ id: `s:${s.id}`, label: s.title, hint: s.workspace, group: "Suhbatlar", icon: "folder", run: () => { select(s.id); } })),
    ...skills.map((k): PaletteItem => ({ id: `k:${k.name}`, label: k.name, hint: k.description, group: "Skilllar", icon: "cpu",
      run: () => setInject((p) => ({ text: `/${k.name} `, n: (p?.n ?? 0) + 1 })) })),
  ];

  useEffect(() => {
    document.title = current ? `${current.title} — Elnazariy` : "Elnazariy";
  }, [current]);

  return (
    <div id="app">
      <Sidebar
        sessions={sessions}
        currentId={current?.id ?? null}
        onSelect={select}
        onNew={() => newSession()}
        onOpenFolder={openFolder}
        onRename={rename}
        onDelete={remove}
        onSettings={() => setSettingsOpen(true)}
        onShutdown={shutdown}
      />
      <main
        id="main"
        className={dragging ? "dragging" : ""}
        onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setDragging(true); } }}
        onDragLeave={(e) => { if (e.currentTarget === e.target) setDragging(false); }}
        onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(Array.from(e.dataTransfer.files)); }}
      >
        {reminders.length > 0 && (
          <div className="reminders" role="alert">
            {reminders.map((r) => (
              <div className="reminder" key={r.id}>
                <span>⏰ {r.text}{r.late ? " (kechikdi)" : ""}</span>
                <button className="ghost" onClick={() => setReminders((p) => p.filter((x) => x.id !== r.id))}>Yopish</button>
              </div>
            ))}
          </div>
        )}
        {dragging && <div className="drop-hint"><Icon name="upload" size={34} /><br />Faylni shu yerga tashlang — rasm boʻlsa Elnazariy uni koʻradi</div>}
        <header id="topbar">
          <button className="ghost path" onClick={changeWorkspace} title={current ? `${current.workspace}\n(bosing — papkani almashtirish)` : ""}>
            {current ? <><Icon name="folder" size={14} /> {current.workspace}</> : "—"}
          </button>
          <span className="spacer" />
          <ContextGauge usage={chat.usage} />
          <span className="pill"><Icon name="cpu" size={13} /> {chat.model || "model"}</span>
          <button className="ghost iconbtn" onClick={() => setTheme(nextTheme(theme))} title={`Mavzu: ${themeLabel(theme)} (almashtirish)`}>
            <Icon name={theme === "dark" ? "moon" : theme === "light" ? "sun" : "monitor"} size={15} />
          </button>
          <button className="ghost iconbtn" onClick={() => setPaletteOpen(true)} title="Palitra (Ctrl+K)"><Icon name="search" size={15} /></button>
          <label className="switch" title={mic.ttsAvailable ? "Ovozli suhbat: gapirganingiz oʻzi yuboriladi, javob ovozda oʻqiladi" : "Ovozli javob moduli oʻrnatilmagan"}>
            <input type="checkbox" checked={voiceMode} onChange={(e) => setVoiceMode(e.target.checked)} />
            <span><Icon name="voice" size={14} /> Ovozli</span>
          </label>
          <label className="switch" title="Ruxsat soʻramasdan bajarish (shu suhbatda)">
            <input type="checkbox" checked={chat.auto} disabled={!current}
              onChange={(e) => send({ type: "command", name: "avto", arg: e.target.checked })} />
            <span><Icon name="zap" size={14} /> Avto</span>
          </label>
        </header>

        {current ? (
          <ChatView
            items={chat.items}
            onDecide={(id, allow, always) => { send({ type: "approve", id, allow, always }); dispatch({ type: "local_decided", id, allow }); }}
            onOpenFile={setPreviewPath}
            busy={chat.busy}
            onRetry={() => send({ type: "command", name: "retry" })}
            speaker={{ available: mic.ttsAvailable, playing: speaker.playing, loading: speaker.loading, speak: speaker.speak }}
          />
        ) : (
          <section id="chat">
            <div id="welcome">
              <div className="hero"><Icon name="logo" size={56} /></div>
              <h1>Salom! Men Elnazariy.</h1>
              <p>Internetsiz ishlaydigan shaxsiy yordamchingiz: fayllar, Word va Excel, katta jadvallar,
                matematika, bag va xavfsizlik tekshiruvi.</p>
              <div className="hero-actions">
                <button className="primary" onClick={openFolder}><Icon name="folderOpen" /> Papka ochib boshlash</button>
                <button onClick={() => newSession()}><Icon name="plus" /> Yangi suhbat</button>
              </div>
            </div>
          </section>
        )}

        <PhaseBar busy={chat.busy} phase={chat.phase} steps={chat.steps} />
        <TodoPanel todo={chat.todo} />
        <Composer
          busy={chat.busy}
          attachments={attachments}
          uploading={uploading}
          onSend={sendText}
          onStop={() => send({ type: "command", name: "stop" })}
          onPickFiles={addFiles}
          onRemoveAttachment={(path) => setAttachments((prev) => prev.filter((a) => a.path !== path))}
          focusKey={current?.id}
          skills={skills}
          onCommand={runCommand}
          mic={mic}
          onMic={() => { speaker.stop(); toggleMic(); }}
          onMicCancel={cancelMic}
          inject={inject}
        />
      </main>

      {current && previewPath && (
        <Preview sid={current.id} path={previewPath} onClose={() => setPreviewPath(null)} onOpenExternal={openFile} />
      )}
      {paletteOpen && <Palette items={paletteItems} onClose={() => setPaletteOpen(false)} />}
      {settingsOpen && (
        <Settings
          home={home}
          model={chat.model}
          canChangeModel={!!current}
          onChooseModel={(name) => send({ type: "command", name: "model", arg: name })}
          onClose={() => setSettingsOpen(false)}
        />
      )}
      {dialog && <Dialog req={dialog} onClose={() => setDialog(null)} />}
    </div>
  );
}
