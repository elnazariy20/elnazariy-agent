import { useMemo } from "react";
import { myersDiff, type DiffLine } from "../diff";

export const DIFF_MAX = 40;
const CONTEXT = 3;

const lines = (s: string): string[] => (s === "" ? [] : s.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n"));

export type Row = DiffLine | { op: "gap"; n: number };

/** Oʻzgarishlar atrofida ±ctx qator; uzun oʻzgarmagan qismlar bitta "…" qatoriga yigʻiladi. */
export function hunks(diff: DiffLine[], ctx = CONTEXT): Row[] {
  const near = new Array<boolean>(diff.length).fill(false);
  diff.forEach((d, i) => {
    if (d.op === " ") return;
    for (let k = Math.max(0, i - ctx); k <= Math.min(diff.length - 1, i + ctx); k++) near[k] = true;
  });
  const out: Row[] = [];
  for (let i = 0; i < diff.length;) {
    if (near[i]) { out.push(diff[i++]); continue; }
    let j = i;
    while (j < diff.length && !near[j]) j++;
    out.push({ op: "gap", n: j - i });
    i = j;
  }
  return out;
}

/** edit_file (old/new) va write_file (content) uchun koʻrsatiladigan qatorlar; boshqa asbob — null. */
function build(name: string, args: Record<string, unknown>): { rows: Row[]; more: number } | null {
  if (name === "write_file" && typeof args.content === "string") {
    const all = lines(args.content);
    const rows: Row[] = all.slice(0, DIFF_MAX).map((line) => ({ op: "+" as const, line }));
    return { rows, more: all.length - rows.length };
  }
  if (name === "edit_file" && typeof args.old === "string" && typeof args.new === "string") {
    const h = hunks(myersDiff(lines(args.old), lines(args.new)));
    return { rows: h.slice(0, DIFF_MAX), more: Math.max(0, h.length - DIFF_MAX) };
  }
  return null;
}

export function DiffView({ name, args }: { name: string; args: Record<string, unknown> }) {
  const res = useMemo(() => build(name, args), [name, args]);
  if (!res || res.rows.length === 0) return null;
  return (
    <div className="diff" role="group" aria-label="Oʻzgarishlar">
      {res.rows.map((d, i) =>
        d.op === "gap" ? (
          <div key={i} className="dl more">… {d.n} qator oʻzgarmagan</div>
        ) : (
          <div key={i} className={`dl ${d.op === "+" ? "add" : d.op === "-" ? "del" : "ctx"}`}>
            <span className="op">{d.op}</span><span className="tx">{d.line || " "}</span>
          </div>
        ))}
      {res.more > 0 && <div className="dl more">… yana {res.more} qator</div>}
    </div>
  );
}
