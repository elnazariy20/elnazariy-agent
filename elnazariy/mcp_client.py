"""MCP mijozi: ~/.elnazariy/mcp.json (Claude bilan bir xil format) dagi stdio serverlarni ulaydi
va ularning asboblarini mcp__<server>__<asbob> nomi bilan reestrga qo'shadi."""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from elnazariy.tools.registry import Registry, ToolResult

RISKS = ("read", "write", "exec")


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


@dataclass
class _Conn:
    name: str
    risk: str
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    session: object = None
    tools: list = field(default_factory=list)
    error: str | None = None


class McpManager:
    def __init__(self, config_path: Path, registry: Registry):
        self.config_path = Path(config_path)
        self.registry = registry
        self._conns: dict[str, _Conn] = {}
        self._status: dict[str, str] = {}
        self._registered: list[str] = []

    def status(self) -> dict[str, str]:
        return dict(self._status)

    def _load(self) -> dict:
        if not self.config_path.is_file():
            return {}
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._status["mcp.json"] = "xato: JSON notoʻgʻri"
            return {}
        servers = data.get("mcpServers", {}) if isinstance(data, dict) else {}
        return servers if isinstance(servers, dict) else {}

    async def _run(self, conn: _Conn, cfg: dict) -> None:
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        env = {**os.environ, **{str(k): str(v) for k, v in cfg["env"].items()}} if cfg.get("env") else None
        params = StdioServerParameters(command=str(cfg["command"]), args=[str(a) for a in cfg.get("args", [])], env=env)
        try:
            with open(os.devnull, "w") as errlog:
                async with stdio_client(params, errlog=errlog) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        conn.tools = (await session.list_tools()).tools
                        conn.session = session
                        conn.ready.set()
                        await conn.stop.wait()
        except asyncio.CancelledError:
            raise
        except BaseException as e:  # noqa: BLE001 — anyio ExceptionGroup ham shu yerga tushadi
            inner = e
            while isinstance(inner, BaseExceptionGroup) and inner.exceptions:
                inner = inner.exceptions[0]
            conn.error = f"{type(inner).__name__}: {inner}"
        finally:
            conn.ready.set()

    def _register(self, conn: _Conn) -> None:
        for t in conn.tools:
            name = f"mcp__{safe_name(conn.name)}__{safe_name(t.name)}"
            session, tool_name = conn.session, t.name

            async def handler(args: dict, _s=session, _n=tool_name) -> ToolResult:
                res = await _s.call_tool(_n, args)
                text = "\n".join(c.text for c in res.content if getattr(c, "text", None) is not None)
                if res.isError:
                    return ToolResult(False, text or "MCP asbobi xato qaytardi")
                return ToolResult(True, text)

            schema = t.inputSchema or {"type": "object", "properties": {}}
            self.registry.add_external(name, (t.description or t.name).strip(), schema, conn.risk, handler)
            self._registered.append(name)

    async def start(self, timeout: float = 30.0) -> None:
        for name, cfg in self._load().items():
            if not isinstance(cfg, dict) or not cfg.get("command"):
                self._status[name] = "xato: command koʻrsatilmagan"
                continue
            risk = cfg.get("risk", "exec") if cfg.get("risk", "exec") in RISKS else "exec"
            conn = _Conn(name, risk)
            conn.task = asyncio.create_task(self._run(conn, cfg))
            self._conns[name] = conn
        for name, conn in self._conns.items():
            try:
                await asyncio.wait_for(conn.ready.wait(), timeout)
            except asyncio.TimeoutError:
                conn.error = f"{timeout:g} s da javob bermadi"
                conn.task.cancel()
            if conn.error or conn.session is None:
                self._status[name] = f"xato: {conn.error or 'ulanmadi'}"
            else:
                self._register(conn)
                self._status[name] = "ulangan"

    async def stop(self) -> None:
        for name in self._registered:
            self.registry.remove(name)
        self._registered.clear()
        for conn in self._conns.values():
            conn.stop.set()
        tasks = [c.task for c in self._conns.values() if c.task]
        if tasks:
            done, pending = await asyncio.wait(tasks, timeout=10)
            for t in pending:
                t.cancel()
        self._conns.clear()
