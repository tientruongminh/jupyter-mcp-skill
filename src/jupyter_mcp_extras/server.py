"""MCP server entry point: ``jupyter-mcp-extras`` (stdio by default)."""

from __future__ import annotations

import argparse
import atexit
import logging
import threading

from . import __version__
from ._mcp_compat import MCP_MAJOR, Server
from .backend import Backend, Config
from .latex_tools import register_latex_tools
from .notebook_tools import register_notebook_tools

INSTRUCTIONS = """\
Companion to jupyter-mcp-server (which reads, edits and executes cells). These tools add
cell history/diff/rollback, search, variable dependencies, batch execution and editing,
output extraction (images, DataFrames), annotations and flags, timing and memory, smart
insertion and templates, kernel variable inspection, validation and reproducibility checks,
output baselines, timeit/profile/debug snapshots, refactoring, sections, and LaTeX/PDF export.
Every notebook tool takes an optional `path`; without it the active notebook is used
(set_active_notebook, the DOCUMENT_ID env var, or the only notebook with a running kernel).
Cell indices are 0-based; negative indices count from the end."""

_backend: Backend | None = None
_lock = threading.Lock()


def get_backend() -> Backend:
    global _backend
    with _lock:
        if _backend is None:
            _backend = Backend(Config.from_env())
            atexit.register(_backend.close)
        return _backend


def build_server(name: str = "jupyter-mcp-extras") -> Server:
    mcp = Server(name, instructions=INSTRUCTIONS)
    register_notebook_tools(mcp, get_backend)
    register_latex_tools(mcp, get_backend)
    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(prog="jupyter-mcp-extras", description=__doc__)
    parser.add_argument("--transport", choices=("stdio", "sse", "streamable-http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=4041)
    parser.add_argument("--list-tools", action="store_true", help="print the tool names and exit")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    mcp = build_server()
    if args.list_tools:
        import asyncio

        for tool in asyncio.run(mcp.list_tools()):
            print(tool.name)
        return
    if args.transport == "stdio":
        mcp.run("stdio")
    elif MCP_MAJOR >= 2:
        mcp.run(args.transport, host=args.host, port=args.port)
    else:
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
