"""Lets a person's agents ask the same questions as the website, over MCP. See docs/mcp.md."""

from app.mcp.keys import router
from app.mcp.server import Agents, serving

__all__ = ["Agents", "router", "serving"]
