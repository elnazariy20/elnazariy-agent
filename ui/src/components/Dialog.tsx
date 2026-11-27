import { useEffect, useRef, useState } from "react";

export interface DialogRequest {
  title: string;
  text?: string;
  value?: string | null; // null — faqat tasdiqlash (input yo'q)
  resolve: (v: string | boolean | null) => void;
}

export function Dialog({ req, onClose }: { req: DialogRequest; onClose: () => void }) {
  const [value, setValue] = useState(req.value ?? "");
  const ref = useRef<HTMLInputElement>(null);
  const hasInput = req.value !== null;
  useEffect(() => ref.current?.focus(), []);

  const finish = (ok: boolean) => {
    req.resolve(ok ? (hasInput ? value.trim() || null : true) : null);
    onClose();
  };

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && finish(false)}>
      <div className="dialog">
        <h3>{req.title}</h3>
        {req.text && <p className="muted">{req.text}</p>}
        {hasInput && (
          <input
            ref={ref}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") finish(true);
              if (e.key === "Escape") finish(false);
            }}
          />
        )}
        <div className="row-end">
          <button onClick={() => finish(false)}>Bekor qilish</button>
          <button className="primary" onClick={() => finish(true)}>OK</button>
        </div>
      </div>
    </div>
  );
}
