import { memo, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type { Item } from "../chat";
import { toSafeHtml } from "../markdown";
import type { TodoItem } from "../types";
import { DiffView } from "./DiffView";
import { Icon, type IconName, fileIcon } from "./Icon";

const Markdown = memo(function Markdown({ text }: { text: string }) {
  // toSafeHtml: xom HTML ekranlangan, havola/rasm o'chirilgan — XSS dan himoyalangan
  const html = useMemo(() => toSafeHtml(text), [text]);
  return <div className="md" dangerouslySetInnerHTML={{ __html: html }} />;
});

function argsSummary(args: Record<string, unknown>): string {
  return Object.values(args || {})
    .map((v) => (typeof v === "string" ? v : JSON.stringify(v)))
    .join(", ")
    .replace(/\s+/g, " ")
    .slice(0, 160);
}

function ToolCard({ item, onOpenFile }: { item: Extract<Item, { kind: "tool" }>; onOpenFile: (f: string) => void }) {
  const [open, setOpen] = useState(item.status === "fail");
  return (
    <div className="msg toolwrap">
      <details className="tool" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>
          <span className={`st ${item.status}`}>{item.status === "run" ? <Icon name="loader" size={14} spin /> : item.status === "ok" ? <Icon name="circleCheck" size={14} /> : <Icon name="alert" size={14} />}</span>
          <span className="name">{item.name}</span>
          <span className="args">{argsSummary(item.args)}</span>
        </summary>
        {open && item.status !== "fail" && <DiffView name={item.name} args={item.args} />}
        {item.output !== undefined && <pre>{item.output}</pre>}
      </details>
      {!!item.files?.length && (
        <div className="files">
          {item.files.map((f) => (
            <button key={f} onClick={() => onOpenFile(f)}><Icon name="file" size={13} /> {f}</button>
          ))}
        </div>
      )}
    </div>
  );
}

function Approval({ item, onDecide }: { item: Extract<Item, { kind: "approval" }>; onDecide: (id: string, allow: boolean, always: boolean) => void }) {
  return (
    <div className={`msg approval${item.danger ? " danger" : ""}`}>
      <b>Ruxsat soʻralmoqda: {item.tool}</b>
      <pre>{item.summary}</pre>
      <div className="row-start">
        {item.decided === null ? (
          <>
            <button className="primary" onClick={() => onDecide(item.id, true, false)}><Icon name="check" /> Ruxsat</button>
            {!item.danger && !item.noAlways && <button onClick={() => onDecide(item.id, true, true)}><Icon name="zap" /> Shu suhbatda doim</button>}
            <button className="danger" onClick={() => onDecide(item.id, false, false)}><Icon name="x" /> Rad etish</button>
          </>
        ) : (
          <span className="muted">{item.decided ? <><Icon name="check" /> Ruxsat berildi</> : <><Icon name="x" /> Rad etildi</>}</span>
        )}
      </div>
    </div>
  );
}

export function PhaseBar({ busy, phase, steps }: { busy: boolean; phase: string; steps: number }) {
  if (!busy || !phase) return null;
  return (
    <div id="phase-bar" role="status" aria-live="polite">
      <span className="spin" />
      <span className="t">{phase}</span>
      {steps > 0 && <span className="n">{steps}-qadam</span>}
    </div>
  );
}

export function TodoPanel({ todo }: { todo: TodoItem[] }) {
  if (!todo.length || todo.every((t) => t.status === "bajarildi")) return null;
  const mark: Record<string, IconName> = { kutilmoqda: "circle", bajarilmoqda: "circleHalf", bajarildi: "circleCheck" };
  return (
    <div id="todo-panel">
      <b>Reja</b>
      {todo.map((t, i) => (
        <div key={i} className={`i ${t.status}`}><Icon name={mark[t.status]} size={14} /> {t.text}</div>
      ))}
    </div>
  );
}

export interface Speaker {
  available: boolean;
  playing: string | null;
  loading: string | null;
  speak: (key: string, text: string) => void;
}

interface Props {
  items: Item[];
  onDecide: (id: string, allow: boolean, always: boolean) => void;
  onOpenFile: (f: string) => void;
  speaker?: Speaker;
  busy?: boolean;
  onRetry?: () => void;
  sessionId?: string;
}

function SpeakButton({ k, text, sp }: { k: string; text: string; sp: Speaker }) {
  const state = sp.loading === k ? <Icon name="loader" size={15} spin /> : sp.playing === k ? <Icon name="stop" size={15} /> : <Icon name="volume" size={15} />;
  return (
    <button className="ghost speak" title={sp.playing === k ? "Toʻxtatish" : "Ovozda oʻqib berish"}
      onClick={() => sp.speak(k, text)}>{state}</button>
  );
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    } catch { /* clipboard ruxsat bermadi */ }
  };
  return (
    <button className="ghost act" title="Nusxa olish" onClick={copy}>
      <Icon name={done ? "check" : "copy"} size={14} /> {done ? "Nusxalandi" : "Nusxa olish"}
    </button>
  );
}

