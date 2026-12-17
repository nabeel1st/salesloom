"""Scoped MCP stdio servers exposing Module 1 engines safely to OpenClaw agents."""

from __future__ import annotations

from typing import Any

__all__ = ["create_module1_mcp_server"]


def __getattr__(name: str) -> Any:
    """Lazy-load `module1_server` so `python -m server.mcp.module1_server` avoids runpy warnings."""
    if name == "create_module1_mcp_server":
        from server.mcp.module1_server import create_module1_mcp_server

        return create_module1_mcp_server
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
