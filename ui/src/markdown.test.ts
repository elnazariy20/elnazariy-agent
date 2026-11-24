import { describe, expect, it } from "vitest";
import { escapeHtml, toSafeHtml } from "./markdown";

describe("escapeHtml", () => {
  it("maxsus belgilarni ekranlaydi", () => {
    expect(escapeHtml(`<a href="x">'&'</a>`)).toBe("&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
  });
});

describe("toSafeHtml — xavfsizlik", () => {
  it("modeldan kelgan xom HTML bajarilmaydi", () => {
    const html = toSafeHtml(`Salom <img src=x onerror="alert(1)"> va <script>alert(2)</script>`);
    expect(html).not.toContain("<img");
    expect(html).not.toContain("<script");
    expect(html).toContain("&lt;img");
  });

  it("blok HTML ham ekranlanadi", () => {
    const html = toSafeHtml(`<div onclick="x()">blok</div>\n\nmatn`);
    expect(html).not.toContain("<div");
  });

  it("havolalar bosiladigan <a> emas, javascript: ishlamaydi", () => {
    const html = toSafeHtml(`[bos](javascript:alert(1)) va [sayt](https://misol.uz)`);
    expect(html).not.toContain("<a ");
    expect(html).toContain('class="link"');
    expect(html).toContain("bos");
  });

  it("tashqi rasmlar yuklanmaydi", () => {
    const html = toSafeHtml(`![logo](https://yomon.uz/x.png)`);
    expect(html).not.toContain("<img");
    expect(html).toContain("[rasm: logo]");
  });
});

describe("toSafeHtml — formatlash", () => {
  it("markdown: qalin, jadval, ro'yxat", () => {
    const html = toSafeHtml(`**qalin**\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- bir\n- ikki`);
    expect(html).toContain("<strong>qalin</strong>");
    expect(html).toContain("<table>");
    expect(html).toContain("<li>bir</li>");
  });

  it("inline va blok formulalar KaTeX bilan chiziladi", () => {
    const html = toSafeHtml(`Natija $x_1 = 2$ va\n\n$$\\int_0^1 x^2 dx = \\frac{1}{3}$$`);
    expect(html).toContain("katex");
    expect(html).toContain("katex-display");
    expect(html).not.toContain("<em>1"); // x_1 markdown kursivga aylanmadi
  });

  it("noto'g'ri formula dasturni yiqitmaydi", () => {
    expect(() => toSafeHtml(`$\\frac{1}{$`)).not.toThrow();
  });

  it("kod bloki ranglanadi va ekranlanadi", () => {
    const html = toSafeHtml("```python\nprint('<b>')\n```");
    expect(html).toContain("hljs");
    expect(html).not.toContain("<b>");
  });

  it("o'zbek va kirill matn saqlanadi", () => {
    expect(toSafeHtml("oʻzbek gʻisht Ўзбек")).toContain("oʻzbek gʻisht Ўзбек");
  });
});