export interface Rating { rating: number; comment: string }

/** 👍/👎: baholangan javoblar serverda saqlanadi (keyinchalik eval va o'qitish uchun). */
function FeedbackButtons({ sessionId, text, initial }: { sessionId: string; text: string; initial?: Rating }) {
  const [rating, setRating] = useState(initial?.rating ?? 0);
  const [asking, setAsking] = useState(false);
  const [comment, setComment] = useState(initial?.comment ?? "");
  const [err, setErr] = useState("");
  useEffect(() => { setRating(initial?.rating ?? 0); setComment(initial?.comment ?? ""); }, [initial?.rating, initial?.comment]);

  const save = async (r: number, c = "") => {
    setErr("");
    try {
      await api(`/api/feedback/${sessionId}`, { method: "POST", body: { rating: r, text, comment: c } });
      setRating(r);
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const click = (r: number) => {
    if (rating === r) { setAsking(false); void save(0); return; } // qayta bosish — bahoni olib tashlash
    if (r < 0) setAsking(true);
    void save(r, r < 0 ? comment : "");
  };

  return (
    <>
      <button className={`ghost act fb${rating > 0 ? " on" : ""}`} title="Yaxshi javob" aria-pressed={rating > 0}
        onClick={() => click(1)}><Icon name="thumbsUp" size={14} /></button>
      <button className={`ghost act fb${rating < 0 ? " on bad" : ""}`} title="Yomon javob" aria-pressed={rating < 0}
        onClick={() => click(-1)}><Icon name="thumbsDown" size={14} /></button>
      {asking && rating < 0 && (
        <form className="fb-note" onSubmit={(e) => { e.preventDefault(); void save(-1, comment); setAsking(false); }}>
          <input autoFocus value={comment} maxLength={2000} placeholder="Nima notoʻgʻri edi? (ixtiyoriy)"
            onChange={(e) => setComment(e.target.value)} />
          <button type="submit" className="ghost act">Yuborish</button>
        </form>
      )}
      {err && <span className="muted fb-err">{err}</span>}
    </>
  );
}

export function ChatView({ items, onDecide, onOpenFile, speaker, busy, onRetry, sessionId }: Props) {
  const [ratings, setRatings] = useState<Map<string, Rating>>(new Map());
  useEffect(() => {
    setRatings(new Map());
    if (!sessionId) return;
    let alive = true;
    api<{ answer: string; rating: number; comment: string }[]>(`/api/feedback/${sessionId}`)
      .then((rows) => { if (alive) setRatings(new Map(rows.map((r) => [r.answer.trim(), r]))); })
      .catch(() => { /* baholar yuklanmasa ham suhbat ishlayveradi */ });
    return () => { alive = false; };
  }, [sessionId]);

  const lastAssistant = items.map((i) => i.kind).lastIndexOf("assistant");
  const ref = useRef<HTMLElement>(null);
  const stick = useRef(true);

  useEffect(() => {
    const el = ref.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [items]);

  return (
    <section
      id="chat"
      ref={ref}
      onScroll={(e) => {
        const el = e.currentTarget;
        stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
      }}
    >
      <div id="messages">
        {items.map((it, idx) => {
          switch (it.kind) {
            case "user":
              return (
                <div key={it.key} className="msg user">
                  <div className="bubble">
                    {it.text}
                    {!!it.files?.length && (
                      <div className="bubble-files">
                        {it.files.map((f) => (
                          <button key={f} className="chip" onClick={() => onOpenFile(f)}>
                            <Icon name={fileIcon(f)} size={13} /> {f.split("/").pop()}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              );
            case "assistant":
              return (
                <div key={it.key} className="msg assistant">
                  <Markdown text={it.text} />
                  {!it.streaming && it.text.trim() && (
                    <div className="actions">
                      {speaker?.available && <SpeakButton k={String(it.key)} text={it.text} sp={speaker} />}
                      <CopyButton text={it.text} />
                      {sessionId && <FeedbackButtons key={`${sessionId}:${it.key}`} sessionId={sessionId} text={it.text} initial={ratings.get(it.text.trim())} />}
                      {idx === lastAssistant && !busy && onRetry && (
                        <button className="ghost act" title="Oxirgi savolni qayta yuborish" onClick={onRetry}><Icon name="refresh" size={14} /> Qayta soʻrash</button>
                      )}
                    </div>
                  )}
                </div>
              );
            case "tool":
              return <ToolCard key={it.key} item={it} onOpenFile={onOpenFile} />;
            case "approval":
              return <Approval key={it.key} item={it} onDecide={onDecide} />;
            case "error":
              return <div key={it.key} className="msg error"><Icon name="alert" /> {it.text}</div>;
          }
        })}
      </div>
    </section>
  );
}
