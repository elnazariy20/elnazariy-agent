import { describe, expect, it } from "vitest";
import { slashItems, slashQuery } from "./slash";

const skills = [
  { name: "bag-topish", description: "Koddagi xatoni topish va tuzatish" },
  { name: "excel-tahlil", description: "Katta jadvallarni tahlil qilish" },
];

describe("slash menyu", () => {
  it("faqat '/' bilan boshlanib bo'shliqsiz bo'lsa ochiladi", () => {
    expect(slashQuery("/")).toBe("");
    expect(slashQuery("/ba")).toBe("ba");
    expect(slashQuery("salom /ba")).toBeNull();
    expect(slashQuery("/bag-topish vazifa")).toBeNull();
    expect(slashQuery("")).toBeNull();
  });

  it("'/' — barcha buyruqlar va skilllar, buyruqlar oldin", () => {
    const items = slashItems("/", skills);
    expect(items.some((i) => i.name === "yangi" && i.kind === "command")).toBe(true);
    expect(items.some((i) => i.name === "bag-topish" && i.kind === "skill")).toBe(true);
    expect(items[0].kind).toBe("command");
  });

  it("nom bo'yicha filtrlaydi, boshidan mos kelgani birinchi", () => {
    const items = slashItems("/ex", skills);
    expect(items[0].name).toBe("excel-tahlil");
    expect(slashItems("/bag", skills).map((i) => i.name)).toEqual(["bag-topish"]);
  });

  it("tavsif bo'yicha ham topadi", () => {
    expect(slashItems("/jadval", skills).map((i) => i.name)).toContain("excel-tahlil");
  });

  it("hech narsa mos kelmasa bo'sh", () => {
    expect(slashItems("/zzzz", skills)).toEqual([]);
  });
});
