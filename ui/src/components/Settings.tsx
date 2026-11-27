import { useEffect, useState } from "react";
import { api, desktop } from "../api";
import type { SkillInfo, ToolInfo } from "../types";
import { Icon } from "./Icon";

type Tab = "model" | "tools" | "skills" | "mcp";
const RISK: Record<string, string> = { read: "oʻqish", write: "yozish", exec: "bajarish" };

interface Props {
  home: string;
  model: string;
  canChangeModel: boolean;
  onChooseModel: (name: string) => void;
  onClose: () => void;
}

function ModelTab({ model, canChangeModel, onChooseModel }: Pick<Props, "model" | "canChangeModel" | "onChooseModel">) {
  const [data, setData] = useState<{ models: { name: string; size_gb: number }[]; error?: string } | null>(null);
  useEffect(() => { api("/api/models").then(setData).catch((e) => setData({ models: [], error: e.message })); }, []);
  if (!data) return <p className="muted">Yuklanmoqda…</p>;
  return (
    <>
      <p className="muted">{data.error ?? "Oʻrnatilgan Ollama modellari. Tanlangan model joriy suhbatda ishlatiladi."}</p>
      {data.models.map((m) => (
        <div className="model-row" key={m.name}>
          <span>{m.name} · {m.size_gb} GB</span>
          <button disabled={m.name === model || !canChangeModel} onClick={() => onChooseModel(m.name)}>
            {m.name === model ? <><Icon name="check" /> Tanlangan</> : "Tanlash"}
          </button>
        </div>
      ))}
    </>
  );
}

function ToolsTab() {
  const [tools, setTools] = useState<ToolInfo[]>([]);
  useEffect(() => { api<ToolInfo[]>("/api/tools").then(setTools).catch(() => setTools([])); }, []);
  return (
    <table>
      <thead><tr><th>Asbob</th><th>Xavf</th><th>Manba</th><th>Tavsif</th></tr></thead>
      <tbody>
        {tools.map((t) => (
          <tr key={t.name}>
            <td><code>{t.name}</code></td>
            <td><span className={`badge ${t.risk}`}>{RISK[t.risk] ?? t.risk}</span></td>
            <td>{t.source}</td>
            <td className="muted">{t.description}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function SkillsTab({ home }: { home: string }) {
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  useEffect(() => { api<SkillInfo[]>("/api/skills").then(setSkills).catch(() => setSkills([])); }, []);
  const dir = `${home}\\skills`;
  return (
    <>
      <p className="muted">Oʻz skillingiz: {dir}\&lt;nom&gt;\SKILL.md (frontmatter: name, description).</p>
      {desktop() && <button onClick={() => desktop()!.open_path(dir)}><Icon name="folderOpen" /> Skilllar papkasini ochish</button>}
      <table><tbody>
        {skills.map((s) => (
          <tr key={s.name}><td><b>{s.name}</b></td><td className="muted">{s.description}</td></tr>
        ))}
      </tbody></table>
    </>
  );
}

function McpTab() {
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  const [status, setStatus] = useState<Record<string, string>>({});
  useEffect(() => {
    api<{ text: string }>("/api/mcp").then((d) => setText(d.text)).catch(() => {});
    api<Record<string, string>>("/api/mcp/status").then(setStatus).catch(() => setStatus({}));
  }, []);
  const save = async () => {
    try {
      await api("/api/mcp", { method: "PUT", body: { text } });
      setMsg("Saqlandi (server qayta ishga tushganda kuchga kiradi)");
    } catch (e) {
      setMsg(`Xato: ${(e as Error).message}`);
    }
  };
  return (
    <>
      <p className="muted">MCP serverlari (Claude bilan bir xil format).</p>
      {Object.entries(status).map(([n, s]) => (
        <div key={n} className="mcp-st"><span className={`sdot ${s === "ulangan" ? "on" : "off"}`} /> {n}: {s}</div>
      ))}
      <textarea id="mcp-text" spellCheck={false} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="row-end"><span className="muted">{msg}</span><button className="primary" onClick={save}>Saqlash</button></div>
    </>
  );
}

export function Settings(p: Props) {
  const [tab, setTab] = useState<Tab>("model");
  const tabs: [Tab, string][] = [["model", "Model"], ["tools", "Asboblar"], ["skills", "Skilllar"], ["mcp", "MCP"]];
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && p.onClose()}>
      <div className="sheet">
        <header><h2>Sozlamalar</h2><button className="ghost" onClick={p.onClose} aria-label="yopish"><Icon name="x" size={18} /></button></header>
        <nav className="tabs">
          {tabs.map(([k, label]) => (
            <button key={k} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>{label}</button>
          ))}
        </nav>
        <div className="tab">
          {tab === "model" && <ModelTab model={p.model} canChangeModel={p.canChangeModel} onChooseModel={p.onChooseModel} />}
          {tab === "tools" && <ToolsTab />}
          {tab === "skills" && <SkillsTab home={p.home} />}
          {tab === "mcp" && <McpTab />}
        </div>
      </div>
    </div>
  );
}
