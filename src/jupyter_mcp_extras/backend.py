"""Storage and kernel access for the extras server.

Two modes:

* **remote** (``JUPYTER_URL`` set): files go through the Jupyter Contents API,
  notebooks through the collaborative (RTC) document when the server runs
  ``jupyter-collaboration`` and through the Contents API otherwise, and code
  runs in the kernel of the notebook's Jupyter session. That session is the
  one ``jupyter-mcp-server`` registers in ``use_notebook``, so both servers
  share one kernel and one live document.
* **local** (no ``JUPYTER_URL``): files on disk below ``JUPYTER_MCP_EXTRAS_ROOT``
  and one local kernel per notebook, started on first use.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import copy
import datetime as dt
import json
import logging
import os
import posixpath
import threading
import time
import uuid
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, AsyncIterator, Iterator
from urllib.parse import quote

import nbformat
import requests

log = logging.getLogger("jupyter_mcp_extras")


try:  # mcp 2.x shows the message of a ToolError to the client and masks other exceptions
    from mcp.server.mcpserver.exceptions import ToolError as _ToolError
except ImportError:  # mcp 1.x
    try:
        from mcp.server.fastmcp.exceptions import ToolError as _ToolError  # type: ignore[no-redef]
    except ImportError:  # pragma: no cover
        _ToolError = Exception  # type: ignore[misc,assignment]


class ExtrasError(_ToolError):
    """An error reported back to the MCP client as a tool error, with its message."""


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


def _env(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return None


@dataclass
class Config:
    document_url: str | None = None
    document_token: str | None = None
    runtime_url: str | None = None
    runtime_token: str | None = None
    root_dir: Path = field(default_factory=Path.cwd)
    state_dir: Path = field(
        default_factory=lambda: Path.home() / ".local" / "state" / "jupyter-mcp-extras"
    )
    rtc: str = "auto"  # auto | on | off
    default_notebook: str | None = None
    default_kernel: str = "python3"
    max_output_chars: int = 20000

    @classmethod
    def from_env(cls) -> "Config":
        url = _env("JUPYTER_URL")
        token = _env("JUPYTER_TOKEN")
        state = _env("JUPYTER_MCP_EXTRAS_STATE_DIR")
        root = _env("JUPYTER_MCP_EXTRAS_ROOT")
        return cls(
            document_url=_env("DOCUMENT_URL") or url,
            document_token=_env("DOCUMENT_TOKEN") or token,
            runtime_url=_env("RUNTIME_URL") or url,
            runtime_token=_env("RUNTIME_TOKEN") or token,
            root_dir=Path(root).expanduser().resolve() if root else Path.cwd(),
            state_dir=Path(state).expanduser()
            if state
            else Path.home() / ".local" / "state" / "jupyter-mcp-extras",
            rtc=(_env("JUPYTER_MCP_EXTRAS_RTC") or "auto").lower(),
            default_notebook=_env("DOCUMENT_ID"),
            default_kernel=_env("JUPYTER_MCP_EXTRAS_KERNEL") or "python3",
            max_output_chars=int(_env("JUPYTER_MCP_EXTRAS_MAX_OUTPUT_CHARS") or 20000),
        )

    @property
    def remote(self) -> bool:
        return bool(self.document_url)

    @property
    def location_key(self) -> str:
        return self.document_url or f"file://{self.root_dir}"


# --------------------------------------------------------------------------
# Files
# --------------------------------------------------------------------------


class FileStore:
    """Byte/text access to the files the tools work on."""

    def read_bytes(self, path: str) -> bytes:
        raise NotImplementedError

    def write_bytes(self, path: str, data: bytes) -> None:
        raise NotImplementedError

    def exists(self, path: str) -> bool:
        raise NotImplementedError

    def is_dir(self, path: str) -> bool:
        raise NotImplementedError

    def listdir(self, path: str) -> list[tuple[str, bool]]:
        """(name, is_dir) for each entry of a directory."""
        raise NotImplementedError

    def delete(self, path: str) -> None:
        raise NotImplementedError

    def read_text(self, path: str) -> str:
        return self.read_bytes(path).decode("utf-8")

    def write_text(self, path: str, text: str) -> None:
        self.write_bytes(path, text.encode("utf-8"))

    def size(self, path: str) -> int:
        return len(self.read_bytes(path))

    def download_tree(self, path: str, dest: Path, max_bytes: int = 200 * 1024 * 1024) -> int:
        """Copy a directory (recursively) to ``dest``; returns bytes copied."""
        total = 0
        stack = [(path, dest)]
        while stack:
            src, dst = stack.pop()
            dst.mkdir(parents=True, exist_ok=True)
            for name, is_dir in self.listdir(src):
                if name.startswith(".") or name in {"__pycache__", "node_modules"}:
                    continue
                child = posixpath.join(src, name) if src not in ("", ".") else name
                if is_dir:
                    stack.append((child, dst / name))
                    continue
                data = self.read_bytes(child)
                total += len(data)
                if total > max_bytes:
                    raise ExtrasError(
                        f"Directory {path!r} is larger than {max_bytes // (1024 * 1024)} MB; "
                        "move the document to a smaller folder."
                    )
                (dst / name).write_bytes(data)
        return total


def norm_path(path: str) -> str:
    path = (path or "").replace("\\", "/").strip()
    while path.startswith("./"):
        path = path[2:]
    return path


class LocalFileStore(FileStore):
    def __init__(self, root: Path):
        self.root = root

    def resolve(self, path: str) -> Path:
        p = Path(os.path.expanduser(norm_path(path) or "."))
        return p if p.is_absolute() else (self.root / p)

    def read_bytes(self, path: str) -> bytes:
        p = self.resolve(path)
        if not p.is_file():
            raise ExtrasError(f"File not found: {path}")
        return p.read_bytes()

    def write_bytes(self, path: str, data: bytes) -> None:
        p = self.resolve(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, p)

    def exists(self, path: str) -> bool:
        return self.resolve(path).exists()

    def is_dir(self, path: str) -> bool:
        return self.resolve(path).is_dir()

    def listdir(self, path: str) -> list[tuple[str, bool]]:
        p = self.resolve(path)
        if not p.is_dir():
            raise ExtrasError(f"Not a directory: {path}")
        return sorted((c.name, c.is_dir()) for c in p.iterdir())

    def delete(self, path: str) -> None:
        p = self.resolve(path)
        if p.exists():
            p.unlink()

    def size(self, path: str) -> int:
        return self.resolve(path).stat().st_size


class JupyterHTTP:
    """Small authenticated client for the Jupyter Server REST API."""

    def __init__(self, base_url: str, token: str | None, timeout: float = 60):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session = requests.Session()
        if token:
            self.session.headers["Authorization"] = f"token {token}"

    def url(self, *parts: str) -> str:
        return self.base_url + "/" + "/".join(p.strip("/") for p in parts if p)

    def request(self, method: str, *parts: str, **kwargs: Any) -> requests.Response:
        kwargs.setdefault("timeout", self.timeout)
        response = self.session.request(method, self.url(*parts), **kwargs)
        return response

    def json(self, method: str, *parts: str, ok: tuple[int, ...] = (200, 201, 204), **kw: Any) -> Any:
        response = self.request(method, *parts, **kw)
        if response.status_code not in ok:
            detail = response.text[:300]
            raise ExtrasError(
                f"Jupyter API {method} /{'/'.join(parts)} returned {response.status_code}: {detail}"
            )
        if response.status_code == 204 or not response.content:
            return None
        return response.json()


class ContentsFileStore(FileStore):
    def __init__(self, http: JupyterHTTP):
        self.http = http

    def _model(self, path: str, content: bool, fmt: str | None = None, type_: str | None = None):
        params: dict[str, Any] = {"content": 1 if content else 0}
        if fmt:
            params["format"] = fmt
        if type_:
            params["type"] = type_
        response = self.http.request("GET", "api/contents", quote(norm_path(path)), params=params)
        if response.status_code == 404:
            raise ExtrasError(f"File not found on the Jupyter server: {path}")
        if response.status_code >= 400:
            raise ExtrasError(f"Jupyter contents GET {path} failed: {response.status_code} {response.text[:200]}")
        return response.json()

    def read_bytes(self, path: str) -> bytes:
        model = self._model(path, True, "base64", "file")
        if model.get("format") == "base64":
            return base64.b64decode(model["content"])
        return (model.get("content") or "").encode("utf-8")

    def _ensure_dir(self, directory: str) -> None:
        directory = norm_path(directory)
        if not directory or self.exists(directory):
            return
        self._ensure_dir(posixpath.dirname(directory))
        self.http.json("PUT", "api/contents", quote(directory), json={"type": "directory"})

    def write_bytes(self, path: str, data: bytes) -> None:
        path = norm_path(path)
        self._ensure_dir(posixpath.dirname(path))
        body = {"type": "file", "format": "base64", "content": base64.b64encode(data).decode("ascii")}
        self.http.json("PUT", "api/contents", quote(path), json=body)

    def exists(self, path: str) -> bool:
        response = self.http.request("GET", "api/contents", quote(norm_path(path)), params={"content": 0})
        return response.status_code == 200

    def is_dir(self, path: str) -> bool:
        response = self.http.request("GET", "api/contents", quote(norm_path(path)), params={"content": 0})
        return response.status_code == 200 and response.json().get("type") == "directory"

    def listdir(self, path: str) -> list[tuple[str, bool]]:
        model = self._model(path, True, type_="directory")
        return sorted((c["name"], c["type"] == "directory") for c in model.get("content") or [])

    def delete(self, path: str) -> None:
        self.http.request("DELETE", "api/contents", quote(norm_path(path)))

    def size(self, path: str) -> int:
        model = self._model(path, False)
        return int(model.get("size") or 0)


# --------------------------------------------------------------------------
# Notebook documents
# --------------------------------------------------------------------------


def new_cell(cell_type: str, source: str, metadata: dict | None = None) -> nbformat.NotebookNode:
    if cell_type == "code":
        cell = nbformat.v4.new_code_cell(source)
    elif cell_type == "markdown":
        cell = nbformat.v4.new_markdown_cell(source)
    elif cell_type == "raw":
        cell = nbformat.v4.new_raw_cell(source)
    else:
        raise ExtrasError(f"cell_type must be code, markdown or raw, not {cell_type!r}")
    if metadata:
        cell.metadata.update(metadata)
    return cell


def source_of(cell: dict) -> str:
    src = cell.get("source", "")
    return "".join(src) if isinstance(src, list) else (src or "")


class NotebookDoc:
    """An open notebook. ``nb`` is a snapshot refreshed after every change."""

    path: str
    nb: nbformat.NotebookNode
    via: str = "file"

    @property
    def cells(self) -> list[nbformat.NotebookNode]:
        return self.nb.cells

    def check_index(self, index: int, allow_end: bool = False) -> int:
        n = len(self.cells)
        if index < 0:
            index += n
        upper = n if allow_end else n - 1
        if index < 0 or index > upper:
            raise ExtrasError(
                f"Cell index {index} is out of range: the notebook has {n} cells (0..{n - 1})."
            )
        return index

    # mutations ------------------------------------------------------------
    def insert_cell(self, index: int, cell: dict) -> int:
        raise NotImplementedError

    def delete_cell(self, index: int) -> dict:
        raise NotImplementedError

    def set_source(self, index: int, source: str) -> None:
        raise NotImplementedError

    def set_cell_metadata(self, index: int, key: str, value: Any) -> None:
        """Set (or with ``value=None`` remove) one top-level cell metadata key."""
        raise NotImplementedError

    def set_outputs(self, index: int, outputs: list[dict], execution_count: int | None) -> None:
        raise NotImplementedError


class FileNotebookDoc(NotebookDoc):
    def __init__(self, path: str, nb: nbformat.NotebookNode, via: str):
        self.path = path
        self.nb = nb
        self.via = via
        self.dirty = False

    def insert_cell(self, index: int, cell: dict) -> int:
        index = self.check_index(index, allow_end=True)
        node = nbformat.from_dict(copy.deepcopy(dict(cell)))
        if self.nb.nbformat_minor >= 5 and "id" not in node:
            node["id"] = uuid.uuid4().hex[:8]
        self.nb.cells.insert(index, node)
        self.dirty = True
        return index

    def delete_cell(self, index: int) -> dict:
        index = self.check_index(index)
        self.dirty = True
        return self.nb.cells.pop(index)

    def set_source(self, index: int, source: str) -> None:
        self.nb.cells[self.check_index(index)]["source"] = source
        self.dirty = True

    def set_cell_metadata(self, index: int, key: str, value: Any) -> None:
        md = self.nb.cells[self.check_index(index)].setdefault("metadata", {})
        if value is None:
            md.pop(key, None)
        else:
            md[key] = copy.deepcopy(value)
        self.dirty = True

    def set_outputs(self, index: int, outputs: list[dict], execution_count: int | None) -> None:
        cell = self.nb.cells[self.check_index(index)]
        if cell.get("cell_type") != "code":
            return
        cell["outputs"] = [nbformat.from_dict(copy.deepcopy(o)) for o in outputs]
        cell["execution_count"] = execution_count
        self.dirty = True


class RtcNotebookDoc(NotebookDoc):
    """Live document through jupyter-collaboration (pycrdt)."""

    def __init__(self, path: str, client: Any):
        self.path = path
        self.client = client
        self.via = "rtc"
        self.changed = False
        self.refresh()

    def refresh(self) -> None:
        raw = self.client.as_dict()
        raw.setdefault("metadata", {})
        raw.setdefault("nbformat", 4)
        raw.setdefault("nbformat_minor", 5)
        for cell in raw.get("cells", []):
            cell.setdefault("metadata", {})
            if cell.get("cell_type") == "code":
                cell.setdefault("outputs", [])
                cell.setdefault("execution_count", None)
            cell.pop("execution_state", None)
        self.nb = nbformat.from_dict(raw)

    def _ycell(self, index: int):
        return self.client._doc.ycells[index]  # noqa: SLF001 - no public API for outputs

    def insert_cell(self, index: int, cell: dict) -> int:
        index = self.check_index(index, allow_end=True)
        value = copy.deepcopy(dict(cell))
        value.setdefault("id", uuid.uuid4().hex[:8])
        self.client.insert(index, value)
        self.changed = True
        self.refresh()
        return index

    def delete_cell(self, index: int) -> dict:
        index = self.check_index(index)
        cell = copy.deepcopy(self.cells[index])
        self.client.delete_cell(index)
        self.changed = True
        self.refresh()
        return cell

    def set_source(self, index: int, source: str) -> None:
        self.client.set_cell_source(self.check_index(index), source)
        self.changed = True
        self.refresh()

    def set_cell_metadata(self, index: int, key: str, value: Any) -> None:
        index = self.check_index(index)
        if value is None:
            ycell = self._ycell(index)
            with self.client._lock:  # noqa: SLF001
                with ycell.doc.transaction(origin=self.client._changes_origin):  # noqa: SLF001
                    md = ycell["metadata"]
                    if key in md:
                        del md[key]
        else:
            self.client.set_cell_metadata(index, key, copy.deepcopy(value))
        self.changed = True
        self.refresh()

    def set_outputs(self, index: int, outputs: list[dict], execution_count: int | None) -> None:
        index = self.check_index(index)
        ycell = self._ycell(index)
        if ycell["cell_type"] != "code":
            return
        clean = [{k: v for k, v in o.items() if k != "transient"} for o in outputs]
        with self.client._lock:  # noqa: SLF001
            with ycell.doc.transaction(origin=self.client._changes_origin):  # noqa: SLF001
                youts = ycell["outputs"]
                del youts[:]
                youts.extend(copy.deepcopy(clean))
                ycell["execution_count"] = execution_count
        self.changed = True
        self.refresh()


# --------------------------------------------------------------------------
# Kernels
# --------------------------------------------------------------------------


@dataclass
class ExecResult:
    status: str  # ok | error | timeout | aborted
    execution_count: int | None
    outputs: list[dict]
    duration_ms: int
    started: str
    ended: str
    error: dict | None = None
    user_expressions: dict | None = None

    def brief(self) -> dict:
        out: dict[str, Any] = {
            "status": self.status,
            "execution_count": self.execution_count,
            "duration_ms": self.duration_ms,
        }
        if self.error:
            out["error"] = {k: self.error.get(k) for k in ("ename", "evalue")}
        return out


def _output_hook():
    try:
        from jupyter_kernel_client.client import output_hook
    except ImportError:  # pragma: no cover
        from nbformat.v4 import output_from_msg

        def output_hook(outputs, msg):
            kind = msg["header"]["msg_type"]
            if kind in ("display_data", "stream", "execute_result", "error"):
                outputs.append(output_from_msg(msg))
            elif kind == "clear_output":
                outputs.clear()
            return set()

    return output_hook


class KernelHandle:
    """Thread-safe execution on one kernel."""

    def __init__(self, client: Any, interrupt: Any, language: str = "python", owner: Any = None):
        self.client = client
        self._interrupt = interrupt
        self.language = language
        self.owner = owner
        self.lock = threading.Lock()

    def execute(
        self,
        code: str,
        timeout: float | None = 60,
        silent: bool = False,
        store_history: bool = True,
        user_expressions: dict[str, str] | None = None,
    ) -> ExecResult:
        hook = _output_hook()
        outputs: list[dict] = []
        started = utcnow()
        t0 = time.monotonic()
        status = "ok"
        reply: dict = {}
        with self.lock:
            try:
                msg = self.client.execute_interactive(
                    code,
                    silent=silent,
                    store_history=store_history and not silent,
                    user_expressions=user_expressions or {},
                    allow_stdin=False,
                    stop_on_error=True,
                    timeout=timeout,
                    output_hook=partial(hook, outputs),
                )
                reply = msg.get("content", {}) if isinstance(msg, dict) else {}
                status = reply.get("status", "ok")
            except TimeoutError:
                status = "timeout"
                with contextlib.suppress(Exception):
                    self._interrupt()
        duration = int((time.monotonic() - t0) * 1000)
        for o in outputs:
            o.pop("transient", None)
        error = None
        if status == "error":
            error = {
                "ename": reply.get("ename"),
                "evalue": reply.get("evalue"),
                "traceback": reply.get("traceback", []),
            }
        elif status == "timeout":
            error = {"ename": "Timeout", "evalue": f"Execution exceeded {timeout}s; the kernel was interrupted."}
        return ExecResult(
            status=status,
            execution_count=reply.get("execution_count"),
            outputs=outputs,
            duration_ms=duration,
            started=started,
            ended=utcnow(),
            error=error,
            user_expressions=reply.get("user_expressions"),
        )

    def interrupt(self) -> None:
        self._interrupt()


class LocalKernels:
    def __init__(self, config: Config):
        self.config = config
        self.kernels: dict[str, tuple[Any, KernelHandle]] = {}
        self.lock = threading.Lock()

    def _start(self, kernel_name: str, cwd: Path) -> tuple[Any, KernelHandle]:
        from jupyter_client.manager import KernelManager

        km = KernelManager(kernel_name=kernel_name)
        km.start_kernel(cwd=str(cwd))
        kc = km.client()
        kc.start_channels()
        kc.wait_for_ready(timeout=60)
        language = getattr(km.kernel_spec, "language", "python") if km.kernel_spec else "python"
        return km, KernelHandle(kc, km.interrupt_kernel, language, owner=km)

    def for_notebook(self, abs_path: Path, kernel_name: str) -> KernelHandle:
        key = str(abs_path)
        with self.lock:
            entry = self.kernels.get(key)
            if entry and entry[0].is_alive():
                return entry[1]
            entry = self._start(kernel_name, abs_path.parent)
            self.kernels[key] = entry
            return entry[1]

    @contextlib.contextmanager
    def ephemeral(self, abs_path: Path, kernel_name: str) -> Iterator[KernelHandle]:
        km, handle = self._start(kernel_name, abs_path.parent)
        try:
            yield handle
        finally:
            with contextlib.suppress(Exception):
                handle.client.stop_channels()
            with contextlib.suppress(Exception):
                km.shutdown_kernel(now=True)

    def restart(self, abs_path: Path) -> bool:
        entry = self.kernels.get(str(abs_path))
        if not entry:
            return False
        entry[0].restart_kernel(now=True)
        entry[1].client.wait_for_ready(timeout=60)
        return True

    def shutdown_all(self) -> None:
        for km, handle in self.kernels.values():
            with contextlib.suppress(Exception):
                handle.client.stop_channels()
            with contextlib.suppress(Exception):
                km.shutdown_kernel(now=True)
        self.kernels.clear()


def _kernel_client_class():
    """jupyter-kernel-client renamed KernelClient to JupyterKernelClient in 0.7."""
    try:
        from jupyter_kernel_client import JupyterKernelClient as cls
    except ImportError:
        try:
            from jupyter_kernel_client import KernelClient as cls
        except ImportError as exc:
            raise ExtrasError(
                "Remote kernels need jupyter-kernel-client: pip install 'jupyter-mcp-extras[remote]'"
            ) from exc
    return cls


class RemoteKernels:
    def __init__(self, config: Config):
        self.config = config
        self.http = JupyterHTTP(config.runtime_url or "", config.runtime_token)
        self.clients: dict[str, KernelHandle] = {}
        self.lock = threading.Lock()

    def sessions(self) -> list[dict]:
        return self.http.json("GET", "api/sessions") or []

    def session_for(self, path: str) -> dict | None:
        path = norm_path(path)
        for s in self.sessions():
            spath = norm_path(s.get("path") or (s.get("notebook") or {}).get("path") or "")
            if spath == path and s.get("kernel"):
                return s
        return None

    def _connect(self, kernel_id: str) -> KernelHandle:
        client = _kernel_client_class()(
            server_url=self.config.runtime_url, token=self.config.runtime_token, kernel_id=kernel_id
        )
        client.start()
        spec_lang = "python"
        with contextlib.suppress(Exception):
            info = self.http.json("GET", "api/kernels", kernel_id)
            specs = self.http.json("GET", "api/kernelspecs") or {}
            spec = (specs.get("kernelspecs") or {}).get(info.get("name"), {})
            spec_lang = (spec.get("spec") or {}).get("language", "python")
        return KernelHandle(client, lambda: client.interrupt(), spec_lang, owner=client)

    def for_notebook(self, path: str, kernel_name: str, create: bool = True) -> KernelHandle:
        session = self.session_for(path)
        if session is None:
            if not create:
                raise ExtrasError(
                    f"No running kernel for {path}. Open it with jupyter-mcp-server's use_notebook first."
                )
            session = self.http.json(
                "POST",
                "api/sessions",
                json={
                    "path": norm_path(path),
                    "name": posixpath.basename(path),
                    "type": "notebook",
                    "kernel": {"name": kernel_name},
                },
            )
        kernel_id = session["kernel"]["id"]
        with self.lock:
            handle = self.clients.get(kernel_id)
            if handle is None:
                handle = self._connect(kernel_id)
                self.clients[kernel_id] = handle
            return handle

    @contextlib.contextmanager
    def ephemeral(self, path: str, kernel_name: str) -> Iterator[KernelHandle]:
        client = _kernel_client_class()(server_url=self.config.runtime_url, token=self.config.runtime_token)
        client.start(name=kernel_name, path=posixpath.dirname(norm_path(path)) or "")
        handle = KernelHandle(client, lambda: client.interrupt(), "python", owner=client)
        try:
            yield handle
        finally:
            with contextlib.suppress(Exception):
                client.stop(shutdown_kernel=True)

    def shutdown_all(self) -> None:
        for handle in self.clients.values():
            with contextlib.suppress(Exception):
                handle.client.stop(shutdown_kernel=False)
        self.clients.clear()


# --------------------------------------------------------------------------
# Backend facade
# --------------------------------------------------------------------------


class Backend:
    def __init__(self, config: Config | None = None):
        self.config = config or Config.from_env()
        self.active_notebook: str | None = self.config.default_notebook
        if self.config.remote:
            self.http = JupyterHTTP(self.config.document_url or "", self.config.document_token)
            self.files: FileStore = ContentsFileStore(self.http)
            self.kernels: LocalKernels | RemoteKernels = RemoteKernels(self.config)
        else:
            self.http = None
            self.files = LocalFileStore(self.config.root_dir)
            self.kernels = LocalKernels(self.config)
        self._rtc_available: bool | None = None
        self._doc_locks: dict[str, asyncio.Lock] = {}

    # paths ------------------------------------------------------------------
    def resolve_notebook(self, path: str | None) -> str:
        if path:
            path = norm_path(path)
        else:
            path = self.active_notebook
        if not path and self.config.remote:
            notebooks = [
                norm_path(s.get("path") or "")
                for s in self.kernels.sessions()  # type: ignore[union-attr]
                if (s.get("path") or "").endswith(".ipynb")
            ]
            notebooks = sorted(set(notebooks))
            if len(notebooks) == 1:
                path = notebooks[0]
            elif notebooks:
                raise ExtrasError(
                    "Several notebooks are open (" + ", ".join(notebooks) + "); pass path= or call set_active_notebook."
                )
        if not path:
            raise ExtrasError("No notebook given: pass path= or call set_active_notebook first.")
        if not path.endswith(".ipynb"):
            raise ExtrasError(f"Not a notebook path: {path}")
        return path

    def local_path(self, path: str) -> Path:
        assert isinstance(self.files, LocalFileStore)
        return self.files.resolve(path)

    # notebooks --------------------------------------------------------------
    def _rtc_enabled(self) -> bool:
        if not self.config.remote or self.config.rtc == "off":
            return False
        if self._rtc_available is None:
            response = self.http.request("GET", "api/collaboration/session", "__probe__.ipynb")  # type: ignore[union-attr]
            # The route exists (405 for GET) when jupyter-collaboration is installed.
            self._rtc_available = response.status_code != 404
            if self.config.rtc == "on" and not self._rtc_available:
                raise ExtrasError("JUPYTER_MCP_EXTRAS_RTC=on but the server has no collaboration API.")
        return self._rtc_available

    def _load_file_notebook(self, path: str) -> nbformat.NotebookNode:
        if self.config.remote:
            response = self.http.request(  # type: ignore[union-attr]
                "GET", "api/contents", quote(path), params={"type": "notebook", "content": 1}
            )
            if response.status_code == 404:
                raise ExtrasError(f"Notebook not found: {path}")
            if response.status_code >= 400:
                raise ExtrasError(f"Cannot read {path}: {response.status_code} {response.text[:200]}")
            return nbformat.from_dict(response.json()["content"])
        local = self.local_path(path)
        if not local.is_file():
            raise ExtrasError(f"Notebook not found: {local}")
        return nbformat.read(str(local), as_version=4)

    def _save_file_notebook(self, path: str, nb: nbformat.NotebookNode) -> None:
        if self.config.remote:
            self.http.json(  # type: ignore[union-attr]
                "PUT", "api/contents", quote(path), json={"type": "notebook", "format": "json", "content": nb}
            )
            return
        local = self.local_path(path)
        tmp = local.with_name(f".{local.name}.{uuid.uuid4().hex}.tmp")
        nbformat.write(nb, str(tmp))
        os.replace(tmp, local)

    @contextlib.asynccontextmanager
    async def notebook(self, path: str | None) -> AsyncIterator[NotebookDoc]:
        path = self.resolve_notebook(path)
        lock = self._doc_locks.setdefault(path, asyncio.Lock())
        async with lock:
            if await asyncio.to_thread(self._rtc_enabled):
                async with self._rtc_doc(path) as doc:
                    yield doc
                return
            nb = await asyncio.to_thread(self._load_file_notebook, path)
            doc = FileNotebookDoc(path, nb, "contents" if self.config.remote else "file")
            yield doc
            if doc.dirty:
                await asyncio.to_thread(self._save_file_notebook, path, doc.nb)

    @contextlib.asynccontextmanager
    async def _rtc_doc(self, path: str) -> AsyncIterator[NotebookDoc]:
        from jupyter_nbmodel_client import NbModelClient, get_jupyter_notebook_websocket_url

        exists = await asyncio.to_thread(self.files.exists, path)
        if not exists:
            raise ExtrasError(f"Notebook not found: {path}")
        ws_url = await asyncio.to_thread(
            get_jupyter_notebook_websocket_url,
            server_url=self.config.document_url,
            token=self.config.document_token,
            path=path,
        )
        client = NbModelClient(ws_url, path=path)
        await client.start()
        if not client.synced:
            await client.stop()
            raise ExtrasError(f"The collaborative document {path} did not sync.")
        doc = RtcNotebookDoc(path, client)
        try:
            yield doc
        finally:
            if doc.changed:
                # Let the provider flush pending updates before closing the socket.
                await asyncio.sleep(0.6)
            await client.stop()

    async def read_notebook(self, path: str | None) -> tuple[str, nbformat.NotebookNode]:
        async with self.notebook(path) as doc:
            return doc.path, copy.deepcopy(doc.nb)

    # kernels ----------------------------------------------------------------
    def kernel_name_for(self, nb: nbformat.NotebookNode | None) -> str:
        if nb is not None:
            name = ((nb.get("metadata") or {}).get("kernelspec") or {}).get("name")
            if name:
                return name
        return self.config.default_kernel

    def kernel(self, path: str, nb: nbformat.NotebookNode | None = None) -> KernelHandle:
        name = self.kernel_name_for(nb)
        if isinstance(self.kernels, LocalKernels):
            return self.kernels.for_notebook(self.local_path(path), name)
        return self.kernels.for_notebook(path, name)

    def ephemeral_kernel(self, path: str, nb: nbformat.NotebookNode | None = None):
        name = self.kernel_name_for(nb)
        if isinstance(self.kernels, LocalKernels):
            return self.kernels.ephemeral(self.local_path(path), name)
        return self.kernels.ephemeral(path, name)

    def close(self) -> None:
        self.kernels.shutdown_all()


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
