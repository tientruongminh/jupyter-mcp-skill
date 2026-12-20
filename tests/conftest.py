from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import nbformat
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jupyter_mcp_extras._mcp_compat import Server  # noqa: E402
from jupyter_mcp_extras.backend import Backend, Config  # noqa: E402
from jupyter_mcp_extras.latex_tools import register_latex_tools  # noqa: E402
from jupyter_mcp_extras.notebook_tools import register_notebook_tools  # noqa: E402


class ToolCallError(Exception):
    pass


def unpack(result) -> object:
    """Turn a CallToolResult (mcp 1.x or 2.x) into Python data; raise ToolCallError on isError."""
    content = getattr(result, "content", None)
    if content is None and isinstance(result, tuple):  # mcp 1.x returns (content, structured)
        content = result[0]
    is_error = getattr(result, "isError", False) or getattr(result, "is_error", False)
    texts = [c.text for c in content if getattr(c, "type", "") == "text"]
    images = [c for c in content if getattr(c, "type", "") == "image"]
    if is_error:
        raise ToolCallError(" ".join(texts))
    values = []
    for t in texts:
        try:
            values.append(json.loads(t))
        except ValueError:
            values.append(t)
    if images:
        return values + images
    return values[0] if len(values) == 1 else values


class Harness:
    def __init__(self, root: Path, state: Path, **overrides):
        cfg = Config.from_env()
        cfg.document_url = cfg.runtime_url = None
        cfg.root_dir = root
        cfg.state_dir = state
        cfg.default_notebook = None
        for key, value in overrides.items():
            setattr(cfg, key, value)
        self.backend = Backend(cfg)
        self.mcp = Server("test")
        register_notebook_tools(self.mcp, lambda: self.backend)
        register_latex_tools(self.mcp, lambda: self.backend)
        self.root = root

    def call(self, name: str, **args):
        try:
            result = asyncio.run(self.mcp.call_tool(name, args))
        except Exception as exc:  # mcp 2.x raises ToolError from call_tool
            raise ToolCallError(str(exc)) from exc
        return unpack(result)

    def nb(self, name: str = "nb.ipynb") -> nbformat.NotebookNode:
        return nbformat.read(str(self.root / name), as_version=4)

    def write(self, cells: list[tuple[str, str]], name: str = "nb.ipynb") -> str:
        nb = nbformat.v4.new_notebook()
        nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
        for kind, src in cells:
            nb.cells.append(nbformat.v4.new_code_cell(src) if kind == "code" else nbformat.v4.new_markdown_cell(src))
        nbformat.write(nb, str(self.root / name))
        return name


@pytest.fixture
def harness(tmp_path, monkeypatch):
    for var in ("JUPYTER_URL", "DOCUMENT_URL", "RUNTIME_URL", "DOCUMENT_ID"):
        monkeypatch.delenv(var, raising=False)
    root = tmp_path / "work"
    root.mkdir()
    h = Harness(root, tmp_path / "state")
    yield h
    h.backend.close()
