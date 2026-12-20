"""Import the MCP server class from mcp 2.x (MCPServer) or mcp 1.x (FastMCP)."""

try:  # mcp >= 2
    from mcp.server.mcpserver import Image, MCPServer as Server

    MCP_MAJOR = 2
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as Server  # type: ignore[no-redef]
    from mcp.server.fastmcp.utilities.types import Image  # type: ignore[no-redef]

    MCP_MAJOR = 1

__all__ = ["Image", "MCP_MAJOR", "Server"]
