import "katex/dist/katex.min.css";
import hljsDark from "highlight.js/styles/github-dark.css?inline";
import hljsLight from "highlight.js/styles/github.css?inline";
import "./styles.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";

// kod ranglari tizim mavzusiga mos (yorug'/qorong'i)
for (const [css, media] of [[hljsDark, "(prefers-color-scheme: dark)"], [hljsLight, "(prefers-color-scheme: light)"]]) {
  const style = document.createElement("style");
  style.media = media;
  style.textContent = css;
  document.head.append(style);
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
