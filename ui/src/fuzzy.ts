// Ketma-ket qism-satr (subsequence) moslik: palitra qidiruvi uchun.
const isBoundary = (t: string, i: number) => i === 0 || /[\s\-_/.]/.test(t[i - 1]);

/** Mos harf +1, oldingisidan keyin darhol +3, soʻz boshi +5; bosh harf farqi eʼtiborsiz.
 *  Barcha moslashuvlar ichidan eng yuqori ball (DP); qism-satr boʻlsa hech qachon null emas. */
export function fuzzyScore(query: string, text: string): number | null {
  const q = [...query.toLowerCase().replace(/\s+/g, "")];
  const t = text.toLowerCase();
  if (q.length === 0) return 0;
  const NEG = -1;
  // prev[j]: oldingi harf t[j] da tugagan eng yaxshi ball (NEG — mumkin emas)
  let prev: number[] = [];
  for (let i = 0; i < q.length; i++) {
    const cur = new Array<number>(t.length).fill(NEG);
    let best = NEG; // max prev[k], k <= j-2
    for (let j = 0; j < t.length; j++) {
      if (j >= 2 && i > 0) best = Math.max(best, prev[j - 2]);
      if (t[j] !== q[i]) continue;
      const own = 1 + (isBoundary(t, j) ? 5 : 0);
      if (i === 0) { cur[j] = own; continue; }
      const adj = j >= 1 && prev[j - 1] >= 0 ? prev[j - 1] + 3 : NEG;
      const base = Math.max(best, adj);
      if (base >= 0) cur[j] = base + own;
    }
    prev = cur;
  }
  const m = Math.max(...prev, NEG);
  return m >= 0 ? m : null;
}

export function fuzzyFilter<T>(q: string, items: T[], key: (item: T) => string): T[] {
  if (!q.trim()) return items;
  return items
    .map((item, i) => ({ item, i, s: fuzzyScore(q, key(item)) }))
    .filter((x): x is { item: T; i: number; s: number } => x.s !== null)
    .sort((a, b) => b.s - a.s || a.i - b.i)
    .map((x) => x.item);
}
