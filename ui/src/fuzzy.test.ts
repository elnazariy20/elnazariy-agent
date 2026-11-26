import { describe, expect, it } from "vitest";
import { fuzzyFilter, fuzzyScore } from "./fuzzy";

describe("fuzzyScore", () => {
  it("qism-satr mos kelsa ball, kelmasa null", () => {
    expect(fuzzyScore("ys", "Yangi suhbat")).not.toBeNull();
    expect(fuzzyScore("ys", "Sozlamalar")).toBeNull();
  });
  it("soʻz boshi va ketma-ketlik yuqoriroq ball beradi", () => {
    expect(fuzzyScore("ys", "Yangi suhbat")!).toBeGreaterThan(fuzzyScore("ys", "Aysh")!);
    expect(fuzzyScore("yan", "Yangi")!).toBeGreaterThan(fuzzyScore("yan", "Bayan")!);
  });
  it("bosh harf farqi eʼtiborsiz, boʻsh soʻrov mos", () => {
    expect(fuzzyScore("YANGI", "yangi suhbat")).toBe(fuzzyScore("yangi", "Yangi suhbat"));
    expect(fuzzyScore("", "x")).toBe(0);
  });
  it("fuzzyFilter ball boʻyicha kamayish", () => {
    const items = [{ n: "Aysh" }, { n: "Yangi suhbat" }, { n: "Sozlamalar" }];
    expect(fuzzyFilter("ys", items, (i) => i.n).map((i) => i.n)).toEqual(["Yangi suhbat", "Aysh"]);
    expect(fuzzyFilter("", items, (i) => i.n)).toHaveLength(3);
  });
});
