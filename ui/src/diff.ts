// Myers O(ND) satrma-satr farq (eng qisqa tahrir skripti).
export interface DiffLine { op: " " | "+" | "-"; line: string }

export const MAX_LINES = 2000; // oʻrtadagi a+b shundan oshsa — Myers oʻrniga "hammasi -, keyin hammasi +"
export const MAX_COST = 400;   // tahrir masofasi shundan oshsa ham

const naive = (a: string[], b: string[]): DiffLine[] => [
  ...a.map((line) => ({ op: "-" as const, line })),
  ...b.map((line) => ({ op: "+" as const, line })),
];

export function myersDiff(a: string[], b: string[]): DiffLine[] {
  // umumiy bosh/oxirni olib tashlab, faqat oʻrtasini solishtiramiz
  let lo = 0;
  while (lo < a.length && lo < b.length && a[lo] === b[lo]) lo++;
  let ea = a.length, eb = b.length;
  while (ea > lo && eb > lo && a[ea - 1] === b[eb - 1]) { ea--; eb--; }
  const head = a.slice(0, lo).map((line) => ({ op: " " as const, line }));
  const tail = a.slice(ea).map((line) => ({ op: " " as const, line }));
  return [...head, ...core(a.slice(lo, ea), b.slice(lo, eb)), ...tail];
}

function core(a: string[], b: string[]): DiffLine[] {
  const n = a.length, m = b.length, max = n + m;
  if (max > MAX_LINES) return naive(a, b);
  const off = max + 1;
  const v = new Array<number>(2 * max + 3).fill(0);
  const trace: number[][] = [];
  let found = false;
  for (let d = 0; d <= max && !found; d++) {
    if (d > MAX_COST) return naive(a, b);
    trace.push(v.slice());
    for (let k = -d; k <= d; k += 2) {
      let x = k === -d || (k !== d && v[off + k - 1] < v[off + k + 1]) ? v[off + k + 1] : v[off + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && a[x] === b[y]) { x++; y++; }
      v[off + k] = x;
      if (x >= n && y >= m) { found = true; break; }
    }
  }
  // orqaga yurib skriptni tiklash
  const rev: DiffLine[] = [];
  let x = n, y = m;
  for (let d = trace.length - 1; d >= 0; d--) {
    const t = trace[d];
    const k = x - y;
    const down = k === -d || (k !== d && t[off + k - 1] < t[off + k + 1]);
    const pk = down ? k + 1 : k - 1;
    const px = t[off + pk], py = px - pk;
    const mx = down ? px : px + 1;
    while (x > mx && y > mx - k) {
      rev.push({ op: " ", line: a[x - 1] }); x--; y--;
    }
    if (d > 0) {
      if (down) rev.push({ op: "+", line: b[y - 1] });
      else rev.push({ op: "-", line: a[x - 1] });
    }
    x = px; y = py;
  }
  const out = rev.reverse();
  // oʻqilishi uchun: har bir oʻzgarish blokida avval barcha "-", keyin "+"
  const res: DiffLine[] = [];
  for (let i = 0; i < out.length;) {
    if (out[i].op === " ") { res.push(out[i++]); continue; }
    const block: DiffLine[] = [];
    while (i < out.length && out[i].op !== " ") block.push(out[i++]);
    res.push(...block.filter((l) => l.op === "-"), ...block.filter((l) => l.op === "+"));
  }
  return res;
}
