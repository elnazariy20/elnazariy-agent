// Model javobini XAVFSIZ HTML ga aylantirish: xom HTML ekranlanadi, havolalar bosilmaydi,
// tashqi rasmlar yuklanmaydi, formulalar KaTeX, kod highlight.js bilan — hammasi satr sifatida (DOM'siz).
import hljs from "highlight.js/lib/common";
import katex from "katex";
import { marked, Renderer } from "marked";

export function escapeHtml(s: string): string {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string,
  );
}

const renderer = new Renderer();
renderer.html = (html: string) => escapeHtml(html);
renderer.link = (href: string, _title: string | null | undefined, text: string) =>
  `<span class="link" title="${escapeHtml(href ?? "")}">${text}</span>`;
renderer.image = (href: string, _title: string | null, text: string) =>
  `<span class="muted">[rasm: ${escapeHtml(text || href || "")}]</span>`;
renderer.code = (code: string, info: string | undefined) => {
  const lang = (info || "").trim().split(/\s+/)[0];
  let body: string;
  try {
    body = lang && hljs.getLanguage(lang) ? hljs.highlight(code, { language: lang }).value : hljs.highlightAuto(code).value;
  } catch {
    body = escapeHtml(code);
  }
  return `<pre><code class="hljs${lang ? " language-" + escapeHtml(lang) : ""}">${body}</code></pre>`;
};

const MATH = /\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$[^$\n]+?\$/g;
const CODE = /(```[\s\S]*?```|`[^`\n]*`)/g;

function renderMath(src: string): string {
  const display = src.startsWith("$$") || src.startsWith("\\[");
  const tex = display ? src.slice(2, -2) : src.startsWith("\\(") ? src.slice(2, -2) : src.slice(1, -1);
  return katex.renderToString(tex, { displayMode: display, throwOnError: false, output: "html" });
}

export function toSafeHtml(text: string): string {
  const store: string[] = [];
  // formulalarni markdowndan himoyalash (x_1 kursivga aylanmasin); kod ichiga tegilmaydi
  const protectedText = (text || "")
    .split(CODE)
    .map((part, i) =>
      i % 2 ? part : part.replace(MATH, (m) => { store.push(m); return `@@MATH${store.length - 1}@@`; }),
    )
    .join("");
  const html = marked.parse(protectedText, { renderer, gfm: true, breaks: true, async: false }) as string;
  return html.replace(/@@MATH(\d+)@@/g, (_, i) => renderMath(store[Number(i)]));
}
