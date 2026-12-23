# Elnazariy — offline AI agent

[![CI](https://github.com/elnazariy20/elnazariy-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/elnazariy20/elnazariy-agent/actions/workflows/ci.yml)

🇺🇿 [O'zbekcha](README.uz.md)

A personal AI agent that runs entirely on a laptop. It uses a 4B model through Ollama and works in both a terminal and a desktop window, in Uzbek.

![App window](docs/app.png)

## Why it is interesting

Small local models make mistakes. Most of the work here is the engineering around the model that makes it useful and safe on a 4 GB GPU.

- **Tools instead of guessing.** Maths goes to SymPy, large tables to DuckDB, documents to Word, Excel and PDF libraries.
- **Guard.** Every PowerShell command and Python snippet is parsed before it runs. Destructive actions are blocked.
- **Undo.** Files are copied before each write or delete, so one request restores them.
- **Permissions.** Writes and commands ask first. Risky actions ask even in auto mode.
- **Local only.** The server listens on 127.0.0.1 and checks Origin and Host.

## Evaluation

The repository includes an evaluation suite that runs the real model on everyday tasks. Results on an RTX 2050 laptop (4 GB VRAM), 2 December 2026:

| | qwen3.5:4b | qwen3.5:9b |
|---|---|---|
| Speed | about 31 tokens/s | about 4.8 tokens/s |
| Tasks passed | 28 of 33, then 33 of 33 after fixes and re-runs | 6 of 6 attempted, then ran out of memory |

The 4B model was chosen because it matched the larger one on the shared tasks and was 6.7 times faster. Full notes are in [`evals/`](evals/).

## Architecture

```mermaid
flowchart LR
  U[Terminal / desktop app] --> S[Local FastAPI server]
  S --> L[Agent loop]
  L <--> M[Ollama model]
  L --> G[Guard and permissions]
  G --> T[Tools: files, data, office, maths, code, RAG, MCP]
  T --> C[Checkpoints and undo]
```

**Stack:** Python, FastAPI, WebSocket, Ollama, DuckDB, SymPy, MCP · React, TypeScript, Vite

## Run

Windows, Python 3.11+, [Ollama](https://ollama.com):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
elnazariy
```

Tests: `python -m pytest -q` (about 1,400 tests) and `npm test` in `ui/`.

## Author

**Elnazar Sharopov** · [GitHub](https://github.com/elnazariy20) · [elnazariy.uz](https://elnazariy.uz) · [Telegram](https://t.me/al_elnazariy_20)
