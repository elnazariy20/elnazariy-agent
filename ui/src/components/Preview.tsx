import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { toSafeHtml } from "../markdown";
import { Icon, fileIcon } from "./Icon";

type PreviewData =
  | { kind: "table"; sheets: string[]; rows: unknown[][] }
  | { kind: "doc"; markdown: string }
  | { kind: "image"; url: string }
  | { kind: "text"; text: string }
  | { kind: "none" };

const cell = (v: unknown) => (v === null || v === undefined ? "" : String(v));

function Doc({ markdown }: { markdown: string }) {
  const html = useMemo(() => toSafeHtml(markdown), [markdown]); // toSafeHtml: XSS dan himoyalangan
  return <div className="md" dangerouslySetInnerHTML={{ __html: html }} />;
}

interface Props {
  sid: string;
  path: string;
  onClose: () => void;
  onOpenExternal: (path: string) => void;
}

export function Preview({ sid, path, onClose, onOpenExternal }: Props) {
  const [data, setData] = useState<PreviewData | null>(null);
  const [err, setErr] = useState("");
  const [sheet, setSheet] = useState<string | null>(null);

  useEffect(() => { setSheet(null); }, [sid, path]);
  useEffect(() => {
    let live = true;
    setData(null);
    setErr("");
    const q = `path=${encodeURIComponent(path)}${sheet ? `&sheet=${encodeURIComponent(sheet)}` : ""}`;
    api<PreviewData>(`/api/preview/${sid}?${q}`)
      .then((d) => { if (live) setData(d); })
      .catch((e: Error) => { if (live) setErr(e.message); });
    return () => { live = false; };
  }, [sid, path, sheet]);

  return (
    <aside id="preview" aria-label="Oldindan koʻrish">
      <header>
        <Icon name={fileIcon(path)} size={15} />
        <span className="pname" title={path}>{path.split(/[\\/]/).pop()}</span>
        <button className="ghost" onClick={() => onOpenExternal(path)} title="Dastur bilan ochish"><Icon name="folderOpen" size={14} /></button>
        <button className="ghost" onClick={onClose} title="Yopish"><Icon name="x" size={14} /></button>
      </header>
      <div className="pbody">
        {err && <div className="muted">{err}</div>}
        {!err && !data && <div className="muted"><Icon name="loader" size={14} spin /> Yuklanmoqda…</div>}
        {data?.kind === "none" && <div className="muted">Bu fayl turini koʻrsatib boʻlmaydi.</div>}
        {data?.kind === "image" && <img src={data.url} alt={path} />}
        {data?.kind === "text" && <pre className="ptext">{data.text}</pre>}
        {data?.kind === "doc" && <Doc markdown={data.markdown} />}
        {data?.kind === "table" && (
          <>
            {data.sheets.length > 1 && (
              <div className="sheets">
                {data.sheets.map((s) => (
                  <button key={s} className={(sheet ?? data.sheets[0]) === s ? "active" : ""} onClick={() => setSheet(s)}>{s}</button>
                ))}
              </div>
            )}
            <div className="ptable">
              <table>
                <tbody>
                  {data.rows.map((r, i) => (
                    <tr key={i}>{r.map((c, j) => (i === 0 ? <th key={j}>{cell(c)}</th> : <td key={j}>{cell(c)}</td>))}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </aside>
  );
}
