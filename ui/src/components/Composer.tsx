import { useEffect, useRef, useState } from "react";
import { type SlashItem, slashItems } from "../slash";
import type { MicState } from "../voice";
import { Icon, fileIcon } from "./Icon";

export interface Attachment {
  name: string;
  path: string; // ish papkasiga nisbiy (biriktirmalar/...)
}

interface Props {
  busy: boolean;
  disabled?: boolean;
  attachments: Attachment[];
  uploading: number;
  onSend: (text: string) => void;
  onStop: () => void;
  onPickFiles: (files: File[]) => void;
  onRemoveAttachment: (path: string) => void;
  focusKey?: string | null;
  skills: { name: string; description: string }[];
  onCommand: (name: string) => void;
  mic: MicState;
  onMic: () => void;
  onMicCancel: () => void;
  inject: { text: string; n: number } | null; // mikrofondan kelgan matn
}


function MicButton({ mic, onMic, disabled }: { mic: MicState; onMic: () => void; disabled?: boolean }) {
  const title = !mic.available ? (mic.problem || "Ovoz moduli oʻrnatilmagan")
    : mic.state === "listening" ? "Toʻxtatish va matnga aylantirish (Esc — bekor qilish)"
    : mic.state === "idle" ? "Ovoz bilan yozish: bosing, gapiring, yana bosing" : "Kuting…";
  const label = mic.state === "loading" || mic.state === "transcribing" ? <Icon name="loader" size={18} spin /> : <Icon name="mic" size={18} />;
  return (
    <button className={`ghost mic ${mic.state}`} title={title} onClick={onMic}
      disabled={disabled || !mic.available || mic.state === "loading" || mic.state === "transcribing"}
      style={mic.state === "listening" ? { ["--lvl" as string]: String(mic.level) } : undefined}>
      {label}
    </button>
  );
}

export function Composer(p: Props) {
  const [text, setText] = useState("");
  const [sel, setSel] = useState(0);
  const [menuClosed, setMenuClosed] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const listening = p.mic.state === "listening";

  useEffect(() => ref.current?.focus(), [p.focusKey]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 240) + "px";
    // scroll faqat matn maksimal balandlikdan oshganda (aks holda keraksiz strelkalar chiqadi)
    el.style.overflowY = el.scrollHeight > 240 ? "auto" : "hidden";
  }, [text]);
  useEffect(() => {
    if (!p.inject?.text) return;
    setText((t) => (t.trim() ? t.replace(/\s*$/, " ") : "") + p.inject!.text);
    setTimeout(() => ref.current?.focus(), 0);
  }, [p.inject?.n]);

  const items = menuClosed ? [] : slashItems(text, p.skills);
  useEffect(() => setSel(0), [text]);

  const choose = (it: SlashItem) => {
    if (it.kind === "skill") {
      setText(`/${it.name} `);
      setTimeout(() => ref.current?.focus(), 0);
    } else {
      setText("");
      p.onCommand(it.name);
    }
  };

  const canSend = (text.trim() || p.attachments.length) && !p.busy && !p.disabled && !p.uploading && p.mic.state === "idle";
  const submit = () => {
    if (!canSend) return;
    p.onSend(text.trim() || "Biriktirilgan faylni koʻrib chiq.");
    setText("");
  };

  return (
    <footer id="composer">
      {p.busy && <div id="status"><span className="dot" /> Elnazariy ishlayapti…</div>}
      {p.mic.state !== "idle" && (
        <div id="status" className="voice">
          {p.mic.state === "loading" && <><Icon name="loader" spin /> Mikrofon tayyorlanmoqda (model videokartaga yuklanmoqda)…</>}
          {listening && (
            <>
              <span className="rec" /> Gapiring… {p.mic.seconds.toFixed(0)} s
              {!p.mic.ready && <span className="muted">· nutq modeli tayyorlanmoqda</span>}
              <span className="meter"><span style={{ width: `${Math.round(p.mic.level * 100)}%` }} /></span>
              <button className="ghost" onClick={p.onMicCancel}>Bekor qilish</button>
            </>
          )}
          {p.mic.state === "transcribing" && <><Icon name="loader" spin /> Matnga aylantirilmoqda…</>}
        </div>
      )}
      {(p.attachments.length > 0 || p.uploading > 0) && (
        <div className="attachments">
          {p.attachments.map((a) => (
            <span key={a.path} className="chip" title={a.path}>
              <Icon name={fileIcon(a.name)} size={13} /> {a.name}
              <button className="ghost" onClick={() => p.onRemoveAttachment(a.path)} aria-label="olib tashlash"><Icon name="x" size={12} /></button>
            </span>
          ))}
          {p.uploading > 0 && <span className="chip muted"><Icon name="loader" size={13} spin /> yuklanmoqda…</span>}
        </div>
      )}
      <div className="row">
        {items.length > 0 && (
          <div className="slash-menu" role="listbox">
            {items.map((it, i) => (
              <div key={it.kind + it.name} role="option" aria-selected={i === sel}
                className={`slash-item ${i === sel ? "on" : ""}`}
                onMouseEnter={() => setSel(i)}
                onMouseDown={(e) => { e.preventDefault(); choose(it); }}>
                <span className="slash-name">/{it.name}</span>
                <span className="slash-desc">{it.description}</span>
                <span className="slash-kind">{it.kind === "skill" ? "skill" : ""}</span>
              </div>
            ))}
          </div>
        )}
        <button className="ghost attach" title="Fayl yoki rasm biriktirish (yoki oynaga sudrab tashlang)"
          onClick={() => fileRef.current?.click()} disabled={p.disabled}><Icon name="paperclip" size={18} /></button>
        <input ref={fileRef} type="file" multiple hidden
          onChange={(e) => { p.onPickFiles(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
        <textarea
          ref={ref}
          rows={1}
          value={text}
          placeholder="Xabar yozing… (/ — buyruq va skilllar, mikrofon — ovoz bilan, Enter — yuborish, Shift+Enter — yangi qator)"
          onChange={(e) => { setText(e.target.value); setMenuClosed(false); }}
          onPaste={(e) => {
            const files = Array.from(e.clipboardData.files);
            if (files.length) { e.preventDefault(); p.onPickFiles(files); } // skrinshotni Ctrl+V bilan qo'yish
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape" && listening) { e.preventDefault(); p.onMicCancel(); return; }
            if (items.length) {
              if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => (s + 1) % items.length); return; }
              if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => (s - 1 + items.length) % items.length); return; }
              if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey)) { e.preventDefault(); choose(items[sel]); return; }
              if (e.key === "Escape") { e.preventDefault(); setMenuClosed(true); return; }
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        <MicButton mic={p.mic} onMic={p.onMic} disabled={p.busy || p.disabled} />
        {p.busy ? (
          <button className="danger" onClick={p.onStop}><Icon name="stop" size={14} /> Toʻxtatish</button>
        ) : (
          <button className="primary" onClick={submit} disabled={!canSend}><Icon name="send" size={15} /> Yuborish</button>
        )}
      </div>
    </footer>
  );
}
