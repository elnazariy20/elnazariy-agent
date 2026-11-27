import { describe, expect, it } from "vitest";
import { myersDiff } from "./diff";

const L = (s: string) => s.split("");
const dist = (d: { op: string }[]) => d.filter((x) => x.op !== " ").length;

describe("myersDiff", () => {
  it("bir xil — hammasi probel", () => {
    expect(myersDiff(["a", "b"], ["a", "b"])).toEqual([{ op: " ", line: "a" }, { op: " ", line: "b" }]);
  });
  it("bitta qator almashgan: - keyin +", () => {
    expect(myersDiff(["a", "b", "c"], ["a", "X", "c"])).toEqual([
      { op: " ", line: "a" }, { op: "-", line: "b" }, { op: "+", line: "X" }, { op: " ", line: "c" },
    ]);
  });
  it("boʻsh eski — hammasi +, boʻsh yangi — hammasi -", () => {
    expect(myersDiff([], ["x", "y"])).toEqual([{ op: "+", line: "x" }, { op: "+", line: "y" }]);
    expect(myersDiff(["x"], [])).toEqual([{ op: "-", line: "x" }]);
    expect(myersDiff([], [])).toEqual([]);
  });
  it("tahrir masofasi minimal (ABCABBA -> CBABAC = 5)", () => {
    const d = myersDiff(L("ABCABBA"), L("CBABAC"));
    expect(dist(d)).toBe(5);
    expect(d.filter((x) => x.op !== "+").map((x) => x.line).join("")).toBe("ABCABBA");
    expect(d.filter((x) => x.op !== "-").map((x) => x.line).join("")).toBe("CBABAC");
  });
  it("tasodifiy kiritishda ikkala tomonni aniq tiklaydi", () => {
    let seed = 7;
    const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
    for (let t = 0; t < 200; t++) {
      const a = Array.from({ length: Math.floor(rnd() * 9) }, () => "abc"[Math.floor(rnd() * 3)]);
      const b = Array.from({ length: Math.floor(rnd() * 9) }, () => "abc"[Math.floor(rnd() * 3)]);
      const d = myersDiff(a, b);
      expect(d.filter((x) => x.op !== "+").map((x) => x.line)).toEqual(a);
      expect(d.filter((x) => x.op !== "-").map((x) => x.line)).toEqual(b);
    }
  });
  it("katta kiritishda tez zaxira (hammasi -, keyin +) va ikki tomon tiklanadi", () => {
    const a = Array.from({ length: 3000 }, (_, i) => `a${i}`);
    const b = Array.from({ length: 3000 }, (_, i) => `b${i}`);
    const t0 = Date.now();
    const d = myersDiff(a, b);
    expect(Date.now() - t0).toBeLessThan(500);
    expect(d.filter((x) => x.op !== "+").map((x) => x.line)).toEqual(a);
    expect(d.filter((x) => x.op !== "-").map((x) => x.line)).toEqual(b);
  });
  it("umumiy bosh/oxir saqlanadi", () => {
    const a = ["x", ...Array.from({ length: 2500 }, (_, i) => `a${i}`), "z"];
    const d = myersDiff(a, ["x", "q", "z"]);
    expect(d[0]).toEqual({ op: " ", line: "x" });
    expect(d.at(-1)).toEqual({ op: " ", line: "z" });
  });
});
