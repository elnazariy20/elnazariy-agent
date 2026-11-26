import { useMemo } from "react";
import { myersDiff, type DiffLine } from "../diff";

export const DIFF_MAX = 40;

const lines = (s: string): string[] => (s === "" ? [] : s.replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n"));

/** edit_file (old/new) va write_file (content) argumentlaridan farq; boshqa asbob uchun null. */
export function diffFromArgs(name: string, args: Record<string, unknown>): DiffLine[] | null {
  if (name === "edit_file" && typeof args.old === "string" && typeof args.new === "string") {
    return myersDiff(lines(args.old), lines(args.new));
  }
  if (name === "write_file" && typeof args.content === "string") {
    return lines(args.content).map((line) => ({ op: "+" as const, line }));
  }
  return null;
}

export function DiffView({ name, args }: { name: string; args: Record<string, unknown> }) {
  const diff = useMemo(() => diffFromArgs(name, args), [name, args]);
  if (!diff || diff.length === 0) return null;
  const shown = diff.slice(0, DIFF_MAX);
  return (
    <div className="diff" role="group" aria-label="Oʻzgarishlar">
      {shown.map((d, i) => (
        <div key={i} className={`dl ${d.op === "+" ? "add" : d.op === "-" ? "del" : "ctx"}`}>
          <span className="op">{d.op}</span><span className="tx">{d.line || " "}</span>
        </div>
      ))}
      {diff.length > shown.length && <div className="dl more">… yana {diff.length - shown.length} qator</div>}
    </div>
  );
}
