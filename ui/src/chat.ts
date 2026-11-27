// Suhbat holati: serverdan keladigan hodisalar → ekrandagi elementlar (sof funksiya, testlanadi).
import type { HistoryMessage, ServerEvent, TodoItem } from "./types";

export type Item =
  | { kind: "user"; key: number; text: string; files?: string[] }
  | { kind: "assistant"; key: number; text: string; streaming: boolean }
  | {
      kind: "tool"; key: number; id: string | null; name: string; args: Record<string, unknown>;
      status: "run" | "ok" | "fail"; output?: string; files?: string[];
    }
  | { kind: "approval"; key: number; id: string; tool: string; summary: string; danger?: boolean; noAlways?: boolean; decided: boolean | null }
  | { kind: "error"; key: number; text: string };

export interface ChatState {
  items: Item[];
  busy: boolean;
  todo: TodoItem[];
  auto: boolean;
  model: string;
  seq: number;
  usage: { tokens: number; limit: number } | null;
  phase: string; // agent hozir nima qilyapti (jarayon qatori)
  steps: number; // shu navbatdagi asbob chaqiruvlari soni
}

export const initialChat: ChatState = { items: [], busy: false, todo: [], auto: false, model: "", seq: 0, usage: null, phase: "", steps: 0 };

export type ChatAction = ServerEvent | { type: "local_decided"; id: string; allow: boolean } | { type: "reset" };

const PHASES: [RegExp, string][] = [
  [/^(read_file|list_dir|glob|grep|word_read|excel_read|pdf_read|data_profile|wiki_read|wiki_search)/, "Oʻqiyapti"],
  [/^(write_file|edit_file|word_write|excel_write|pptx_write|make_dir)/, "Yozyapti"],
  [/^(run_tests|lint)/, "Tekshiryapti"],
  [/^(run_python|run_command)/, "Ishga tushiryapti"],
  [/^delegate/, "Yordamchi agent ishlayapti"],
];

export function phaseOf(tool: string, args: Record<string, unknown> = {}): string {
  const hit = PHASES.find(([re]) => re.test(tool));
  const target = String(args.path ?? args.command ?? args.pattern ?? "").slice(0, 60);
  return `${hit ? hit[1] : "Ishlayapti"}: ${tool}${target ? ` — ${target}` : ""}`;
}

const FAIL_PREFIX = /^(Xato|Foydalanuvchi tomonidan rad|Nomaʼlum asbob)/;

function closeStream(items: Item[]): Item[] {
  const last = items[items.length - 1];
  if (last && last.kind === "assistant" && last.streaming) {
    return [...items.slice(0, -1), { ...last, streaming: false }];
  }
  return items;
}

function fromHistory(messages: HistoryMessage[]): { items: Item[]; seq: number } {
  const items: Item[] = [];
  const pending: number[] = [];
  let seq = 0;
  for (const m of messages) {
    if (m.role === "user") {
      const files = (m.images ?? []).map((p) => p.split(/[\\/]/).pop() || p);
      items.push({ kind: "user", key: seq++, text: m.content, ...(files.length ? { files } : {}) });
    }
    else if (m.role === "assistant") {
      if (m.content) items.push({ kind: "assistant", key: seq++, text: m.content, streaming: false });
      for (const c of m.tool_calls ?? []) {
        pending.push(items.length);
        items.push({ kind: "tool", key: seq++, id: null, name: c.function.name, args: c.function.arguments ?? {}, status: "run" });
      }
    } else if (m.role === "tool") {
      const idx = pending.shift();
      if (idx !== undefined) {
        const card = items[idx];
        if (card.kind === "tool") {
          items[idx] = { ...card, status: FAIL_PREFIX.test(m.content || "") ? "fail" : "ok", output: m.content };
        }
      }
    }
  }
  return { items, seq };
}

type NewItem = Item extends infer T ? (T extends Item ? Omit<T, "key"> : never) : never;

export function chatReducer(state: ChatState, ev: ChatAction): ChatState {
  const push = (item: NewItem, items = state.items): ChatState => ({
    ...state, items: [...items, { ...item, key: state.seq } as Item], seq: state.seq + 1,
  });

  switch (ev.type) {
    case "reset":
      return initialChat;
    case "history": {
      const { items, seq } = fromHistory(ev.messages);
      return { ...state, items, seq, busy: ev.busy, auto: ev.auto_approve, model: ev.model, todo: [] };
    }
    case "user_echo":
      return {
        ...push({ kind: "user", text: ev.text, ...(ev.files?.length ? { files: ev.files } : {}) }, closeStream(state.items)),
        busy: true,
        phase: "Oʻylayapti",
        steps: 0,
      };
    case "text": {
      const last = state.items[state.items.length - 1];
      if (last && last.kind === "assistant" && last.streaming) {
        return { ...state, items: [...state.items.slice(0, -1), { ...last, text: last.text + ev.text }] };
      }
      return push({ kind: "assistant", text: ev.text, streaming: true });
    }
    case "tool_start":
      return {
        ...push({ kind: "tool", id: ev.id, name: ev.name, args: ev.args ?? {}, status: "run" }, closeStream(state.items)),
        phase: phaseOf(ev.name, ev.args ?? {}),
        steps: state.steps + 1,
      };
    case "step":
      return { ...state, phase: ev.text };
    case "tool_end":
      return {
        ...state,
        items: state.items.map((it) =>
          it.kind === "tool" && it.id === ev.id
            ? { ...it, status: ev.ok ? "ok" : "fail", output: ev.output, files: ev.files }
            : it,
        ),
      };
    case "approval":
      return push({ kind: "approval", id: ev.id, tool: ev.tool, summary: ev.summary, danger: !!ev.danger, noAlways: !!ev.no_always, decided: null }, closeStream(state.items));
    case "local_decided":
      return {
        ...state,
        items: state.items.map((it) => (it.kind === "approval" && it.id === ev.id ? { ...it, decided: ev.allow } : it)),
      };
    case "todo":
      return { ...state, todo: ev.items };
    case "done": {
      const last = state.items[state.items.length - 1];
      if (last && last.kind === "assistant" && last.streaming) {
        return { ...state, busy: false, phase: "", items: [...state.items.slice(0, -1), { ...last, text: ev.text || last.text, streaming: false }] };
      }
      return ev.text ? { ...push({ kind: "assistant", text: ev.text, streaming: false }), busy: false, phase: "" } : { ...state, busy: false, phase: "" };
    }
    case "error":
      return { ...push({ kind: "error", text: ev.message }, closeStream(state.items)), busy: false, phase: "" };
    case "usage":
      return { ...state, usage: { tokens: ev.tokens, limit: ev.limit } };
    case "settings":
      return { ...state, auto: ev.auto_approve, model: ev.model };
    default:
      return state;
  }
}
