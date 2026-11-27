import { describe, expect, it } from "vitest";
import { chatReducer, initialChat, type ChatState } from "./chat";

const run = (events: any[], start: ChatState = initialChat): ChatState =>
  events.reduce<ChatState>((s, e) => chatReducer(s, e), start);

describe("chatReducer", () => {
  it("oqim matni bitta assistant xabariga yig'iladi, done yakuniy matnni qo'yadi", () => {
    const s = run([
      { type: "user_echo", text: "salom" },
      { type: "text", text: "Sal" },
      { type: "text", text: "om" },
      { type: "done", text: "Salom!" },
    ]);
    expect(s.items.map((i) => i.kind)).toEqual(["user", "assistant"]);
    expect(s.items[1]).toMatchObject({ kind: "assistant", text: "Salom!", streaming: false });
    expect(s.busy).toBe(false);
  });

  it("user_echo busy ni yoqadi", () => {
    expect(run([{ type: "user_echo", text: "x" }]).busy).toBe(true);
  });

  it("asbob kartasi start→end bo'yicha yangilanadi, matn asbobdan oldin saqlanadi", () => {
    const s = run([
      { type: "user_echo", text: "oʻqi" },
      { type: "text", text: "Avval oʻqiyman" },
      { type: "tool_start", id: "t1", name: "read_file", args: { path: "a.py" } },
      { type: "tool_end", id: "t1", name: "read_file", ok: true, output: "print(1)", files: ["a.py"] },
      { type: "text", text: "Tayyor" },
      { type: "done", text: "Tayyor" },
    ]);
    expect(s.items.map((i) => i.kind)).toEqual(["user", "assistant", "tool", "assistant"]);
    expect(s.items[2]).toMatchObject({ kind: "tool", status: "ok", output: "print(1)", files: ["a.py"] });
    expect(s.items[1]).toMatchObject({ text: "Avval oʻqiyman" });
  });

  it("muvaffaqiyatsiz asbob fail holatida", () => {
    const s = run([
      { type: "tool_start", id: "t1", name: "x", args: {} },
      { type: "tool_end", id: "t1", name: "x", ok: false, output: "Xato", files: [] },
    ]);
    expect(s.items[0]).toMatchObject({ status: "fail" });
  });

  it("ruxsat so'rovi va qaror", () => {
    let s = run([{ type: "approval", id: "a1", tool: "run_command", summary: "dir" }]);
    expect(s.items[0]).toMatchObject({ kind: "approval", decided: null });
    s = chatReducer(s, { type: "local_decided", id: "a1", allow: true });
    expect(s.items[0]).toMatchObject({ decided: true });
  });

  it("xato busy ni o'chiradi va oqimni yopadi", () => {
    const s = run([{ type: "user_echo", text: "x" }, { type: "text", text: "yarim" }, { type: "error", message: "Ollama ishlamayapti" }]);
    expect(s.busy).toBe(false);
    expect(s.items.at(-1)).toMatchObject({ kind: "error", text: "Ollama ishlamayapti" });
    expect(s.items[1]).toMatchObject({ streaming: false });
  });

  it("todo va settings", () => {
    const s = run([
      { type: "todo", items: [{ text: "a", status: "bajarildi" }] },
      { type: "settings", auto_approve: true, model: "qwen3.5:4b" },
    ]);
    expect(s.todo).toHaveLength(1);
    expect(s.auto).toBe(true);
    expect(s.model).toBe("qwen3.5:4b");
  });

  it("history xabarlardan kartalarni tiklaydi", () => {
    const s = chatReducer(initialChat, {
      type: "history", busy: false, auto_approve: false, model: "m",
      messages: [
        { role: "user", content: "a.py ni oʻqi" },
        { role: "assistant", content: "", tool_calls: [{ function: { name: "read_file", arguments: { path: "a.py" } } }] },
        { role: "tool", tool_name: "read_file", content: "print(1)" },
        { role: "assistant", content: "Tayyor" },
        { role: "user", content: "yoz" },
        { role: "assistant", content: "", tool_calls: [{ function: { name: "write_file", arguments: {} } }] },
        { role: "tool", tool_name: "write_file", content: "Foydalanuvchi tomonidan rad etildi." },
      ],
    });
    expect(s.items.map((i) => i.kind)).toEqual(["user", "tool", "assistant", "user", "tool"]);
    expect(s.items[1]).toMatchObject({ name: "read_file", status: "ok", output: "print(1)" });
    expect(s.items[4]).toMatchObject({ status: "fail" });
    expect(s.model).toBe("m");
  });

  it("biriktirilgan fayllar foydalanuvchi xabarida ko'rinadi", () => {
    const s = run([{ type: "user_echo", text: "bu nima?", files: ["biriktirmalar/r.png"] }]);
    expect(s.items[0]).toMatchObject({ kind: "user", text: "bu nima?", files: ["biriktirmalar/r.png"] });
  });

  it("tarixdagi rasmlar fayl nomi bilan tiklanadi", () => {
    const s = chatReducer(initialChat, {
      type: "history", busy: false, auto_approve: false, model: "m",
      messages: [{ role: "user", content: "x", images: ["D:\\ish\\biriktirmalar\\r.png"] }],
    });
    expect(s.items[0]).toMatchObject({ kind: "user", files: ["r.png"] });
  });

  it("noma'lum hodisa holatni o'zgartirmaydi", () => {
    expect(chatReducer(initialChat, { type: "nimadir" } as any)).toBe(initialChat);
  });
});

describe("approval danger", () => {
  it("approval elementi danger maydonini saqlaydi", () => {
    const s = chatReducer(initialChat, { type: "approval", id: "a2", tool: "run_command", summary: "x", danger: true });
    expect(s.items[0]).toMatchObject({ kind: "approval", danger: true });
    const t = chatReducer(initialChat, { type: "approval", id: "a3", tool: "write_file", summary: "y" });
    expect(t.items[0]).toMatchObject({ danger: false });
  });

  it("no_always maydoni noAlways sifatida saqlanadi", () => {
    const s = chatReducer(initialChat, { type: "approval", id: "a4", tool: "delete_path", summary: "x", no_always: true });
    expect(s.items[0]).toMatchObject({ kind: "approval", noAlways: true });
  });
});

describe("usage", () => {
  it("usage hodisasi kontekst holatini saqlaydi, reset tozalaydi", () => {
    const s = chatReducer(initialChat, { type: "usage", tokens: 1200, limit: 8192 });
    expect(s.usage).toEqual({ tokens: 1200, limit: 8192 });
    expect(initialChat.usage).toBeNull();
    expect(chatReducer(s, { type: "reset" }).usage).toBeNull();
  });
});

describe("jarayon qatori", () => {
  it("asbob va harness bosqichini koʻrsatadi, tugagach tozalaydi", () => {
    let s = chatReducer(initialChat, { type: "user_echo", text: "x.py yoz" });
    expect(s.phase).toBe("Oʻylayapti");
    s = chatReducer(s, { type: "tool_start", id: "1", name: "write_file", args: { path: "x.py" } });
    expect(s.phase).toBe("Yozyapti: write_file — x.py");
    expect(s.steps).toBe(1);
    s = chatReducer(s, { type: "step", text: "Tekshiruv: kod hali ishga tushirilmagan" });
    expect(s.phase).toContain("Tekshiruv");
    s = chatReducer(s, { type: "done", text: "Tayyor" });
    expect(s.phase).toBe("");
  });
});
