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

describe("fuzzyScore: qism-satr hech qachon null emas", () => {
  it("soʻz boshi afzalligi yagona mos kelishni oʻtkazib yubormaydi", () => {
    expect(fuzzyScore("ab", "cab a")).not.toBeNull();
  });
  it("tasodifiy qism-satrlar", () => {
    let seed = 3;
    const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
    for (let t = 0; t < 300; t++) {
      const text = Array.from({ length: 1 + Math.floor(rnd() * 14) }, () => "ab c"[Math.floor(rnd() * 4)]).join("");
      const q = [...text].filter(() => rnd() < 0.4).join("").replace(/ /g, "");
      expect(fuzzyScore(q, text), `${q} in ${text}`).not.toBeNull();
    }
  });
});
