import { useEffect, useRef, useState } from "react";

interface Props {
  busy: boolean;
  disabled?: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  focusKey?: string | null;
}

export function Composer({ busy, disabled, onSend, onStop, focusKey }: Props) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => ref.current?.focus(), [focusKey]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 240) + "px";
    // scroll faqat matn maksimal balandlikdan oshganda (aks holda keraksiz strelkalar chiqadi)
    el.style.overflowY = el.scrollHeight > 240 ? "auto" : "hidden";
  }, [text]);

  const submit = () => {
    const t = text.trim();
    if (!t || busy || disabled) return;
    onSend(t);
    setText("");
  };

  return (
    <footer id="composer">
      {busy && <div id="status"><span className="dot" /> Elnazariy ishlayapti…</div>}
      <div className="row">
        <textarea
          ref={ref}
          rows={1}
          value={text}
          placeholder="Xabar yozing… (Enter — yuborish, Shift+Enter — yangi qator)"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        {busy ? (
          <button className="danger" onClick={onStop}>Toʻxtatish</button>
        ) : (
          <button className="primary" onClick={submit} disabled={!text.trim() || disabled}>Yuborish</button>
        )}
      </div>
    </footer>
  );
}
