// Kontekst oʻlchagichi: halqa tokens/limit; 80% dan sariq, 95% dan qizil.
export function gaugeLevel(frac: number): "ok" | "warn" | "crit" {
  return frac >= 0.95 ? "crit" : frac >= 0.8 ? "warn" : "ok";
}

export function ContextGauge({ usage }: { usage: { tokens: number; limit: number } | null }) {
  if (!usage || usage.limit <= 0) return null;
  const frac = Math.min(1, Math.max(0, usage.tokens / usage.limit));
  const r = 8, c = 2 * Math.PI * r;
  const title = `Kontekst: ${usage.tokens.toLocaleString("uz")} / ${usage.limit.toLocaleString("uz")} token (${Math.round(frac * 100)}%)`;
  return (
    <span className={`gauge ${gaugeLevel(frac)}`} title={title} role="img" aria-label={title}>
      <svg width="22" height="22" viewBox="0 0 22 22">
        <circle cx="11" cy="11" r={r} fill="none" stroke="var(--border)" strokeWidth="3" />
        <circle cx="11" cy="11" r={r} fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round"
          strokeDasharray={`${c * frac} ${c}`} transform="rotate(-90 11 11)" />
      </svg>
      <span className="pct">{Math.round(frac * 100)}%</span>
    </span>
  );
}
