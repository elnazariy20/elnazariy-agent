import { memo, useEffect, useMemo, useRef } from "react";
import type { Item } from "../chat";
import { toSafeHtml } from "../markdown";
import type { TodoItem } from "../types";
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
  return (
    <div className="msg toolwrap">
      <details className="tool" open={item.status === "fail"}>
        <summary>
          <span className={`st ${item.status}`}>{item.status === "run" ? <Icon name="loader" size={14} spin /> : item.status === "ok" ? <Icon name="circleCheck" size={14} /> : <Icon name="alert" size={14} />}</span>
          <span className="name">{item.name}</span>
          <span className="args">{argsSummary(item.args)}</span>
        </summary>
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
            {!item.danger && <button onClick={() => onDecide(item.id, true, true)}><Icon name="zap" /> Shu suhbatda doim</button>}
            <button className="danger" onClick={() => onDecide(item.id, false, false)}><Icon name="x" /> Rad etish</button>
          </>
        ) : (
          <span className="muted">{item.decided ? <><Icon name="check" /> Ruxsat berildi</> : <><Icon name="x" /> Rad etildi</>}</span>
        )}
      </div>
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
}

function SpeakButton({ k, text, sp }: { k: string; text: string; sp: Speaker }) {
  const state = sp.loading === k ? <Icon name="loader" size={15} spin /> : sp.playing === k ? <Icon name="stop" size={15} /> : <Icon name="volume" size={15} />;
  return (
    <button className="ghost speak" title={sp.playing === k ? "Toʻxtatish" : "Ovozda oʻqib berish"}
      onClick={() => sp.speak(k, text)}>{state}</button>
  );
}

export function ChatView({ items, onDecide, onOpenFile, speaker }: Props) {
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
        {items.map((it) => {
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
                  {speaker?.available && !it.streaming && it.text.trim() && <SpeakButton k={String(it.key)} text={it.text} sp={speaker} />}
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
