import { describe, expect, it } from "vitest";
import { groupSessions } from "./components/Sidebar";
import type { Session } from "./types";

const mk = (id: string, d: Date): Session =>
  ({ id, title: id, workspace: "w", source: "app", created_at: 0, updated_at: d.getTime() / 1000 });
const now = new Date(2026, 10, 25, 15, 0, 0); // chorshanba

describe("groupSessions", () => {
  it("mahalliy kun chegarasi: 00:00 da kecha/bugun", () => {
    const g = groupSessions([
      mk("a", new Date(2026, 10, 25, 0, 0, 0)),
      mk("b", new Date(2026, 10, 24, 23, 59, 59)),
      mk("c", new Date(2026, 10, 24, 0, 0, 0)),
      mk("d", new Date(2026, 10, 23, 23, 59, 59)),
    ], now);
    expect(g.map((x) => [x.label, x.items.map((s) => s.id)])).toEqual([
      ["Bugun", ["a"]], ["Kecha", ["b", "c"]], ["Shu hafta", ["d"]],
    ]);
  });
  it("shu hafta (dushanbadan) va oldinroq; boʻsh guruhlar tushiriladi", () => {
    const g = groupSessions([
      mk("m", new Date(2026, 10, 23, 0, 0, 0)), // dushanba
      mk("o", new Date(2026, 10, 22, 23, 0, 0)), // yakshanba — oldingi hafta
    ], now);
    expect(g.map((x) => x.label)).toEqual(["Shu hafta", "Oldinroq"]);
  });
  it("now son (ms) ham boʻladi", () => {
    expect(groupSessions([mk("a", now)], now.getTime())[0].label).toBe("Bugun");
  });
});
