import { useEffect, useMemo, useRef, useState } from "react";
import { fuzzyFilter } from "../fuzzy";
import { Icon, type IconName } from "./Icon";

export interface PaletteItem {
  id: string;
  label: string;
  hint?: string;
  group: "Buyruqlar" | "Suhbatlar" | "Skilllar";
  icon: IconName;
  run: () => void;
}

export function Palette({ items, onClose }: { items: PaletteItem[]; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [idx, setIdx] = useState(0);
  const listRef = useRef<HTMLUListElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const shown = useMemo(() => fuzzyFilter(q, items, (i) => i.label).slice(0, 50), [q, items]);

  useEffect(() => { setIdx(0); }, [q]);
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>("li.on")?.scrollIntoView?.({ block: "nearest" });
  }, [idx]);

  const choose = (it: PaletteItem | undefined) => {
    if (!it) return;
    onClose();
    it.run();
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setIdx((i) => Math.min(i + 1, shown.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setIdx((i) => Math.max(i - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); choose(shown[idx]); }
    else if (e.key === "Escape") { e.preventDefault(); onClose(); }
  };

  return (
    <div className="overlay palette-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="palette" role="dialog" aria-label="Buyruqlar palitrasi" onKeyDown={onKey}
        onMouseDown={(e) => { if (!(e.target instanceof HTMLInputElement)) { e.preventDefault(); inputRef.current?.focus(); } }}>
        <div className="palette-input">
          <Icon name="search" size={16} />
          <input ref={inputRef} autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Suhbat, buyruq yoki skill qidiring…" />
          <kbd>Esc</kbd>
        </div>
        <ul ref={listRef}>
          {shown.map((it, i) => (
            <li key={it.id} className={i === idx ? "on" : ""} onMouseEnter={() => setIdx(i)} onClick={() => choose(it)}>
              <Icon name={it.icon} size={15} />
              <span className="pl">{it.label}</span>
              {it.hint && <span className="ph">{it.hint}</span>}
              <span className="pg">{it.group}</span>
            </li>
          ))}
          {shown.length === 0 && <li className="empty muted">Hech narsa topilmadi</li>}
        </ul>
      </div>
    </div>
  );
}
