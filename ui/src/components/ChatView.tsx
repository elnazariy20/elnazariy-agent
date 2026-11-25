import { memo, useEffect, useMemo, useRef } from "react";
import type { Item } from "../chat";
import { toSafeHtml } from "../markdown";
import type { TodoItem } from "../types";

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
          <span className={`st ${item.status}`} />
          <span className="name">{item.name}</span>
          <span className="args">{argsSummary(item.args)}</span>
        </summary>
        {item.output !== undefined && <pre>{item.output}</pre>}
      </details>
      {!!item.files?.length && (
        <div className="files">
          {item.files.map((f) => (
            <button key={f} onClick={() => onOpenFile(f)}>📄 {f}</button>
          ))}
        </div>
      )}
    </div>
  );
}

function Approval({ item, onDecide }: { item: Extract<Item, { kind: "approval" }>; onDecide: (id: string, allow: boolean) => void }) {
  return (
    <div className="msg approval">
      <b>Ruxsat soʻralmoqda: {item.tool}</b>
      <pre>{item.summary}</pre>
      <div className="row-start">
        {item.decided === null ? (
          <>
            <button className="primary" onClick={() => onDecide(item.id, true)}>✓ Ruxsat</button>
            <button className="danger" onClick={() => onDecide(item.id, false)}>✕ Rad etish</button>
          </>
        ) : (
          <span className="muted">{item.decided ? "✓ Ruxsat berildi" : "✕ Rad etildi"}</span>
        )}
      </div>
    </div>
  );
}

export function TodoPanel({ todo }: { todo: TodoItem[] }) {
  if (!todo.length || todo.every((t) => t.status === "bajarildi")) return null;
  const mark = { kutilmoqda: "☐", bajarilmoqda: "◐", bajarildi: "☑" };
  return (
    <div id="todo-panel">
      <b>Reja</b>
      {todo.map((t, i) => (
        <div key={i} className={`i ${t.status}`}>{mark[t.status]} {t.text}</div>
      ))}
    </div>
  );
}

interface Props {
  items: Item[];
  onDecide: (id: string, allow: boolean) => void;
  onOpenFile: (f: string) => void;
}

export function ChatView({ items, onDecide, onOpenFile }: Props) {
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
                            {/\.(png|jpe?g|webp|gif|bmp)$/i.test(f) ? "🖼" : "📎"} {f.split("/").pop()}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              );
            case "assistant":
              return <div key={it.key} className="msg assistant"><Markdown text={it.text} /></div>;
            case "tool":
              return <ToolCard key={it.key} item={it} onOpenFile={onOpenFile} />;
            case "approval":
              return <Approval key={it.key} item={it} onDecide={onDecide} />;
            case "error":
              return <div key={it.key} className="msg error">✗ {it.text}</div>;
          }
        })}
      </div>
    </section>
  );
}
