import { useEffect, useState } from "react";
import { baseName } from "../api";
import type { Session } from "../types";
import { Icon, type IconName } from "./Icon";

const SOURCE_ICON: Record<string, IconName | undefined> = { terminal: "terminal", jarvis: "mic" };

interface Props {
  sessions: Session[];
  currentId: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  onOpenFolder: () => void;
  onRename: (s: Session) => void;
  onDelete: (s: Session) => void;
  onSettings: () => void;
  onShutdown: () => void;
}

export function Sidebar(p: Props) {
  const [q, setQ] = useState("");
  const [menu, setMenu] = useState<{ x: number; y: number; s: Session } | null>(null);

  useEffect(() => {
    const close = () => setMenu(null);
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);

  const shown = p.sessions.filter((s) => !q || s.title.toLowerCase().includes(q.toLowerCase()));

  return (
    <aside id="sidebar">
      <div className="brand"><span className="logo"><Icon name="logo" size={20} /></span> Elnazariy</div>
      <button className="primary" onClick={p.onNew}><Icon name="plus" /> Yangi suhbat</button>
      <button onClick={p.onOpenFolder}><Icon name="folderOpen" /> Papka ochish</button>
      <div className="search"><Icon name="search" size={14} /><input type="search" placeholder="Suhbatlarni qidirish…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <ul id="sessions">
        {shown.map((s) => (
          <li
            key={s.id}
            className={s.id === p.currentId ? "active" : ""}
            onClick={() => p.onSelect(s.id)}
            onContextMenu={(e) => { e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, s }); }}
            title={s.workspace}
          >
            <div className="t">{s.title}</div>
            <div className="s">{SOURCE_ICON[s.source] && <Icon name={SOURCE_ICON[s.source]!} size={12} />}<Icon name="folder" size={12} /> {baseName(s.workspace)}</div>
          </li>
        ))}
        {shown.length === 0 && <li className="empty muted">Suhbat yoʻq</li>}
      </ul>
      <div className="sidebar-foot">
        <button className="ghost" onClick={p.onSettings}><Icon name="settings" /> Sozlamalar</button>
        <button className="ghost danger-text" onClick={p.onShutdown} title="Serverni toʻxtatib, xotirani boʻshatish"><Icon name="power" /> Oʻchirish</button>
      </div>
      {menu && (
        <div id="ctxmenu" style={{ left: menu.x, top: menu.y }}>
          <button onClick={() => p.onRename(menu.s)}><Icon name="pencil" /> Qayta nomlash</button>
          <button className="danger-text" onClick={() => p.onDelete(menu.s)}><Icon name="trash" /> Oʻchirish</button>
        </div>
      )}
    </aside>
  );
}
