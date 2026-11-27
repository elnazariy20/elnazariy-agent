export type Source = "app" | "terminal" | "jarvis";

export interface Session {
  id: string;
  title: string;
  workspace: string;
  source: Source;
  created_at: number;
  updated_at: number;
}

export interface TodoItem {
  text: string;
  status: "kutilmoqda" | "bajarilmoqda" | "bajarildi";
}

export interface HistoryMessage {
  role: "user" | "assistant" | "tool";
  content: string;
  images?: string[];
  tool_name?: string;
  tool_calls?: { function: { name: string; arguments: Record<string, unknown> } }[];
}

// Serverdan keladigan hodisalar (elnazariy/agent/events.py bilan mos)
export type ServerEvent =
  | { type: "history"; messages: HistoryMessage[]; busy: boolean; auto_approve: boolean; model: string; session?: Session }
  | { type: "user_echo"; text: string; files?: string[] }
  | { type: "text"; text: string }
  | { type: "thinking"; text: string }
  | { type: "tool_start"; id: string; name: string; args: Record<string, unknown> }
  | { type: "tool_end"; id: string; name: string; ok: boolean; output: string; files: string[] }
  | { type: "approval"; id: string; tool: string; summary: string; danger?: boolean; no_always?: boolean }
  | { type: "todo"; items: TodoItem[] }
  | { type: "step"; text: string }
  | { type: "done"; text: string }
  | { type: "error"; message: string }
  | { type: "settings"; auto_approve: boolean; model: string }
  | { type: "usage"; tokens: number; limit: number };

export type GlobalEvent =
  | { type: "session_created"; session: Session }
  | { type: "session_updated"; session: Session }
  | { type: "session_deleted"; id: string }
  | { type: "focus_session"; id: string }
  | { type: "server_shutdown" }
  | { type: "reminder"; id: string; text: string; due: number; late: boolean };

export interface ToolInfo {
  name: string;
  description: string;
  risk: "read" | "write" | "exec";
  source: string;
}

export interface SkillInfo {
  name: string;
  description: string;
  path: string;
}
