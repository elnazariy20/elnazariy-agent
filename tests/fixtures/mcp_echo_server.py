"""Test uchun kichik stdio MCP server."""

from mcp.server.fastmcp import FastMCP

server = FastMCP("echo")


@server.tool()
def salom(ism: str) -> str:
    """Salom beradi."""
    return f"Salom, {ism}!"


@server.tool()
def bol(a: float, b: float) -> float:
    """a ni b ga bo'ladi."""
    if b == 0:
        raise ValueError("nolga boʻlib boʻlmaydi")
    return a / b


if __name__ == "__main__":
    server.run()
