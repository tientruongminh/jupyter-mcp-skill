"""Advanced notebook tools: history, search, dependencies, batch execution,
outputs, annotations, timing, templates, kernel inspection, validation,
output comparison, profiling, refactoring and sections."""

from __future__ import annotations

import asyncio
import ast
import base64
import contextlib
import copy
import difflib
import re
import textwrap
import uuid
from datetime import datetime
from html.parser import HTMLParser
from typing import Any, AsyncIterator, Callable

from ._mcp_compat import Image, Server as FastMCP

from . import analysis as an
from . import kernel_code
from .backend import Backend, ExecResult, ExtrasError, KernelHandle, NotebookDoc, new_cell, source_of, utcnow
from .state import NotebookState, cell_key

META_KEY = "jupyter_mcp_extras"
ANNOTATION_TYPES = ("note", "todo", "fixme", "warning", "question", "idea")
PRIORITIES = ("low", "medium", "high", "critical")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _preview(text: str, n: int = 100) -> str:
    text = text.strip()
    first = text.splitlines()[0] if text else ""
    return first[:n] + ("…" if len(first) > n or "\n" in text else "")


def _ours(cell: dict) -> dict:
    return copy.deepcopy((cell.get("metadata") or {}).get(META_KEY) or {})


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def cell_timing(cell: dict) -> tuple[float | None, str | None]:
    """(duration_ms, finished_at) from JupyterLab, nbextension or our metadata."""
    md = cell.get("metadata") or {}
    ex = md.get("execution") or {}
    start = _parse_time(ex.get("iopub.execute_input") or ex.get("iopub.status.busy"))
    end = _parse_time(ex.get("shell.execute_reply") or ex.get("iopub.status.idle"))
    if not (start and end):
        et = md.get("ExecuteTime") or {}
        start, end = _parse_time(et.get("start_time")), _parse_time(et.get("end_time"))
    if start and end:
        return max((end - start).total_seconds() * 1000, 0.0), end.isoformat().replace("+00:00", "Z")
    return None, None


def _outputs_of(cell: dict) -> list[dict]:
    return list(cell.get("outputs") or []) if cell.get("cell_type") == "code" else []


def _has_error(cell: dict) -> dict | None:
    for o in _outputs_of(cell):
        if o.get("output_type") == "error":
            return {"ename": o.get("ename"), "evalue": o.get("evalue")}
    return None


def _structured_diff(old: str, new: str) -> list[dict]:
    out: list[dict] = []
    a, b = old.splitlines(), new.splitlines()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag in ("delete", "replace"):
            out += [{"type": "delete", "line": i + 1, "content": a[i]} for i in range(i1, i2)]
        if tag in ("insert", "replace"):
            out += [{"type": "add", "line": j + 1, "content": b[j]} for j in range(j1, j2)]
    return out


def _require_code(doc: NotebookDoc, index: int) -> tuple[int, dict]:
    index = doc.check_index(index)
    cell = doc.cells[index]
    if cell.get("cell_type") != "code":
        raise ExtrasError(f"Cell {index} is a {cell.get('cell_type')} cell, not a code cell.")
    return index, cell


def _indent_body(source: str) -> str:
    return textwrap.indent(source.rstrip("\n") or "pass", "    ")


def _last_statement(code: str) -> ast.stmt | None:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    return tree.body[-1] if tree.body else None


def _replace_lines(code: str, node: ast.stmt, text: str) -> str:
    lines = code.splitlines()
    start, end = node.lineno - 1, (node.end_lineno or node.lineno)
    return "\n".join(lines[:start] + text.splitlines() + lines[end:])


class _TableParser(HTMLParser):
    """Collect the cells of each <table> in an HTML output."""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[dict] = []
        self._row: list[tuple[str, str]] | None = None
        self._cell: list[str] | None = None
        self._section = "tbody"

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.tables.append({"thead": [], "tbody": []})
        elif tag in ("thead", "tbody"):
            self._section = tag
        elif tag == "tr" and self.tables:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            self._kind = tag

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append((self._kind, "".join(self._cell).strip()))
            self._cell = None
        elif tag == "tr" and self._row is not None and self.tables:
            section = "thead" if self._section == "thead" or all(k == "th" for k, _ in self._row) and not self.tables[-1]["tbody"] else "tbody"
            self.tables[-1][section].append(self._row)
            self._row = None
        elif tag in ("thead", "tbody"):
            self._section = "tbody"

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _infer(value: str) -> Any:
    if value in ("", "NaN", "nan", "None", "<NA>", "NaT"):
        return None
    for cast in (int, float):
        try:
            return cast(value.replace(",", "")) if cast is int and "," not in value else cast(value)
        except ValueError:
            continue
    if value in ("True", "False"):
        return value == "True"
    return value


def _dtype(values: list[Any]) -> str:
    seen = {type(v).__name__ for v in values if v is not None}
    if not seen:
        return "object"
    if seen == {"int"}:
        return "int64"
    if seen <= {"int", "float"}:
        return "float64"
    if seen == {"bool"}:
        return "bool"
    return "object"


def parse_html_dataframe(html: str) -> dict | None:
    parser = _TableParser()
    parser.feed(html)
    for table in parser.tables:
        body = table["tbody"]
        if not body:
            continue
        n_index = sum(1 for k, _ in body[0] if k == "th")
        header_rows = table["thead"]
        columns: list[str] = []
        if header_rows:
            header = header_rows[0] if len(header_rows) == 1 else max(header_rows, key=len)
            columns = [v for _, v in header][n_index:] if len(header) > len(body[0]) - n_index else [v for _, v in header]
            columns = columns[-(len(body[0]) - n_index):] if len(body[0]) - n_index else columns
        data, index = [], []
        for row in body:
            index.append(" / ".join(v for k, v in row[:n_index]) if n_index else len(index))
            data.append([_infer(v) for _, v in row[n_index:]])
        # pandas prints a "..." row when it truncates
        truncated = any(all(v == "..." for v in row if v is not None) for row in data)
        width = max(len(r) for r in data)
        if not columns or len(columns) != width:
            columns = [str(i) for i in range(width)]
        dtypes = {c: _dtype([r[i] for r in data if i < len(r)]) for i, c in enumerate(columns)}
        return {"columns": columns, "index": index, "data": data, "shape": [len(data), width],
                "dtypes": dtypes, "truncated_display": truncated, "source": "text/html"}
    return None


# --------------------------------------------------------------------------
# registration
# --------------------------------------------------------------------------


