import { describe, expect, it } from "vitest";
import { hunks } from "./components/DiffView";
import { myersDiff } from "./diff";

describe("hunks", () => {
  it("uzun oʻzgarmagan qism yigʻiladi, oʻzgarish atrofi qoladi", () => {
    const a = Array.from({ length: 100 }, (_, i) => `l${i}`);
    const b = [...a];
    b[60] = "X";
    const h = hunks(myersDiff(a, b));
    expect(h.length).toBeLessThan(20);
    expect(h.some((r) => r.op === "-")).toBe(true);
    expect(h[0]).toEqual({ op: "gap", n: 57 });
  });
});
