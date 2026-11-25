// Lokal server bilan aloqa (faqat shu kompyuter: same-origin).
export async function api<T = any>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const r = await fetch(path, {
    method: opts.method ?? "GET",
    headers: opts.body !== undefined ? { "Content-Type": "application/json" } : {},
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((data as any).detail || `Xato ${r.status}`);
  return data as T;
}

export const wsUrl = (path: string) => `ws://${location.host}${path}`;

interface DesktopBridge {
  pick_folder(): Promise<string | null>;
  open_path(path: string): Promise<boolean>;
  quit(): Promise<void>;
}

export function desktop(): DesktopBridge | null {
  return ((window as any).pywebview?.api as DesktopBridge) ?? null;
}

export const baseName = (p: string) => (p || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p;

export function joinPath(dir: string, rel: string): string {
  const sep = dir.includes("\\") ? "\\" : "/";
  return dir.replace(/[\\/]+$/, "") + sep + rel.replace(/[\\/]/g, sep);
}
