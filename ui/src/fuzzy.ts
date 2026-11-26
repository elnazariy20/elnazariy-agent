// Ketma-ket qism-satr (subsequence) moslik: palitra qidiruvi uchun.
const isBoundary = (t: string, i: number) => i === 0 || /[\s\-_/.]/.test(t[i - 1]);

/** Mos harf +1, oldingisidan keyin darhol +3, soʻz boshi +5; bosh harf farqi eʼtiborsiz; mos kelmasa null. */
export function fuzzyScore(query: string, text: string): number | null {
  const q = query.toLowerCase().replace(/\s+/g, "");
  const t = text.toLowerCase();
  let score = 0;
  let pos = 0;
  let prev = -2;
  for (const ch of q) {
    // soʻz boshidagi mos harf bor boʻlsa shuni afzal koʻramiz, boʻlmasa birinchi uchragani
    let at = -1;
    for (let i = pos; i < t.length; i++) {
      if (t[i] !== ch) continue;
      if (at < 0) at = i;
      if (isBoundary(t, i) || i === prev + 1) { at = i; break; }
    }
    if (at < 0) return null;
    score += 1 + (at === prev + 1 ? 3 : 0) + (isBoundary(t, at) ? 5 : 0);
    prev = at;
    pos = at + 1;
  }
  return score;
}

export function fuzzyFilter<T>(q: string, items: T[], key: (item: T) => string): T[] {
  if (!q.trim()) return items;
  return items
    .map((item, i) => ({ item, i, s: fuzzyScore(q, key(item)) }))
    .filter((x): x is { item: T; i: number; s: number } => x.s !== null)
    .sort((a, b) => b.s - a.s || a.i - b.i)
    .map((x) => x.item);
}
