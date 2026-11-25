import { useEffect, useRef, useState } from "react";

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
}

const IMAGE = /\.(png|jpe?g|webp|gif|bmp)$/i;

export function Composer(p: Props) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => ref.current?.focus(), [p.focusKey]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 240) + "px";
    // scroll faqat matn maksimal balandlikdan oshganda (aks holda keraksiz strelkalar chiqadi)
    el.style.overflowY = el.scrollHeight > 240 ? "auto" : "hidden";
  }, [text]);

  const canSend = (text.trim() || p.attachments.length) && !p.busy && !p.disabled && !p.uploading;
  const submit = () => {
    if (!canSend) return;
    p.onSend(text.trim() || "Biriktirilgan faylni koʻrib chiq.");
    setText("");
  };

  return (
    <footer id="composer">
      {p.busy && <div id="status"><span className="dot" /> Elnazariy ishlayapti…</div>}
      {(p.attachments.length > 0 || p.uploading > 0) && (
        <div className="attachments">
          {p.attachments.map((a) => (
            <span key={a.path} className="chip" title={a.path}>
              {IMAGE.test(a.name) ? "🖼" : "📎"} {a.name}
              <button className="ghost" onClick={() => p.onRemoveAttachment(a.path)} aria-label="olib tashlash">✕</button>
            </span>
          ))}
          {p.uploading > 0 && <span className="chip muted">⏳ yuklanmoqda…</span>}
        </div>
      )}
      <div className="row">
        <button className="ghost attach" title="Fayl yoki rasm biriktirish (yoki oynaga sudrab tashlang)"
          onClick={() => fileRef.current?.click()} disabled={p.disabled}>📎</button>
        <input ref={fileRef} type="file" multiple hidden
          onChange={(e) => { p.onPickFiles(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
        <textarea
          ref={ref}
          rows={1}
          value={text}
          placeholder="Xabar yozing… (Enter — yuborish, Shift+Enter — yangi qator, faylni shu yerga tashlang)"
          onChange={(e) => setText(e.target.value)}
          onPaste={(e) => {
            const files = Array.from(e.clipboardData.files);
            if (files.length) { e.preventDefault(); p.onPickFiles(files); } // skrinshotni Ctrl+V bilan qo'yish
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        {p.busy ? (
          <button className="danger" onClick={p.onStop}>Toʻxtatish</button>
        ) : (
          <button className="primary" onClick={submit} disabled={!canSend}>Yuborish</button>
        )}
      </div>
    </footer>
  );
}
