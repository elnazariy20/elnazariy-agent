// "/" menyusi: ilova buyruqlari + skilllar (Claude'dagidek). Sof funksiyalar — vitest bilan sinaladi.

export interface SlashItem {
  name: string;          // "/" siz
  description: string;
  kind: "command" | "skill";
}

export const COMMANDS: SlashItem[] = [
  { name: "yangi", description: "Yangi suhbat ochish", kind: "command" },
  { name: "papka", description: "Ish papkasini almashtirish", kind: "command" },
  { name: "avto", description: "Ruxsat soʻramasdan bajarishni yoqish / oʻchirish", kind: "command" },
  { name: "mikrofon", description: "Ovoz bilan yozish (mikrofonni yoqish)", kind: "command" },
  { name: "ovozli", description: "Ovozli suhbat rejimi: avto-yuborish + javobni ovozda oʻqish", kind: "command" },
  { name: "sozlamalar", description: "Sozlamalar oynasi (model, asboblar, skilllar, MCP)", kind: "command" },
];

/** Matn "/so'z" ko'rinishida (bo'shliqsiz) bo'lsa — so'rov; aks holda null (menyu yopiq). */
export function slashQuery(text: string): string | null {
  const m = /^\/([^\s/]*)$/.exec(text);
  return m ? m[1].toLowerCase() : null;
}

export function slashItems(text: string, skills: { name: string; description: string }[]): SlashItem[] {
  const q = slashQuery(text);
  if (q === null) return [];
  const all: SlashItem[] = [...COMMANDS, ...skills.map((s) => ({ name: s.name, description: s.description, kind: "skill" as const }))];
  const hit = all.filter((i) => i.name.toLowerCase().includes(q) || (q.length > 1 && i.description.toLowerCase().includes(q)));
  const rank = (i: SlashItem) => (i.name.toLowerCase().startsWith(q) ? 0 : i.name.toLowerCase().includes(q) ? 1 : 2);
  return hit.sort((a, b) => rank(a) - rank(b) || (a.kind === b.kind ? 0 : a.kind === "command" ? -1 : 1));
}