def register_notebook_tools(mcp: FastMCP, get_backend: Callable[[], Backend]) -> None:  # noqa: C901
    @contextlib.asynccontextmanager
    async def opened(path: str | None) -> AsyncIterator[tuple[NotebookDoc, NotebookState]]:
        b = get_backend()
        async with b.notebook(path) as doc:
            state = NotebookState(b.config.state_dir, b.config.location_key, doc.path)
            state.observe(doc.nb)
            try:
                yield doc, state
            finally:
                state.observe(doc.nb)
                state.save()

    def set_source(doc: NotebookDoc, state: NotebookState, index: int, source: str, reason: str) -> None:
        cell = doc.cells[index]
        key = cell_key(cell, index)
        state.record(key, source_of(cell), "before " + reason)
        doc.set_source(index, source)
        state.record(key, source, reason)

    async def kernel(path: str, nb: Any) -> KernelHandle:
        b = get_backend()
        return await asyncio.to_thread(b.kernel, path, nb)

    async def helper(path: str, nb: Any, fn: str, timeout: float | None = 120, **kwargs: Any) -> Any:
        k = await kernel(path, nb)
        result, _outputs = await asyncio.to_thread(kernel_code.call, k, fn, timeout, **kwargs)
        return result

    async def run_cell(doc: NotebookDoc, k: KernelHandle, index: int, timeout: float) -> ExecResult:
        cell = doc.cells[index]
        result = await asyncio.to_thread(k.execute, source_of(cell), timeout)
        doc.set_outputs(index, result.outputs, result.execution_count)
        doc.set_cell_metadata(index, "execution", {
            "iopub.execute_input": result.started,
            "shell.execute_reply": result.ended,
        })
        return result

    async def run_many(
        doc: NotebookDoc, state: NotebookState, indices: list[int], timeout: float, stop_on_error: bool, kind: str
    ) -> dict:
        k = await kernel(doc.path, doc.nb)
        results, run_cells = [], {}
        failed = 0
        total_ms = 0
        stopped_at = None
        for index in indices:
            cell = doc.cells[index]
            if cell.get("cell_type") != "code":
                continue
            if not source_of(cell).strip():
                results.append({"index": index, "success": True, "skipped": "empty"})
                continue
            r = await run_cell(doc, k, index, timeout)
            total_ms += r.duration_ms
            ok = r.status == "ok"
            entry: dict[str, Any] = {"index": index, "success": ok, "execution_count": r.execution_count,
                                     "duration_ms": r.duration_ms}
            if not ok:
                failed += 1
                entry["error"] = {k_: (r.error or {}).get(k_) for k_ in ("ename", "evalue")}
            results.append(entry)
            run_cells[cell_key(doc.cells[index], index)] = {"index": index, "status": r.status,
                                                            "outputs": an.normalize_outputs(r.outputs)}
            if not ok and stop_on_error:
                stopped_at = index
                break
        run_id = state.add_run(kind, run_cells, {"status": "error" if failed else "ok", "duration_ms": total_ms})
        out = {"success": failed == 0, "results": results, "executed": sum(1 for r in results if "skipped" not in r),
               "failed": failed, "total_time_ms": total_ms, "run_id": run_id}
        if stopped_at is not None:
            out["stopped_at"] = stopped_at
        return out

    def analyze(doc: NotebookDoc) -> list[an.CellInfo]:
        return an.analyze_notebook(doc.nb)

    # ------------------------------------------------------------------ notebook selection

    @mcp.tool()
    async def set_active_notebook(path: str) -> dict:
        """Make `path` the default notebook for every extras tool that takes an optional `path`."""
        b = get_backend()
        resolved = b.resolve_notebook(path)
        exists = await asyncio.to_thread(b.files.exists, resolved)
        if not exists:
            raise ExtrasError(f"Notebook not found: {resolved}")
        b.active_notebook = resolved
        return {"success": True, "active_notebook": resolved}

    @mcp.tool()
    async def get_notebook_overview(path: str | None = None) -> dict:
        """Cell-by-cell summary: type, preview, execution count/time, errors, defined and used names, annotations and flags."""
        async with opened(path) as (doc, _state):
            infos = analyze(doc)
            cells = []
            for i, (cell, info) in enumerate(zip(doc.cells, infos)):
                ms, _ = cell_timing(cell)
                entry: dict[str, Any] = {"index": i, "type": cell.get("cell_type"), "preview": _preview(source_of(cell))}
                if cell.get("cell_type") == "code":
                    entry.update({"execution_count": cell.get("execution_count"), "outputs": len(_outputs_of(cell)),
                                  "defines": info.defs, "uses": info.uses})
                    if ms is not None:
                        entry["execution_time_ms"] = round(ms)
                    err = _has_error(cell)
                    if err:
                        entry["error"] = err
                ours = _ours(cell)
                if ours.get("annotations"):
                    entry["annotations"] = len(ours["annotations"])
                if ours.get("flag"):
                    entry["flag"] = ours["flag"].get("priority")
                cells.append(entry)
            kernel_name = ((doc.nb.metadata.get("kernelspec") or {}).get("name"))
            return {"path": doc.path, "via": doc.via, "kernel": kernel_name, "total_cells": len(cells),
                    "code_cells": sum(1 for c in cells if c["type"] == "code"),
                    "sections": len(an.list_sections(doc.nb)), "cells": cells}

    # ------------------------------------------------------------------ 1. history

    @mcp.tool()
    async def diff_cell(index: int, show_history: bool = False, path: str | None = None) -> dict:
        """Diff a cell's current source against its previous recorded version.

        History is recorded by this server: every time one of its tools opens the
        notebook it snapshots sources that changed, and it records before/after
        every edit it makes. Edits made between two tool calls show up as one step."""
        async with opened(path) as (doc, state):
            index = doc.check_index(index)
            cell = doc.cells[index]
            current = source_of(cell)
            versions = state.versions(cell_key(cell, index))
            previous = next((v["source"] for v in reversed(versions) if v["source"] != current), None)
            out: dict[str, Any] = {"cell_index": index, "current_source": current, "previous_source": previous,
                                   "versions_recorded": len(versions)}
            if previous is None:
                out["diff"] = []
                out["message"] = "No earlier version recorded for this cell."
            else:
                out["diff"] = _structured_diff(previous, current)
                out["unified_diff"] = an.diff_text(previous, current, "previous", "current")
            if show_history:
                out["history"] = [{"version": i - len(versions), **v} for i, v in enumerate(versions)]
            return out

    @mcp.tool()
    async def rollback_cell(index: int, version: int = -1, path: str | None = None) -> dict:
        """Restore an earlier source of a cell. version=-1 is the previous distinct source, -2 the one before;
        a non-negative version is the position in diff_cell(show_history=True)'s list."""
        async with opened(path) as (doc, state):
            index = doc.check_index(index)
            cell = doc.cells[index]
            current = source_of(cell)
            versions = state.versions(cell_key(cell, index))
            if version >= 0:
                if version >= len(versions):
                    raise ExtrasError(f"Version {version} does not exist; {len(versions)} versions are recorded.")
                target = versions[version]["source"]
            else:
                distinct: list[str] = []
                for v in versions:
                    if v["source"] != current and (not distinct or distinct[-1] != v["source"]):
                        distinct.append(v["source"])
                if len(distinct) < -version:
                    raise ExtrasError(f"Only {len(distinct)} earlier version(s) recorded for cell {index}.")
                target = distinct[version]
            if target == current:
                return {"success": True, "cell_index": index, "message": "Cell already has that source.", "restored_source": target}
            set_source(doc, state, index, target, "rollback")
            return {"success": True, "cell_index": index, "previous_source": current, "restored_source": target,
                    "diff": _structured_diff(current, target)}

    # ------------------------------------------------------------------ 2-3. search and dependencies

    @mcp.tool()
    async def find_cells(
        pattern: str | None = None,
        cell_type: str | None = None,
        contains_error: bool | None = None,
        has_output_type: str | None = None,
        variable_name: str | None = None,
        flagged: bool | None = None,
        annotation_type: str | None = None,
        ignore_case: bool = False,
        path: str | None = None,
    ) -> dict:
        """Find cells matching ALL given filters: regex on source, cell type, error outputs, an output
        mime/output_type (e.g. image/png, text/html, stream, error), a variable the cell defines/uses/mutates,
        flagged state or annotation type."""
        try:
            rx = re.compile(pattern, re.MULTILINE | (re.IGNORECASE if ignore_case else 0)) if pattern else None
        except re.error as exc:
            raise ExtrasError(f"Invalid regex: {exc}") from exc
        async with opened(path) as (doc, _state):
            infos = analyze(doc) if variable_name else None
            matches = []
            for i, cell in enumerate(doc.cells):
                src = source_of(cell)
                reasons = []
                if cell_type and cell.get("cell_type") != cell_type:
                    continue
                if rx:
                    m = rx.search(src)
                    if not m:
                        continue
                    line = src.count("\n", 0, m.start()) + 1
                    reasons.append(f"pattern {pattern!r} at line {line}")
                if contains_error is not None:
                    err = _has_error(cell)
                    if bool(err) != contains_error:
                        continue
                    if err:
                        reasons.append(f"error {err['ename']}: {err['evalue']}")
                if has_output_type:
                    outs = _outputs_of(cell)
                    hit = any(o.get("output_type") == has_output_type or has_output_type in (o.get("data") or {})
                              or (has_output_type.endswith("/*") and any(m_.startswith(has_output_type[:-1]) for m_ in (o.get("data") or {})))
                              for o in outs)
                    if not hit:
                        continue
                    reasons.append(f"has output {has_output_type}")
                if variable_name:
                    info = infos[i]  # type: ignore[index]
                    roles = [r for r, names in (("defines", info.defs), ("uses", info.uses), ("mutates", info.mutates),
                                                ("imports", list(info.imports)), ("deletes", info.deletes)) if variable_name in names]
                    if not roles:
                        continue
                    reasons.append(f"{'/'.join(roles)} {variable_name}")
                ours = _ours(cell)
                if flagged is not None:
                    if bool(ours.get("flag")) != flagged:
                        continue
                    if flagged:
                        reasons.append(f"flagged ({ours['flag'].get('priority')})")
                if annotation_type:
                    if not any(a.get("type") == annotation_type for a in ours.get("annotations", [])):
                        continue
                    reasons.append(f"annotation {annotation_type}")
                matches.append({"index": i, "type": cell.get("cell_type"), "source": _preview(src, 200),
                                "match_reason": "; ".join(reasons) or "all cells",
                                "execution_count": cell.get("execution_count")})
            return {"matches": matches, "total": len(matches)}

    @mcp.tool()
    async def get_cell_dependencies(index: int, path: str | None = None) -> dict:
        """Which earlier cells define (or mutate) the variables this cell reads, and which names stay undefined.
        Static analysis of the source (IPython magics are understood); no kernel needed."""
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            infos = analyze(doc)
            out = an.dependencies(infos, index)
            out["defines"] = infos[index].defs
            out["uses"] = infos[index].uses
            if infos[index].syntax_error:
                out["syntax_error"] = infos[index].syntax_error
            return out

    @mcp.tool()
    async def get_affected_cells(index: int, transitive: bool = True, path: str | None = None) -> dict:
        """Later cells that read what this cell defines (until a later cell rebinds the name) — what to re-run after editing it."""
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            return an.affected(analyze(doc), index, transitive)

    @mcp.tool()
    async def get_variable_flow(variable_name: str, path: str | None = None) -> dict:
        """Every cell that defines, mutates, reads or deletes a variable, in notebook order."""
        async with opened(path) as (doc, _state):
            events = []
            for info in analyze(doc):
                for role, names in (("imports", list(info.imports)), ("defines", info.defs), ("mutates", info.mutates),
                                    ("uses", info.uses), ("deletes", info.deletes)):
                    if variable_name in names:
                        events.append({"cell_index": info.index, "role": role,
                                       "preview": _preview(info.source)})
            return {"variable": variable_name, "events": events, "total": len(events)}

    # ------------------------------------------------------------------ 4. batch

    @mcp.tool()
    async def execute_cells(
        indices: list[int] | None = None, stop_on_error: bool = True, timeout: int = 30, path: str | None = None
    ) -> dict:
        """Execute several code cells in order (all code cells when `indices` is omitted) in the notebook's kernel.
        Outputs, execution counts and timing metadata are written to the notebook; the run is recorded (run_id) for compare_cell_outputs."""
        async with opened(path) as (doc, state):
            targets = [doc.check_index(i) for i in indices] if indices is not None else list(range(len(doc.cells)))
            return await run_many(doc, state, targets, timeout, stop_on_error, "execute_cells")

    @mcp.tool()
    async def batch_edit_cells(edits: list[dict], dry_run: bool = False, path: str | None = None) -> dict:
        """Apply several edits atomically (all or nothing). Each edit is one of
        {"index", "find", "replace", "regex"?: bool, "count"?: int} or {"index", "source"} (full replacement).
        With dry_run=true nothing is written and the resulting sources are returned."""
        async with opened(path) as (doc, state):
            new_sources: dict[int, str] = {}
            results = []
            for n, edit in enumerate(edits):
                if "index" not in edit:
                    raise ExtrasError(f"Edit #{n} has no index.")
                index = doc.check_index(int(edit["index"]))
                src = new_sources.get(index, source_of(doc.cells[index]))
                if "source" in edit:
                    new_sources[index] = str(edit["source"])
                    results.append({"index": index, "replacements": 1, "success": True})
                    continue
                if "find" not in edit or "replace" not in edit:
                    raise ExtrasError(f"Edit #{n} needs find+replace or source.")
                count = int(edit.get("count", 0))
                if edit.get("regex"):
                    try:
                        updated, hits = re.subn(edit["find"], edit["replace"], src, count=count, flags=re.MULTILINE)
                    except re.error as exc:
                        raise ExtrasError(f"Edit #{n}: invalid regex: {exc}") from exc
                else:
                    hits = src.count(edit["find"])
                    if count:
                        hits = min(hits, count)
                    updated = src.replace(edit["find"], edit["replace"], count or -1)
                if hits == 0:
                    return {"success": False, "applied": False,
                            "message": f"Edit #{n}: {edit['find']!r} not found in cell {index}; no cell was changed.",
                            "results": results + [{"index": index, "replacements": 0, "success": False}]}
                new_sources[index] = updated
                results.append({"index": index, "replacements": hits, "success": True})
            if not dry_run:
                for index, src in new_sources.items():
                    if src != source_of(doc.cells[index]):
                        set_source(doc, state, index, src, "batch_edit_cells")
            out: dict[str, Any] = {"success": True, "applied": not dry_run, "results": results, "total_edits": len(results),
                                   "cells_changed": sorted(new_sources)}
            if dry_run:
                out["new_sources"] = {str(i): s for i, s in new_sources.items()}
            return out

    # ------------------------------------------------------------------ 5. outputs

    @mcp.tool()
    async def get_cell_output(
        index: int, output_type: str = "any", stream_name: str | None = None, max_chars: int = 20000,
        inline_image: bool = True, path: str | None = None
    ) -> Any:
        """Outputs of one cell filtered by mime type (image/png, image/jpeg, image/svg+xml, text/html, text/plain,
        application/json…) or output_type (stream, execute_result, display_data, error, any).
        Images come back as real image content unless inline_image=false."""
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            outputs = _outputs_of(doc.cells[index])
        items: list[dict] = []
        images: list[Image] = []
        for n, o in enumerate(outputs):
            kind = o.get("output_type")
            if output_type in ("any", kind):
                if kind == "stream" and stream_name and o.get("name") != stream_name:
                    continue
                if kind in ("execute_result", "display_data"):
                    for mime, value in (o.get("data") or {}).items():
                        if mime.startswith("image/") and mime != "image/svg+xml":
                            if inline_image:
                                images.append(Image(data=base64.b64decode("".join(value) if isinstance(value, list) else value), format=mime.split("/")[1]))
                                items.append({"output_index": n, "output_type": kind, "mime": mime, "inline": True,
                                              "metadata": (o.get("metadata") or {}).get(mime, {})})
                                break
                    else:
                        text = an.output_text(o)
                        items.append({"output_index": n, "output_type": kind, "mimes": sorted(o.get("data") or {}),
                                      "text": text[:max_chars], "truncated": len(text) > max_chars})
                    continue
                text = an.output_text(o)
                item = {"output_index": n, "output_type": kind, "text": text[:max_chars], "truncated": len(text) > max_chars}
                if kind == "stream":
                    item["name"] = o.get("name")
                if kind == "error":
                    item.update({"ename": o.get("ename"), "evalue": o.get("evalue")})
                items.append(item)
                continue
            data = o.get("data") or {}
            if output_type in data:
                value = data[output_type]
                value = "".join(value) if isinstance(value, list) else value
                meta = (o.get("metadata") or {}).get(output_type, {})
                if output_type.startswith("image/") and output_type != "image/svg+xml":
                    if inline_image:
                        images.append(Image(data=base64.b64decode(value), format=output_type.split("/")[1]))
                        items.append({"output_index": n, "output_type": output_type, "inline": True, "metadata": meta})
                    else:
                        items.append({"output_index": n, "output_type": output_type, "data": value, "metadata": meta})
                else:
                    text = value if isinstance(value, str) else __import__("json").dumps(value)
                    items.append({"output_index": n, "output_type": output_type, "data": text[:max_chars],
                                  "truncated": len(text) > max_chars, "metadata": meta})
        summary = {"cell_index": index, "output_type": output_type, "outputs": items, "total": len(items),
                   "available": sorted({o.get("output_type") for o in outputs} | {m for o in outputs for m in (o.get("data") or {})})}
        if images:
            return [summary, *images]
        return summary

    @mcp.tool()
    async def get_dataframe_output(
        index: int, format: str = "json", var_name: str | None = None, max_rows: int = 100, path: str | None = None
    ) -> dict:
        """A pandas DataFrame shown by a cell, as json (columns/index/data/dtypes), csv or html.
        Reads the cell's HTML table output; with var_name (or when the cell has no table but ends in a
        variable name) it asks the kernel for the full object with real dtypes."""
        if format not in ("json", "csv", "html"):
            raise ExtrasError("format must be json, csv or html")
        async with opened(path) as (doc, _state):
            index, cell = _require_code(doc, index)
            nb = copy.deepcopy(doc.nb)
            html = next((("".join(v) if isinstance(v, list) else v)
                         for o in _outputs_of(cell) for m, v in (o.get("data") or {}).items() if m == "text/html" and "<table" in ("".join(v) if isinstance(v, list) else v)), None)
            src = source_of(cell)
        name = var_name
        if not name and not html:
            last = _last_statement(an.transform(src)[0])
            if isinstance(last, ast.Expr) and isinstance(last.value, (ast.Name, ast.Attribute)):
                name = ast.unparse(last.value)
        if name:
            r = await helper(doc.path, nb, "dataframe", name=name, fmt=format, max_rows=max_rows)
            return {"cell_index": index, "source": "kernel", "dataframe": r}
        if not html:
            raise ExtrasError(f"Cell {index} has no HTML table output; pass var_name to read it from the kernel.")
        df = parse_html_dataframe(html)
        if df is None:
            raise ExtrasError(f"Could not parse a table in cell {index}'s HTML output.")
        df["data"] = df["data"][:max_rows]
        if format == "html":
            return {"cell_index": index, "html": html}
        if format == "csv":
            import csv
            import io

            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["", *df["columns"]])
            for idx, row in zip(df["index"], df["data"]):
                w.writerow([idx, *["" if v is None else v for v in row]])
            return {"cell_index": index, "csv": buf.getvalue(), "shape": df["shape"]}
        return {"cell_index": index, "dataframe": df}

    # ------------------------------------------------------------------ 6. annotations

    @mcp.tool()
    async def annotate_cell(index: int, note: str, type: str = "note", path: str | None = None) -> dict:
        """Attach a note (note/todo/fixme/warning/question/idea) to a cell. Stored in the cell's metadata, so it
        travels with the .ipynb; it does not change the source."""
        if type not in ANNOTATION_TYPES:
            raise ExtrasError(f"type must be one of {', '.join(ANNOTATION_TYPES)}")
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            ours = _ours(doc.cells[index])
            annotation = {"id": uuid.uuid4().hex[:8], "type": type, "note": note, "created_at": utcnow()}
            ours.setdefault("annotations", []).append(annotation)
            doc.set_cell_metadata(index, META_KEY, ours)
            return {"success": True, "cell_index": index, "annotation": annotation, "total_annotations": len(ours["annotations"])}

    @mcp.tool()
    async def get_cell_annotations(index: int, path: str | None = None) -> dict:
        """Annotations and flag of one cell."""
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            ours = _ours(doc.cells[index])
            return {"cell_index": index, "annotations": ours.get("annotations", []), "flag": ours.get("flag")}

    @mcp.tool()
    async def remove_annotation(index: int, annotation_id: str | None = None, path: str | None = None) -> dict:
        """Remove one annotation by id, or all annotations of the cell when annotation_id is omitted."""
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            ours = _ours(doc.cells[index])
            before = ours.get("annotations", [])
            kept = [a for a in before if annotation_id and a.get("id") != annotation_id]
            if annotation_id and len(kept) == len(before):
                raise ExtrasError(f"No annotation {annotation_id} on cell {index}.")
            if kept:
                ours["annotations"] = kept
            else:
                ours.pop("annotations", None)
            doc.set_cell_metadata(index, META_KEY, ours or None)
            return {"success": True, "cell_index": index, "removed": len(before) - len(kept)}

    @mcp.tool()
    async def list_annotations(type: str | None = None, path: str | None = None) -> dict:
        """All annotations in the notebook, optionally of one type (e.g. every todo)."""
        async with opened(path) as (doc, _state):
            items = []
            for i, cell in enumerate(doc.cells):
                for a in _ours(cell).get("annotations", []):
                    if type is None or a.get("type") == type:
                        items.append({"cell_index": i, **a, "preview": _preview(source_of(cell))})
            counts: dict[str, int] = {}
            for a in items:
                counts[a["type"]] = counts.get(a["type"], 0) + 1
            return {"annotations": items, "total": len(items), "by_type": counts}

    @mcp.tool()
    async def flag_cell(index: int, reason: str, priority: str = "medium", path: str | None = None) -> dict:
        """Flag a cell for review (low/medium/high/critical). Replaces an existing flag."""
        if priority not in PRIORITIES:
            raise ExtrasError(f"priority must be one of {', '.join(PRIORITIES)}")
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            ours = _ours(doc.cells[index])
            ours["flag"] = {"reason": reason, "priority": priority, "flagged_at": utcnow()}
            doc.set_cell_metadata(index, META_KEY, ours)
            return {"success": True, "cell_index": index, "flag": ours["flag"]}

    @mcp.tool()
    async def unflag_cell(index: int, path: str | None = None) -> dict:
        """Clear a cell's flag."""
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            ours = _ours(doc.cells[index])
            had = ours.pop("flag", None)
            doc.set_cell_metadata(index, META_KEY, ours or None)
            return {"success": True, "cell_index": index, "was_flagged": had is not None}

    @mcp.tool()
    async def list_flagged_cells(priority: str | None = None, path: str | None = None) -> dict:
        """Flagged cells, highest priority first."""
        async with opened(path) as (doc, _state):
            rank = {p: n for n, p in enumerate(reversed(PRIORITIES))}
            items = []
            for i, cell in enumerate(doc.cells):
                flag = _ours(cell).get("flag")
                if flag and (priority is None or flag.get("priority") == priority):
                    items.append({"index": i, **flag, "source_preview": _preview(source_of(cell))})
            items.sort(key=lambda f: (rank.get(f.get("priority"), 99), f["index"]))
            return {"flagged_cells": items, "total": len(items)}

    # ------------------------------------------------------------------ 7. timing and memory

    @mcp.tool()
    async def get_cell_execution_time(index: int, path: str | None = None) -> dict:
        """Last execution duration of a cell, from timing metadata (JupyterLab's "record timing" setting,
        the ExecuteTime nbextension, or cells run through this server)."""
        async with opened(path) as (doc, _state):
            index, cell = _require_code(doc, index)
            ms, finished = cell_timing(cell)
            if ms is None:
                return {"cell_index": index, "execution_time_ms": None, "message":
                        "No timing metadata. Run the cell through execute_cells, or enable Settings → Notebook → Record cell timing in JupyterLab."}
            return {"cell_index": index, "execution_time_ms": round(ms), "execution_time_human": an.human_ms(ms),
                    "last_executed": finished, "execution_count": cell.get("execution_count")}

    @mcp.tool()
    async def get_slowest_cells(top: int = 5, path: str | None = None) -> dict:
        """The slowest cells by last recorded execution time."""
        async with opened(path) as (doc, _state):
            timed = []
            untimed = 0
            for i, cell in enumerate(doc.cells):
                if cell.get("cell_type") != "code" or cell.get("execution_count") is None:
                    continue
                ms, _ = cell_timing(cell)
                if ms is None:
                    untimed += 1
                    continue
                timed.append({"index": i, "execution_time_ms": round(ms), "execution_time_human": an.human_ms(ms),
                              "source_preview": _preview(source_of(cell))})
            timed.sort(key=lambda r: -r["execution_time_ms"])
            total = sum(r["execution_time_ms"] for r in timed)
            for r in timed:
                r["share_of_total"] = round(r["execution_time_ms"] / total, 3) if total else None
            return {"slowest_cells": timed[:top], "timed_cells": len(timed), "executed_without_timing": untimed,
                    "total_time_ms": total, "total_time_human": an.human_ms(total)}

    @mcp.tool()
    async def get_cell_memory_usage(index: int, measure: bool = False, timeout: int = 120, path: str | None = None) -> dict:
        """Memory held by the variables a cell defines (deep size: pandas memory_usage(deep=True), numpy nbytes,
        recursive sizes), plus the kernel process RSS. measure=true re-runs the cell under tracemalloc to get
        the allocation peak (the cell's side effects happen again)."""
        async with opened(path) as (doc, _state):
            index, cell = _require_code(doc, index)
            info = analyze(doc)[index]
            names = sorted(set(info.defs) | set(info.mutates))
            nb = copy.deepcopy(doc.nb)
            src = source_of(cell)
        if measure:
            r = await helper(doc.path, nb, "measure", timeout=timeout, src=src, filename=f"<cell-{index}>", names=names)
            sizes = r.pop("variables")
        else:
            sizes = await helper(doc.path, nb, "sizes", names=names)
            r = {}
        proc = await helper(doc.path, nb, "process_memory")
        total = sum((v or {}).get("size_bytes", 0) for v in sizes.values())
        out: dict[str, Any] = {"cell_index": index, "memory_mb": round(total / 1048576, 3), "memory_human": an.human_bytes(total),
                               "variables": {k: (v or {}).get("size") for k, v in sizes.items() if v},
                               "not_in_kernel": [k for k, v in sizes.items() if not v],
                               "kernel_process": proc}
        if measure:
            out["measurement"] = {k: v for k, v in r.items()}
            out["measurement"]["allocated_peak"] = an.human_bytes(r.get("allocated_peak_bytes"))
        return out

    # ------------------------------------------------------------------ 8-9. smart insertion and templates

    async def insert(doc: NotebookDoc, state: NotebookState, at: int, cell_type: str, source: str) -> int:
        at = doc.insert_cell(at, new_cell(cell_type, source))
        state.record(cell_key(doc.cells[at], at), source, "inserted")
        return at

    @mcp.tool()
    async def insert_cell_after_imports(source: str, cell_type: str = "code", path: str | None = None) -> dict:
        """Insert a cell right after the notebook's opening import block (the leading run of import cells)."""
        async with opened(path) as (doc, state):
            infos = analyze(doc)
            last_import = None
            for info in infos:
                if info.cell_type != "code" or not info.source.strip():
                    continue
                if info.is_import_cell:
                    last_import = info.index
                elif last_import is not None or info.statements:
                    break
            at = (last_import + 1) if last_import is not None else next((i.index for i in infos if i.cell_type == "code"), len(infos))
            at = await insert(doc, state, at, cell_type, source)
            msg = (f"Cell inserted after imports (last import at index {last_import})" if last_import is not None
                   else "No import cell found; inserted before the first code cell")
            return {"success": True, "inserted_at": at, "message": msg}

    @mcp.tool()
    async def insert_cell_before_plots(source: str, cell_type: str = "code", path: str | None = None) -> dict:
        """Insert a cell before the first visualization cell (plot outputs, or calls into matplotlib/seaborn/plotly/
        altair/bokeh/plotnine/holoviews or pandas .plot/.hist)."""
        async with opened(path) as (doc, state):
            infos = analyze(doc)
            first = next((i.index for i in infos if i.plot_calls), None)
            at = first if first is not None else len(doc.cells)
            at = await insert(doc, state, at, cell_type, source)
            msg = (f"Cell inserted before first plot cell (now index {at + 1})" if first is not None
                   else "No plot cell found; appended at the end")
            return {"success": True, "inserted_at": at, "message": msg}

    @mcp.tool()
    async def insert_cleanup_cell(variables: list[str] | None = None, index: int | None = None, path: str | None = None) -> dict:
        """Insert a cell that deletes variables and runs gc. Without `variables`, picks data variables (not imports,
        functions or classes) defined before the insertion point that no cell from there on reads.
        Missing names are skipped at run time, so the cell never raises NameError."""
        async with opened(path) as (doc, state):
            at = len(doc.cells) if index is None else doc.check_index(index, allow_end=True)
            infos = analyze(doc)
            auto = variables is None
            if auto:
                later_uses = {n for info in infos[at:] for n in info.uses + info.mutates}
                keep = {n for info in infos for n in list(info.imports) + info.functions + info.classes}
                candidates: list[str] = []
                for info in infos[:at]:
                    for n in info.defs:
                        if n not in keep and n not in later_uses and n not in candidates and not n.startswith("__"):
                            candidates.append(n)
                variables = candidates
            if not variables:
                return {"success": False, "message": "No variables to clean up.", "cleaned_variables": []}
            names = ", ".join(repr(v) for v in variables)
            source = ("# Free memory held by intermediate variables\nimport gc\n"
                      f"for _name in ({names}{',' if len(variables) == 1 else ''}):\n"
                      "    globals().pop(_name, None)\n"
                      "del _name\ngc.collect()")
            at = await insert(doc, state, at, "code", source)
            return {"success": True, "inserted_at": at, "source": source, "cleaned_variables": variables, "auto_detected": auto}

    @mcp.tool()
    async def insert_dataframe_inspect_cell(df_var: str, index: int | None = None, path: str | None = None) -> dict:
        """Insert a cell that shows shape, dtypes/info, head, describe and missing values of a DataFrame.
        Default position: right after the cell that last defines `df_var`."""
        if not df_var.isidentifier():
            raise ExtrasError(f"{df_var!r} is not a variable name")
        source = (f"# DataFrame inspection: {df_var}\n"
                  f"print(f'Shape: {{{df_var}.shape}}')\n"
                  f"{df_var}.info()\n"
                  f"display({df_var}.head())\n"
                  f"display({df_var}.describe(include='all').T)\n"
                  f"_missing = {df_var}.isna().sum()\n"
                  f"display(_missing[_missing > 0].sort_values(ascending=False).to_frame('missing'))")
        async with opened(path) as (doc, state):
            if index is None:
                definers = [i.index for i in analyze(doc) if df_var in i.defs]
                index = definers[-1] + 1 if definers else len(doc.cells)
            at = await insert(doc, state, doc.check_index(index, allow_end=True), "code", source)
            return {"success": True, "inserted_at": at, "source": source}

    @mcp.tool()
    async def insert_plot_cell(
        data_var: str, x: str | None = None, y: str | list[str] | None = None, plot_type: str = "line",
        index: int | None = None, title: str | None = None, path: str | None = None
    ) -> dict:
        """Insert a matplotlib cell plotting columns of a DataFrame: line, bar, barh, scatter, hist, box, area, pie.
        Default position: after the cell that last defines `data_var`."""
        kinds = ("line", "bar", "barh", "scatter", "hist", "box", "area", "pie")
        if plot_type not in kinds:
            raise ExtrasError(f"plot_type must be one of {', '.join(kinds)}")
        if not data_var.isidentifier():
            raise ExtrasError(f"{data_var!r} is not a variable name")
        if plot_type == "scatter" and not (x and y):
            raise ExtrasError("A scatter plot needs x and y")
        args = [f"kind={plot_type!r}"]
        if x and plot_type not in ("hist", "box"):
            args.append(f"x={x!r}")
        if y:
            args.append(f"y={y!r}")
        label = title or (f"{y} by {x}" if x and y else f"{data_var} ({plot_type})")
        args += ["figsize=(10, 6)", f"title={label!r}"]
        source = ("import matplotlib.pyplot as plt\n\n"
                  f"ax = {data_var}.plot({', '.join(args)})\n"
                  + (f"ax.set_xlabel({x!r})\n" if x and plot_type not in ("hist", "box", "pie") else "")
                  + (f"ax.set_ylabel({y!r})\n" if isinstance(y, str) and plot_type not in ("hist", "pie") else "")
                  + "plt.tight_layout()\nplt.show()")
        async with opened(path) as (doc, state):
            if index is None:
                definers = [i.index for i in analyze(doc) if data_var in i.defs]
                index = definers[-1] + 1 if definers else len(doc.cells)
            at = await insert(doc, state, doc.check_index(index, allow_end=True), "code", source)
            return {"success": True, "inserted_at": at, "source": source}

    @mcp.tool()
    async def insert_error_handling_cell(
        target_index: int, error_message: str | None = None, reraise: bool = False, path: str | None = None
    ) -> dict:
        """Wrap a code cell in try/except. On error it prints the message and traceback; names the cell defines are
        set to None so later cells fail clearly (or the error is re-raised with reraise=true). A trailing
        expression is wrapped in display() so it still shows."""
        async with opened(path) as (doc, state):
            index, cell = _require_code(doc, target_index)
            original = source_of(cell)
            info = analyze(doc)[index]
            if info.has_magic:
                raise ExtrasError("The cell uses IPython magics or shell commands, which cannot go inside try/except.")
            if info.syntax_error:
                raise ExtrasError(f"The cell has a syntax error: {info.syntax_error}")
            body = original.rstrip("\n")
            last = _last_statement(body)
            if isinstance(last, ast.Expr) and not (isinstance(last.value, ast.Call) and isinstance(last.value.func, ast.Name)
                                                   and last.value.func.id in ("print", "display")):
                body = _replace_lines(body, last, f"display({ast.get_source_segment(body, last.value)})")
            message = error_message or f"Error in cell {index}"
            handler = [f"    print(f{(message + ': {type(_exc).__name__}: {_exc}')!r})",
                       "    import traceback",
                       "    traceback.print_exc()"]
            if reraise:
                handler.append("    raise")
            else:
                handler += [f"    {n} = None" for n in info.defs if n not in info.functions and n not in info.classes]
            new_source = "try:\n" + _indent_body(body) + "\nexcept Exception as _exc:\n" + "\n".join(handler)
            set_source(doc, state, index, new_source, "insert_error_handling_cell")
            return {"success": True, "modified_index": index, "original_source": original, "new_source": new_source}

    # ------------------------------------------------------------------ 10. kernel variables

    @mcp.tool()
    async def list_kernel_variables(
        filter_type: str = "user", sort_by: str = "name", limit: int = 200, path: str | None = None
    ) -> dict:
        """Variables in the notebook's kernel with type, deep size and shape. filter_type: user (default; hides
        modules, IPython internals and _private names), all, data, functions, modules. sort_by: name or size."""
        if filter_type not in ("user", "all", "data", "functions", "modules"):
            raise ExtrasError("filter_type must be user, all, data, functions or modules")
        async with opened(path) as (doc, _state):
            nb = copy.deepcopy(doc.nb)
        return await helper(doc.path, nb, "list_vars", filter_type=filter_type, sort_by=sort_by, limit=limit)

    @mcp.tool()
    async def get_variable_info(var_name: str, path: str | None = None) -> dict:
        """Type, size, shape and structure of one kernel variable (dotted names allowed): DataFrame columns, dtypes and
        null counts, array dtype, dict keys, element types, signature and doc of callables."""
        async with opened(path) as (doc, _state):
            nb = copy.deepcopy(doc.nb)
        return await helper(doc.path, nb, "var_info", name=var_name)

    @mcp.tool()
    async def get_variable_value(var_name: str, max_chars: int = 1000, format: str = "repr", path: str | None = None) -> dict:
        """Value of a kernel variable as repr, str or json, truncated to max_chars."""
        if format not in ("repr", "str", "json"):
            raise ExtrasError("format must be repr, str or json")
        async with opened(path) as (doc, _state):
            nb = copy.deepcopy(doc.nb)
        return await helper(doc.path, nb, "var_value", name=var_name, max_chars=max_chars, fmt=format)

    @mcp.tool()
    async def check_cell_variables(index: int, check_kernel: bool = True, path: str | None = None) -> dict:
        """Names a cell reads that no earlier cell defines, names it defines, and (with check_kernel) whether the
        missing names exist in the live kernel anyway (hidden state from deleted or out-of-order cells)."""
        async with opened(path) as (doc, _state):
            index = doc.check_index(index)
            infos = analyze(doc)
            dep = an.dependencies(infos, index)
            nb = copy.deepcopy(doc.nb)
        info = infos[index]
        warnings = []
        later = {d["variable"]: d["cell_index"] for d in dep["defined_only_later"]}
        for name in dep["undefined_variables"]:
            if name in later:
                warnings.append(f"Variable '{name}' is only defined later, in cell {later[name]}")
            else:
                warnings.append(f"Variable '{name}' used but not defined in previous cells")
        out: dict[str, Any] = {"cell_index": index, "source": info.source, "undefined": dep["undefined_variables"],
                               "defined": info.defs, "uses": info.uses,
                               "provided_by": dep["depends_on"], "warnings": warnings}
        if info.syntax_error:
            out["syntax_error"] = info.syntax_error
        if check_kernel and dep["undefined_variables"]:
            try:
                present = await helper(doc.path, nb, "defined", names=dep["undefined_variables"])
                out["in_kernel"] = present
                hidden = [n for n, ok in present.items() if ok]
                if hidden:
                    warnings.append("Hidden state: " + ", ".join(hidden) + " exist in the kernel but no earlier cell defines them; a fresh run will fail.")
            except ExtrasError as exc:
                out["kernel_check"] = f"skipped: {exc}"
        return out

    # ------------------------------------------------------------------ 11. validation

    @mcp.tool()
    async def validate_notebook(large_output_chars: int = 100000, path: str | None = None) -> dict:
        """Static health check: nbformat schema, syntax errors, error outputs, cells never executed, out-of-order
        execution, names used before any cell defines them, unused imports, empty and oversized outputs."""
        import nbformat

        async with opened(path) as (doc, _state):
            nb = copy.deepcopy(doc.nb)
        issues: list[dict] = []
        try:
            nbformat.validate(nb)
        except Exception as exc:  # nbformat raises ValidationError subclasses
            issues.append({"type": "schema", "cell_index": None, "severity": "error", "message": str(exc).splitlines()[0][:300]})
        infos = an.analyze_notebook(nb)
        last_count = 0
        last_index = None
        all_uses = {n for i in infos for n in i.uses + i.mutates}
        executed = [c.get("execution_count") for c in nb.cells if c.get("cell_type") == "code" and c.get("execution_count") is not None]
        for i, (cell, info) in enumerate(zip(nb.cells, infos)):
            if cell.get("cell_type") != "code":
                continue
            src = source_of(cell)
            if not src.strip():
                issues.append({"type": "empty_cell", "cell_index": i, "severity": "info", "message": "Empty code cell"})
                continue
            if info.syntax_error:
                issues.append({"type": "syntax_error", "cell_index": i, "severity": "error", "message": info.syntax_error})
            err = _has_error(cell)
            if err:
                issues.append({"type": "execution_error", "cell_index": i, "severity": "error",
                               "message": f"Cell has execution error: {err['ename']}: {err['evalue']}"})
            count = cell.get("execution_count")
            if count is None:
                if executed:
                    issues.append({"type": "not_executed", "cell_index": i, "severity": "warning", "message": "Cell has not been executed"})
            else:
                if count <= last_count:
                    issues.append({"type": "out_of_order", "cell_index": i, "severity": "warning",
                                   "message": f"Executed out of order (execution_count: {count}, previous: {last_count} in cell {last_index})"})
                last_count, last_index = count, i
            dep = an.dependencies(infos, i)
            later = {d["variable"]: d["cell_index"] for d in dep["defined_only_later"]}
            for name in dep["undefined_variables"]:
                if name in later:
                    issues.append({"type": "defined_later", "cell_index": i, "severity": "error",
                                   "message": f"Uses '{name}', which is only defined later (cell {later[name]})"})
                else:
                    issues.append({"type": "undefined_variable", "cell_index": i, "severity": "error",
                                   "message": f"Uses undefined variable '{name}'"})
            for alias, module in info.imports.items():
                if alias not in all_uses and not alias.startswith("_") and module.split(".")[0] not in ("__future__",):
                    issues.append({"type": "unused_import", "cell_index": i, "severity": "info",
                                   "message": f"Import '{alias}' ({module}) is never used"})
            size = sum(len(an.output_text(o)) for o in _outputs_of(cell))
            if size > large_output_chars:
                issues.append({"type": "large_output", "cell_index": i, "severity": "info",
                               "message": f"Outputs hold {size} characters of text; consider clearing them"})
        counts: dict[str, int] = {}
        for it in issues:
            counts[it["type"]] = counts.get(it["type"], 0) + 1
        return {"valid": not any(i["severity"] == "error" for i in issues), "issues": issues, "total_issues": len(issues),
                "by_type": counts,
                "cells_with_errors": len({i["cell_index"] for i in issues if i["type"] == "execution_error"}),
                "cells_not_executed": counts.get("not_executed", 0),
                "execution_order_issues": counts.get("out_of_order", 0)}

    @mcp.tool()
    async def check_reproducibility(
        timeout: int = 300, cell_timeout: int = 120, ignore_images: bool = False, update_notebook: bool = False,
        path: str | None = None
    ) -> dict:
        """Run the notebook top to bottom in a NEW, separate kernel and compare each cell's outputs with the ones
        saved in the notebook. The user's kernel is not touched; the notebook is not changed unless
        update_notebook=true (then the fresh outputs are written). The run is recorded for compare_cell_outputs."""
        b = get_backend()
        async with opened(path) as (doc, state):
            nb = copy.deepcopy(doc.nb)
            nb_path = doc.path

        def run() -> tuple[list[dict], dict[str, dict], int, list[tuple[int, ExecResult]]]:
            summary, runs, results = [], {}, []
            import time as _t

            t0 = _t.monotonic()
            with b.ephemeral_kernel(nb_path, nb) as k:
                for i, cell in enumerate(nb.cells):
                    if cell.get("cell_type") != "code" or not source_of(cell).strip():
                        continue
                    left = timeout - (_t.monotonic() - t0)
                    if left <= 0:
                        summary.append({"index": i, "status": "skipped", "reason": "total timeout"})
                        continue
                    r = k.execute(source_of(cell), timeout=min(cell_timeout, left))
                    results.append((i, r))
                    runs[cell_key(cell, i)] = {"index": i, "status": r.status, "outputs": an.normalize_outputs(r.outputs)}
                    summary.append({"index": i, "status": r.status, "duration_ms": r.duration_ms,
                                    **({"error": {k_: r.error.get(k_) for k_ in ("ename", "evalue")}} if r.error else {})})
            return summary, runs, int((_t.monotonic() - t0) * 1000), results

        summary, runs, total_ms, results = await asyncio.to_thread(run)

        def comparable(outs: list[dict]) -> list[dict]:
            if not ignore_images:
                return outs
            return [{k: v for k, v in o.items() if not k.startswith("image/")} for o in outs]

        different, new, missing = [], [], []
        for i, cell in enumerate(nb.cells):
            key = cell_key(cell, i)
            if key not in runs:
                continue
            saved = comparable(an.normalize_outputs(_outputs_of(cell)))
            fresh = comparable(runs[key]["outputs"])
            if saved == fresh:
                continue
            if not saved:
                new.append(i)
            elif not fresh:
                missing.append(i)
            else:
                different.append({"cell_index": i, "diff": an.diff_text(an.outputs_as_text(saved), an.outputs_as_text(fresh), "saved", "fresh")[:3000]})
        failed = [s for s in summary if s["status"] in ("error", "timeout")]
        skipped = [s for s in summary if s["status"] == "skipped"]
        reproducible = not failed and not skipped and not different and not missing
        async with opened(nb_path) as (doc, state):
            run_id = state.add_run("check_reproducibility", runs, {"status": "ok" if reproducible else "error",
                                                                    "duration_ms": total_ms, "passed": reproducible})
            if update_notebook:
                for i, r in results:
                    if i < len(doc.cells) and cell_key(doc.cells[i], i) == cell_key(nb.cells[i], i):
                        doc.set_outputs(i, r.outputs, r.execution_count)
                        doc.set_cell_metadata(i, "execution", {"iopub.execute_input": r.started, "shell.execute_reply": r.ended})
        return {"reproducible": reproducible, "run_id": run_id,
                "execution_summary": {"total_cells": sum(1 for c in nb.cells if c.get("cell_type") == "code"),
                                      "executed": len(summary) - len(skipped), "failed": len(failed), "skipped": len(skipped),
                                      "total_time_ms": total_ms},
                "failures": failed,
                "output_comparison": {"cells_with_different_outputs": different, "cells_with_new_outputs": new,
                                      "cells_with_missing_outputs": missing},
                "notebook_updated": update_notebook}

    # ------------------------------------------------------------------ 12. output comparison

    def outputs_for(ref: str, state: NotebookState, doc: NotebookDoc, index: int) -> list[dict]:
        cell = doc.cells[index]
        key = cell_key(cell, index)
        if ref == "current":
            return an.normalize_outputs(_outputs_of(cell))
        if ref.startswith("baseline:"):
            base = state.get_baseline(ref.split(":", 1)[1])
            if not base or key not in base["cells"]:
                raise ExtrasError(f"Baseline {ref.split(':', 1)[1]!r} has no outputs for cell {index}.")
            return base["cells"][key]["outputs"]
        run = state.get_run(ref)
        if run is None:
            raise ExtrasError(f"Unknown run {ref!r}. Use list_runs, 'latest', 'current' or 'baseline:<name>'.")
        if key not in run["cells"]:
            raise ExtrasError(f"Run {ref} did not execute cell {index}.")
        return run["cells"][key]["outputs"]

    def describe_diff(a: list[dict], b: list[dict], a_name: str, b_name: str) -> dict:
        ta, tb = an.outputs_as_text(a), an.outputs_as_text(b)
        nums_a = re.findall(r"-?\d+(?:\.\d+)?", ta)
        nums_b = re.findall(r"-?\d+(?:\.\d+)?", tb)
        changed = [f"{x} vs {y}" for x, y in zip(nums_a, nums_b) if x != y][:10]
        summary = ("Values differ: " + ", ".join(changed)) if changed and len(nums_a) == len(nums_b) else "Output changed"
        return {a_name: ta, b_name: tb, "difference": summary, "unified_diff": an.diff_text(ta, tb, a_name, b_name)}

    @mcp.tool()
    async def compare_cell_outputs(index: int, run1_id: str, run2_id: str = "current", path: str | None = None) -> dict:
        """Compare a cell's outputs between two runs. A run id is one from execute_cells / execute_section /
        check_reproducibility (see list_runs), 'latest', 'current' (outputs saved in the notebook) or 'baseline:<name>'.
        Memory addresses are masked and images compared by hash."""
        async with opened(path) as (doc, state):
            index = doc.check_index(index)
            a = outputs_for(run1_id, state, doc, index)
            b_ = outputs_for(run2_id, state, doc, index)
        if a == b_:
            return {"cell_index": index, "outputs_match": True}
        return {"cell_index": index, "outputs_match": False, "diff": describe_diff(a, b_, "run1", "run2")}

    @mcp.tool()
    async def list_runs(path: str | None = None) -> dict:
        """Recorded runs (newest first) usable with compare_cell_outputs, plus saved baselines."""
        async with opened(path) as (doc, state):
            baselines = {name: {"saved_at": b["timestamp"], "cells": len(b["cells"])} for name, b in state.data["baselines"].items()}
            return {"runs": state.list_runs(), "baselines": baselines}

    @mcp.tool()
    async def save_cell_output_baseline(index: int | None = None, baseline_name: str = "default", path: str | None = None) -> dict:
        """Save a cell's current outputs (all code cells when index is omitted) as a named baseline."""
        async with opened(path) as (doc, state):
            base = state.get_baseline(baseline_name) or {"cells": {}}
            targets = [doc.check_index(index)] if index is not None else [i for i, c in enumerate(doc.cells) if c.get("cell_type") == "code"]
            cells = dict(base["cells"])
            for i in targets:
                cell = doc.cells[i]
                cells[cell_key(cell, i)] = {"index": i, "outputs": an.normalize_outputs(_outputs_of(cell))}
            state.set_baseline(baseline_name, cells)
            return {"success": True, "cell_index": index, "cells_saved": len(targets), "baseline_name": baseline_name,
                    "saved_at": state.get_baseline(baseline_name)["timestamp"]}

    @mcp.tool()
    async def compare_with_baseline(index: int | None = None, baseline_name: str = "default", path: str | None = None) -> dict:
        """Compare current outputs with a saved baseline: one cell, or every cell the baseline holds when index is omitted."""
        async with opened(path) as (doc, state):
            base = state.get_baseline(baseline_name)
            if not base:
                raise ExtrasError(f"No baseline named {baseline_name!r}. Save one with save_cell_output_baseline.")
            if index is not None:
                index = doc.check_index(index)
                saved = outputs_for(f"baseline:{baseline_name}", state, doc, index)
                current = outputs_for("current", state, doc, index)
                out: dict[str, Any] = {"cell_index": index, "matches_baseline": saved == current, "baseline_name": baseline_name}
                if saved != current:
                    out["diff"] = describe_diff(saved, current, "baseline", "current")
                return out
            keys = {cell_key(c, i): i for i, c in enumerate(doc.cells)}
            changed, missing = [], []
            for key, entry in base["cells"].items():
                if key not in keys:
                    missing.append(entry["index"])
                    continue
                i = keys[key]
                current = an.normalize_outputs(_outputs_of(doc.cells[i]))
                if current != entry["outputs"]:
                    changed.append({"cell_index": i, **describe_diff(entry["outputs"], current, "baseline", "current")})
            return {"matches_baseline": not changed and not missing, "baseline_name": baseline_name,
                    "cells_compared": len(base["cells"]), "changed": changed, "cells_no_longer_present": missing}

    # ------------------------------------------------------------------ 13. profiling and debugging

    @mcp.tool()
    async def timeit_cell(index: int, number: int = 7, repeat: int = 3, timeout: int = 300, path: str | None = None) -> dict:
        """Time a code cell with IPython's %%timeit in the notebook's kernel (number=0 picks the loop count
        automatically). The cell's code runs number*repeat times, with its side effects."""
        async with opened(path) as (doc, _state):
            index, cell = _require_code(doc, index)
            nb = copy.deepcopy(doc.nb)
        r = await helper(doc.path, nb, "timeit", timeout=timeout, src=source_of(cell), number=number, repeat=repeat)
        return {"cell_index": index, **r}

    @mcp.tool()
    async def profile_cell(index: int, sort_by: str = "time", top: int = 10, timeout: int = 300, path: str | None = None) -> dict:
        """Run a code cell under cProfile in the notebook's kernel and return the top functions
        (sort_by: time, cumulative or calls). The cell runs once, with its side effects."""
        if sort_by not in ("time", "cumulative", "calls"):
            raise ExtrasError("sort_by must be time, cumulative or calls")
        async with opened(path) as (doc, _state):
            index, cell = _require_code(doc, index)
            nb = copy.deepcopy(doc.nb)
        r = await helper(doc.path, nb, "profile", timeout=timeout, src=source_of(cell), filename=f"<cell-{index}>",
                         sort_by=sort_by, top=top)
        return {"cell_index": index, **r}

    @mcp.tool()
    async def debug_cell(
        index: int, breakpoint_line: int | None = None, condition: str | None = None, timeout: int = 120,
        path: str | None = None
    ) -> dict:
        """Run a code cell in the kernel and capture variables: at `breakpoint_line` (1-based line in the cell; up to
        5 hits, optionally only when `condition` is true) and, if it raises, the local variables at the failing line.
        This is a snapshot debugger, not an interactive pdb session; the cell runs to completion."""
        async with opened(path) as (doc, _state):
            index, cell = _require_code(doc, index)
            nb = copy.deepcopy(doc.nb)
        src = source_of(cell)
        if breakpoint_line is not None and not 1 <= breakpoint_line <= len(src.splitlines()):
            raise ExtrasError(f"breakpoint_line must be between 1 and {len(src.splitlines())}")
        r = await helper(doc.path, nb, "debug", timeout=timeout, src=src, filename=f"<cell-{index}>",
                         breakpoint_line=breakpoint_line, condition=condition)
        hits = r["breakpoint_hits"]
        out: dict[str, Any] = {"cell_index": index, "debug_session_started": False, "mode": "snapshot",
                               "breakpoint_hits": hits, "error": r["error"]}
        if hits:
            out["variables_at_breakpoint"] = {k: v["repr"] for k, v in hits[0]["variables"].items()}
            out["message"] = f"Breakpoint at line {breakpoint_line} hit {len(hits)} time(s) (first {min(len(hits), 5)} captured)."
        elif breakpoint_line is not None:
            out["message"] = f"Line {breakpoint_line} was never reached" + (" with the condition true." if condition else ".")
        if r["error"]:
            line = r["error"].get("line")
            out["message"] = (out.get("message", "") + f" The cell raised {r['error']['ename']}" + (f" at line {line}." if line else ".")).strip()
        return out

    # ------------------------------------------------------------------ 14. refactoring

    @mcp.tool()
    async def extract_to_function(
        index: int, func_name: str, params: list[str] | None = None, return_vars: list[str] | None = None,
        docstring: str | None = None, path: str | None = None
    ) -> dict:
        """Turn a code cell into a function: a new cell with `def func_name(params)` is inserted at `index`, and the
        original cell (now index+1) becomes the call. Params default to the names the cell reads from earlier cells
        (imports, functions and classes stay global); return values default to the names it defines that later cells read."""
        if not func_name.isidentifier():
            raise ExtrasError(f"{func_name!r} is not a valid function name")
        async with opened(path) as (doc, state):
            index, cell = _require_code(doc, index)
            infos = analyze(doc)
            info = infos[index]
            if info.has_magic:
                raise ExtrasError("The cell uses IPython magics or shell commands; they cannot move into a function.")
            if info.syntax_error:
                raise ExtrasError(f"The cell has a syntax error: {info.syntax_error}")
            globals_ok = {n for i in infos for n in list(i.imports) + i.functions + i.classes}
            if params is None:
                params = [n for n in info.uses if n not in globals_ok]
            later = an.affected(infos, index, transitive=False)
            used_later = sorted({v for a in later["affects"] for v in a["variables_used"]})
            if return_vars is None:
                return_vars = [n for n in info.defs if n in used_later and n not in info.functions and n not in info.classes]
            body = source_of(cell).rstrip("\n")
            last = _last_statement(body)
            returns_expr = False
            if not return_vars and isinstance(last, ast.Expr):
                body = _replace_lines(body, last, f"return {ast.get_source_segment(body, last.value)}")
                returns_expr = True
            lines = [f"def {func_name}({', '.join(params)}):"]
            if docstring:
                lines.append(textwrap.indent(repr(docstring) if "\n" not in docstring else f'"""{docstring}"""', "    "))
            lines.append(_indent_body(body))
            if return_vars:
                lines.append(f"    return {', '.join(return_vars)}")
            function_source = "\n".join(lines)
            call = f"{func_name}({', '.join(params)})"
            call_source = f"{', '.join(return_vars)} = {call}" if return_vars else call
            set_source(doc, state, index, call_source, "extract_to_function")
            await insert(doc, state, index, "code", function_source)
            warnings = []
            if [n for n in info.mutates if n not in params]:
                warnings.append("The cell mutates globals that are not parameters: " + ", ".join(n for n in info.mutates if n not in params))
            return {"success": True, "function_cell_index": index, "updated_cell_index": index + 1,
                    "function_source": function_source, "call_source": call_source, "params": params,
                    "return_vars": return_vars, "returns_last_expression": returns_expr,
                    "later_cells_using_results": [a["cell_index"] for a in later["affects"]], "warnings": warnings}

    @mcp.tool()
    async def merge_cells(indices: list[int], separator: str = "\n\n", add_markers: bool = False, path: str | None = None) -> dict:
        """Merge consecutive cells of the same type into the first one. Outputs of a merged code cell are cleared."""
        async with opened(path) as (doc, state):
            idx = sorted({doc.check_index(i) for i in indices})
            if len(idx) < 2:
                raise ExtrasError("Give at least two cell indices.")
            if idx != list(range(idx[0], idx[-1] + 1)):
                raise ExtrasError(f"Cells must be consecutive; got {idx}. Move cells first if needed.")
            types = {doc.cells[i].get("cell_type") for i in idx}
            if len(types) != 1:
                raise ExtrasError(f"Cells must have the same type; got {sorted(types)}.")
            comment = "#" if "code" in types else "<!--"
            parts = []
            for i in idx:
                src = source_of(doc.cells[i]).strip("\n")
                if add_markers:
                    src = (f"# Cell {i}\n" if comment == "#" else f"<!-- Cell {i} -->\n") + src
                parts.append(src)
            merged = separator.join(parts)
            first = idx[0]
            set_source(doc, state, first, merged, "merge_cells")
            for i in reversed(idx[1:]):
                doc.delete_cell(i)
            if "code" in types:
                doc.set_outputs(first, [], None)
            return {"success": True, "merged_index": first, "deleted_indices": idx[1:], "merged_source": merged}

    @mcp.tool()
    async def split_cell(index: int, at_line: int, path: str | None = None) -> dict:
        """Split a cell in two: lines before `at_line` (1-based) stay, line `at_line` onwards moves to a new cell below."""
        async with opened(path) as (doc, state):
            index = doc.check_index(index)
            cell = doc.cells[index]
            lines = source_of(cell).split("\n")
            if not 2 <= at_line <= len(lines):
                raise ExtrasError(f"at_line must be between 2 and {len(lines)} for this {len(lines)}-line cell")
            first = "\n".join(lines[: at_line - 1]).rstrip("\n")
            second = "\n".join(lines[at_line - 1 :]).strip("\n")
            set_source(doc, state, index, first, "split_cell")
            ctype = cell.get("cell_type", "code")
            if ctype == "code":
                doc.set_outputs(index, [], None)
            await insert(doc, state, index + 1, ctype, second)
            return {"success": True, "first_cell_index": index, "second_cell_index": index + 1,
                    "first_cell_source": first, "second_cell_source": second}

    # ------------------------------------------------------------------ 15. sections

    @mcp.tool()
    async def list_sections(path: str | None = None) -> dict:
        """Markdown headings (ATX #, setext and <h1>-<h6>) with level, number like '2.1' and cell index."""
        async with opened(path) as (doc, _state):
            sections = an.list_sections(doc.nb)
            for pos, s in enumerate(sections):
                nxt = next((t["cell_index"] for t in sections[pos + 1 :] if t["level"] <= s["level"] and t["cell_index"] != s["cell_index"]), len(doc.cells))
                s["cell_count"] = nxt - s["cell_index"] - 1
            return {"sections": sections, "total": len(sections)}

    @mcp.tool()
    async def get_section_cells(section: str, include_subsections: bool = True, path: str | None = None) -> dict:
        """Cells under a heading (match by exact title, case-insensitive title, number like '2.1', or unique substring)."""
        async with opened(path) as (doc, _state):
            try:
                return an.section_cells(doc.nb, section, include_subsections)
            except ValueError as exc:
                raise ExtrasError(str(exc)) from exc

    @mcp.tool()
    async def execute_section(
        section: str, timeout: int = 30, stop_on_error: bool = True, include_subsections: bool = True, path: str | None = None
    ) -> dict:
        """Execute every code cell under a heading, in order, in the notebook's kernel."""
        async with opened(path) as (doc, state):
            try:
                sec = an.section_cells(doc.nb, section, include_subsections)
            except ValueError as exc:
                raise ExtrasError(str(exc)) from exc
            r = await run_many(doc, state, sec["code_cell_indices"], timeout, stop_on_error, "execute_section")
            return {"success": r["success"], "section": sec["section"], "executed_cells": [x["index"] for x in r["results"] if "skipped" not in x],
                    "total_executed": r["executed"], "failed": r["failed"], "total_time_ms": r["total_time_ms"],
                    "results": r["results"], "run_id": r["run_id"], **({"stopped_at": r["stopped_at"]} if "stopped_at" in r else {})}

    @mcp.tool()
    async def insert_section_header(title: str, after_index: int, level: int = 1, path: str | None = None) -> dict:
        """Insert a markdown heading after cell `after_index` (-1 inserts at the top)."""
        if not 1 <= level <= 6:
            raise ExtrasError("level must be between 1 and 6")
        source = "#" * level + " " + title.strip()
        async with opened(path) as (doc, state):
            at = 0 if after_index == -1 else doc.check_index(after_index) + 1
            at = await insert(doc, state, at, "markdown", source)
            return {"success": True, "inserted_at": at, "source": source, "level": level}
