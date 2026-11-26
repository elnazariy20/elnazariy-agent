# Task 11 report: usage event + zamonaviy terminal

## Implemented
- events.Usage(tokens, limit) type "usage"; Agent(fixed_tokens=0) emits Usage before every model call
  (estimate_tokens(trimmed history) + fixed_tokens, limit = settings.num_ctx; system prompt not double counted
  since fixed already contains it). runtime passes fixed_prompt_tokens. Server forwards via event.to_json();
  history frame also gained `stt_model` (for banner).
- terminal.py: render_banner (ROUNDED panel), `⏺ name(args)` cyan / `  ⎿  ` dim|red, render_diff (<=20 lines + "…yana N qator")
  shown for edit_file, spinner `✻ verb… Ns · Esc — toʻxtatish` (Oʻylayapti/Tahlil qilyapti/Yozyapti),
  rule lines above/below input, toolbar `  avto: … (Shift+Tab) · kontekst P% · /yordam` (>=80 yellow, >=95 red),
  make_key_bindings (Shift+Tab=BackTab -> `command avto`), EscWatcher (Windows msvcrt thread -> `command stop`,
  paused during approval menu), glyphs_for(encoding) ASCII fallback, ensure_utf8(stdout/stderr) in run_terminal.
- Task 4 approval menu and Task 10 reminder printing untouched.

## TDD
RED: `pytest tests/test_terminal.py tests/test_loop.py` -> `12 failed, 39 passed` (ImportError for render_banner,
render_diff, toolbar_fragments, make_key_bindings, glyphs_for, ensure_utf8; usage 0 == 2; etc.).
GREEN: same command after impl + existing-test updates -> all pass; full suite
`1281 passed in 104.89s`. Existing tests adjusted for the new leading "usage" event (test_loop x3, test_server x1)
and toolbar_text signature.
Ruff: no new violations in changed files (2 pre-existing RUF059 left in test_terminal.py).

## Manual render (Console record, UTF-8)
```
┌───────────────────────────────────────────────┐
│ ✦ Elnazariy v0.9.0 · qwen3.5:4b · stt: stt-uz │
│   D:\Projects\demo                            │
└───────────────────────────────────────────────┘
⏺ edit_file(a.py, x = 1, x = 2)
  ⎿  Tahrirlandi: a.py
     @@ -1 +1 @@
     -x = 1
     +x = 2

  avto: oʻchiq (Shift+Tab) · kontekst 79% · /yordam
```
Also confirmed real bug: without reconfigure a cp1251 console raised UnicodeEncodeError on `✦` (now ensure_utf8).
Interactive `elnazariy terminal` not launched (would block).

## Concerns
- EscWatcher swallows keystrokes typed while the model is working (kbhit/getwch cannot peek); Windows only.
- Esc/Shift+Tab/ruler not exercised in a real TTY here.

## Fix round 1
- I1: EscWatcher now buffers typed printable chars (backspace edits, Enter/control ignored, \x00/\xe0 prefix consumes the
  second code), injectable kbhit/getwch, `step()` testable; buffer passed as `default=` to the next `prompt_async`.
- stop(): `join(0.2)` via `asyncio.to_thread` in wait_turn finally.
- send_avto/send_stop module-level helpers (task refs kept, done-callback swallows ConnectionClosed-type errors);
  used by Shift+Tab and Esc.
- Usage estimate now `estimate_tokens(messages[1:]) + fixed` (includes context() message).
- Tests added: esc buffering, paused no-consume, send helpers (incl. send error), usage includes context.
- Run: `pytest tests/test_terminal.py tests/test_loop.py` -> 55 passed; tests/test_server.py 42 passed.
  Ruff: no new violations (counts lower than baseline); LF verified (0 CR).
