import "katex/dist/katex.min.css";
import hljsDark from "highlight.js/styles/github-dark.css?inline";
import hljsLight from "highlight.js/styles/github.css?inline";
import "./styles.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { applyTheme, loadTheme } from "./theme";

// kod ranglari mavzuga mos (yorug'/qorong'i); media ni applyTheme boshqaradi
for (const [css, kind] of [[hljsDark, "dark"], [hljsLight, "light"]]) {
  const style = document.createElement("style");
  style.dataset.hljs = kind;
  style.textContent = css;
  document.head.append(style);
}
applyTheme(loadTheme());

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
