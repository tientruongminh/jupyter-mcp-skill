"""Static analysis of notebook cells: names defined/used, imports, plots, sections.

Everything here works on the saved notebook only; nothing runs in a kernel.
Magics and shell escapes are rewritten by IPython's input transformer before
parsing, so ``%time x = f()`` still counts as defining ``x``.
"""

from __future__ import annotations

import ast
import builtins
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .backend import source_of

BUILTIN_NAMES = set(dir(builtins)) | {
    "display",
    "get_ipython",
    "In",
    "Out",
    "_",
    "__",
    "___",
    "exit",
    "quit",
    "__name__",
    "__file__",
    "__builtins__",
    "__doc__",
}

PLOT_MODULES = ("matplotlib", "seaborn", "plotly", "altair", "bokeh", "plotnine", "holoviews", "hvplot")
PLOT_MIME_PREFIXES = (
    "image/",
    "application/vnd.plotly",
    "application/vnd.vegalite",
    "application/vnd.vega",
    "application/vnd.bokehjs",
    "application/vnd.holoviews",
)
PANDAS_PLOT_ATTRS = {"plot", "hist", "boxplot", "scatter_matrix"}


# Magics whose argument / body is ordinary Python that runs in the user namespace.
_CODE_CELL_MAGICS = {"time", "timeit", "capture", "prun", "memit", "debug", "markdown_python"}
_CODE_LINE_MAGICS = {"time", "timeit", "prun", "memit", "debug"}
_LINE_MAGIC = re.compile(r"^(\s*)%(\w+)((?:\s+-\S+(?:\s+\d+)?)*)\s+(.*)$")


def transform(source: str) -> tuple[str, bool]:
    """Return (python source, had_magics)."""
    had_magic = bool(re.search(r"^\s*(%|!)", source, re.M))
    if not had_magic:
        return source, False
    lines = source.splitlines()
    if lines and lines[0].lstrip().startswith("%%"):
        name = lines[0].lstrip()[2:].split()[0] if lines[0].lstrip()[2:].split() else ""
        if name not in _CODE_CELL_MAGICS:
            return "", True  # %%bash, %%html, %%writefile ...: no Python
        lines = lines[1:]
    unwrapped = []
    for line in lines:
        m = _LINE_MAGIC.match(line)
        if m and m.group(2) in _CODE_LINE_MAGICS:
            unwrapped.append(m.group(1) + m.group(4))
        else:
            unwrapped.append(line)
    text = "\n".join(unwrapped)
    try:
        from IPython.core.inputtransformer2 import TransformerManager

        return TransformerManager().transform_cell(text), True
    except Exception:
        return "\n".join("" if re.match(r"^\s*(%|!)", ln) else ln for ln in text.splitlines()), True


# --------------------------------------------------------------------------
# Name collection
# --------------------------------------------------------------------------


class _Scope:
    """Free-name analysis for one function/lambda/comprehension/class body."""

    @staticmethod
    def target_names(node: ast.AST) -> set[str]:
        names: set[str] = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store, ast.Del)):
                names.add(sub.id)
        return names


def _arg_names(args: ast.arguments) -> set[str]:
    out = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
    if args.vararg:
        out.add(args.vararg.arg)
    if args.kwarg:
        out.add(args.kwarg.arg)
    return out


def _local_stores(body: Iterable[ast.AST]) -> tuple[set[str], set[str]]:
    """Names bound in a function body (not descending into nested scopes) and its globals."""
    stores: set[str] = set()
    globals_: set[str] = set()

    def visit(node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stores.add(node.name)
            for d in node.decorator_list:
                visit(d)
            return
        if isinstance(node, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            return
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            globals_.update(node.names)
            return
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            stores.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name != "*":
                    stores.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            stores.add(node.name)
        elif isinstance(node, ast.MatchAs) and node.name:
            stores.add(node.name)
        elif isinstance(node, ast.MatchStar) and node.name:
            stores.add(node.name)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for n in body:
        visit(n)
    return stores - globals_, globals_


def _free_loads(node: ast.AST, bound: set[str]) -> tuple[set[str], set[str]]:
    """Loads inside ``node`` not bound in it; also names it declares ``global`` and assigns.

    ``node`` is evaluated *later* (function body) or *now* (expression); the
    caller decides how to treat the result.
    """
    loads: set[str] = set()
    global_stores: set[str] = set()

    def walk(n: ast.AST, local: set[str]) -> None:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in n.decorator_list:
                walk(d, local)
            for default in n.args.defaults + [d for d in n.args.kw_defaults if d is not None]:
                walk(default, local)
            inner_stores, inner_globals = _local_stores(n.body)
            inner = (local | _arg_names(n.args) | inner_stores) - inner_globals
            for stmt in n.body:
                walk(stmt, inner)
            global_stores.update(inner_globals & _Scope.target_names(ast.Module(body=n.body, type_ignores=[])))
            return
        if isinstance(n, ast.Lambda):
            for default in n.args.defaults:
                walk(default, local)
            walk(n.body, local | _arg_names(n.args))
            return
        if isinstance(n, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            comp_local = set(local)
            for gen in n.generators:
                walk(gen.iter, comp_local)
                comp_local |= _Scope.target_names(gen.target)
                for cond in gen.ifs:
                    walk(cond, comp_local)
            if isinstance(n, ast.DictComp):
                walk(n.key, comp_local)
                walk(n.value, comp_local)
            else:
                walk(n.elt, comp_local)
            return
        if isinstance(n, ast.ClassDef):
            for d in n.decorator_list + n.bases + [k.value for k in n.keywords]:
                walk(d, local)
            class_stores, _ = _local_stores(n.body)
            for stmt in n.body:
                walk(stmt, local | class_stores)
            return
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in local:
            loads.add(n.id)
        for child in ast.iter_child_nodes(n):
            walk(child, local)

    walk(node, bound)
    return loads, global_stores


@dataclass
class CellInfo:
    index: int
    cell_type: str
    cell_id: str | None
    source: str
    defs: list[str] = field(default_factory=list)  # names (re)bound at top level
    uses: list[str] = field(default_factory=list)  # names read before this cell binds them
    mutates: list[str] = field(default_factory=list)  # x[...] = / x.attr = / x += on an outside name
    deletes: list[str] = field(default_factory=list)
    imports: dict[str, str] = field(default_factory=dict)  # bound name -> module path
    functions: list[str] = field(default_factory=list)
    classes: list[str] = field(default_factory=list)
    has_magic: bool = False
    syntax_error: str | None = None
    import_statements: int = 0
    statements: int = 0
    plot_calls: bool = False
    last_is_expression: bool = False

    @property
    def is_import_cell(self) -> bool:
        return self.statements > 0 and self.import_statements * 2 >= self.statements

    def binds(self) -> set[str]:
        return set(self.defs) | set(self.mutates)

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "cell_type": self.cell_type,
            "defines": self.defs,
            "uses": self.uses,
            "mutates": self.mutates,
            "deletes": self.deletes,
            "imports": sorted(self.imports),
            "functions": self.functions,
            "classes": self.classes,
            "has_magic": self.has_magic,
            "syntax_error": self.syntax_error,
        }


def _root_name(node: ast.AST) -> str | None:
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Starred)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def analyze_code(index: int, cell_id: str | None, source: str) -> CellInfo:
    info = CellInfo(index=index, cell_type="code", cell_id=cell_id, source=source)
    code, info.has_magic = transform(source)
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        info.syntax_error = f"{exc.msg} (line {exc.lineno})"
        return info

    defined: set[str] = set()
    defs: list[str] = []
    uses: list[str] = []
    mutates: list[str] = []
    deferred: list[ast.AST] = []

    def use(names: Iterable[str]) -> None:
        for name in names:
            if name not in defined and name not in uses:
                uses.append(name)

    def define(names: Iterable[str]) -> None:
        for name in names:
            defined.add(name)
            if name not in defs:
                defs.append(name)

    def mutate(name: str | None) -> None:
        if name and name not in defined:
            use([name])
            if name not in mutates:
                mutates.append(name)

    def walrus_targets(node: ast.AST) -> list[str]:
        out = []
        stack = [node]
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(n, ast.NamedExpr) and isinstance(n.target, ast.Name):
                out.append(n.target.id)
            stack.extend(ast.iter_child_nodes(n))
        return out

    def expr(node: ast.AST | None) -> None:
        if node is None:
            return
        loads, gstores = _free_loads(node, set())
        use(sorted(loads))
        define(walrus_targets(node) + sorted(gstores))

    def target(t: ast.AST) -> None:
        if isinstance(t, ast.Name):
            define([t.id])
        elif isinstance(t, (ast.Tuple, ast.List)):
            for elt in t.elts:
                target(elt)
        elif isinstance(t, ast.Starred):
            target(t.value)
        else:  # x[i] = ... / x.attr = ...: reads x and changes it
            root = _root_name(t)
            loads, _ = _free_loads(t, set())
            use(sorted(loads - ({root} if root else set())))
            mutate(root)

    def body(stmts: Iterable[ast.stmt]) -> None:
        for s in stmts:
            stmt(s)

    def stmt(s: ast.stmt) -> None:
        if isinstance(s, (ast.Import, ast.ImportFrom)):
            for alias in s.names:
                if alias.name == "*":
                    continue
                if isinstance(s, ast.Import):
                    bound = alias.asname or alias.name.split(".")[0]
                    module = alias.name if alias.asname else alias.name.split(".")[0]
                else:
                    bound = alias.asname or alias.name
                    module = f"{'.' * s.level}{s.module or ''}.{alias.name}"
                info.imports[bound] = module
                define([bound])
        elif isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in s.decorator_list + s.args.defaults + [d for d in s.args.kw_defaults if d is not None]:
                expr(node)
            define([s.name])
            info.functions.append(s.name)
            deferred.append(s)
        elif isinstance(s, ast.ClassDef):
            loads, gstores = _free_loads(s, set())
            use(sorted(loads - {s.name}))
            define([s.name] + sorted(gstores))
            info.classes.append(s.name)
        elif isinstance(s, ast.Delete):
            for t in s.targets:
                if isinstance(t, ast.Name):
                    use([t.id])
                    if t.id not in info.deletes:
                        info.deletes.append(t.id)
                    defined.discard(t.id)
                else:
                    loads, _ = _free_loads(t, set())
                    use(sorted(loads))
                    mutate(_root_name(t))
        elif isinstance(s, ast.Assign):
            expr(s.value)
            for t in s.targets:
                target(t)
        elif isinstance(s, ast.AnnAssign):
            expr(s.value)
            if s.value is not None or not isinstance(s.target, ast.Name):
                target(s.target)
        elif isinstance(s, ast.AugAssign):
            expr(s.value)
            if isinstance(s.target, ast.Name):
                if s.target.id in defined:
                    define([s.target.id])
                else:
                    mutate(s.target.id)
            else:
                target(s.target)
        elif isinstance(s, (ast.For, ast.AsyncFor)):
            expr(s.iter)
            target(s.target)
            body(s.body)
            body(s.orelse)
        elif isinstance(s, ast.While):
            expr(s.test)
            body(s.body)
            body(s.orelse)
        elif isinstance(s, ast.If):
            expr(s.test)
            body(s.body)
            body(s.orelse)
        elif isinstance(s, (ast.With, ast.AsyncWith)):
            for item in s.items:
                expr(item.context_expr)
                if item.optional_vars is not None:
                    target(item.optional_vars)
            body(s.body)
        elif isinstance(s, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            body(s.body)
            for handler in s.handlers:
                expr(handler.type)
                if handler.name:
                    define([handler.name])
                body(handler.body)
            body(s.orelse)
            body(s.finalbody)
        elif isinstance(s, ast.Match):
            expr(s.subject)
            for case in s.cases:
                names = [
                    n.name
                    for n in ast.walk(case.pattern)
                    if isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name
                ] + [n.rest for n in ast.walk(case.pattern) if isinstance(n, ast.MatchMapping) and n.rest]
                loads, _ = _free_loads(case.pattern, set())
                use(sorted(loads))
                define(names)
                expr(case.guard)
                body(case.body)
        elif isinstance(s, (ast.Global, ast.Nonlocal, ast.Pass, ast.Break, ast.Continue)):
            pass
        else:  # Expr, Return, Raise, Assert, ...
            expr(s)

    info.statements = len(tree.body)
    info.import_statements = sum(isinstance(s, (ast.Import, ast.ImportFrom)) for s in tree.body)
    body(tree.body)

    # Function bodies run later: their free names may come from anywhere in the cell.
    for node in deferred:
        loads, gstores = _free_loads(node, set())
        define(sorted(gstores))
        use(n for n in sorted(loads) if n not in defined)

    info.defs = defs
    info.uses = [n for n in uses if n not in BUILTIN_NAMES]
    info.mutates = [m for m in mutates if m not in BUILTIN_NAMES]
    info.last_is_expression = bool(tree.body) and isinstance(tree.body[-1], ast.Expr)
    return info


def analyze_notebook(nb: Any) -> list[CellInfo]:
    infos: list[CellInfo] = []
    for i, cell in enumerate(nb.cells):
        src = source_of(cell)
        if cell.get("cell_type") == "code":
            info = analyze_code(i, cell.get("id"), src)
        else:
            info = CellInfo(index=i, cell_type=cell.get("cell_type", "markdown"), cell_id=cell.get("id"), source=src)
        infos.append(info)
    _mark_plot_cells(nb, infos)
    return infos


# --------------------------------------------------------------------------
# Dependency queries
# --------------------------------------------------------------------------


def dependencies(infos: list[CellInfo], index: int) -> dict[str, Any]:
    cell = infos[index]
    by_cell: dict[int, list[str]] = {}
    undefined: list[str] = []
    defined_later: list[dict[str, Any]] = []
    for name in cell.uses:
        source = next((j for j in range(index - 1, -1, -1) if name in infos[j].binds() and infos[j].cell_type == "code"), None)
        if source is None:
            later = next((j for j in range(index + 1, len(infos)) if name in infos[j].defs), None)
            if later is not None:
                defined_later.append({"variable": name, "cell_index": later})
            undefined.append(name)
            continue
        # Follow mutations back to the cell that created the object.
        chain = [source]
        while name in infos[chain[-1]].mutates and name not in infos[chain[-1]].defs:
            prev = next((j for j in range(chain[-1] - 1, -1, -1) if name in infos[j].binds()), None)
            if prev is None:
                break
            chain.append(prev)
        for j in chain:
            by_cell.setdefault(j, [])
            if name not in by_cell[j]:
                by_cell[j].append(name)
    return {
        "cell_index": index,
        "depends_on": [{"cell_index": j, "variables": v} for j, v in sorted(by_cell.items())],
        "undefined_variables": undefined,
        "defined_only_later": defined_later,
    }


def affected(infos: list[CellInfo], index: int, transitive: bool = True) -> dict[str, Any]:
    direct: dict[int, set[str]] = {}

    def direct_of(i: int) -> dict[int, set[str]]:
        out: dict[int, set[str]] = {}
        for name in infos[i].binds():
            for j in range(i + 1, len(infos)):
                cj = infos[j]
                if cj.cell_type != "code":
                    continue
                if name in cj.uses:
                    out.setdefault(j, set()).add(name)
                if name in cj.defs:  # rebound: later cells see the new value
                    break
        return out

    direct = direct_of(index)
    result = [{"cell_index": j, "variables_used": sorted(v)} for j, v in sorted(direct.items())]
    out: dict[str, Any] = {"cell_index": index, "affects": result, "total_affected": len(result)}
    if transitive:
        seen = set(direct)
        frontier = list(direct)
        while frontier:
            i = frontier.pop()
            for j in direct_of(i):
                if j not in seen:
                    seen.add(j)
                    frontier.append(j)
        out["transitively_affected"] = sorted(seen)
    return out


def import_aliases(infos: list[CellInfo]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for info in infos:
        aliases.update(info.imports)
    return aliases


def _mark_plot_cells(nb: Any, infos: list[CellInfo]) -> None:
    aliases = import_aliases(infos)
    plot_names = {name for name, module in aliases.items() if module.split(".")[0] in PLOT_MODULES}
    for info, cell in zip(infos, nb.cells):
        if info.cell_type != "code":
            continue
        for output in cell.get("outputs", []) or []:
            if any(str(m).startswith(PLOT_MIME_PREFIXES) for m in (output.get("data") or {})):
                info.plot_calls = True
        if info.plot_calls or info.syntax_error:
            continue
        code, _ = transform(info.source)
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute):
                    if func.attr in PANDAS_PLOT_ATTRS:
                        info.plot_calls = True
                    elif isinstance(func.value, ast.Attribute) and func.value.attr == "plot":
                        info.plot_calls = True
                root = _root_name(func)
                if root in plot_names:
                    info.plot_calls = True
            if info.plot_calls:
                break


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------

_ATX = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_HTML_H = re.compile(r"<h([1-6])[^>]*>(.*?)</h\1>", re.I | re.S)


def _clean_title(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"(\*\*|__|\*|_|`)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return text.strip()


def headings_in(markdown: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    lines = markdown.splitlines()
    in_fence = False
    for i, line in enumerate(lines):
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _ATX.match(line.lstrip()) if len(line) - len(line.lstrip()) < 4 else None
        if m:
            out.append((len(m.group(1)), _clean_title(m.group(2))))
            continue
        if i + 1 < len(lines) and line.strip() and re.match(r"^\s{0,3}(=+|-+)\s*$", lines[i + 1]):
            prev_blank = i == 0 or not lines[i - 1].strip()
            if prev_blank and not line.lstrip().startswith(("-", "*", "+", ">")):
                out.append((1 if "=" in lines[i + 1] else 2, _clean_title(line)))
                continue
        for hm in _HTML_H.finditer(line):
            out.append((int(hm.group(1)), _clean_title(hm.group(2))))
    return out


def list_sections(nb: Any) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    counters = [0] * 7
    for i, cell in enumerate(nb.cells):
        if cell.get("cell_type") != "markdown":
            continue
        for level, title in headings_in(source_of(cell)):
            counters[level] += 1
            for deeper in range(level + 1, 7):
                counters[deeper] = 0
            top = next((lv for lv in range(1, 7) if counters[lv]), level)
            number = ".".join(str(counters[lv]) for lv in range(top, level + 1))
            sections.append({"title": title, "level": level, "cell_index": i, "number": number})
    return sections


def section_cells(nb: Any, section: str | int, include_subsections: bool = True) -> dict[str, Any]:
    sections = list_sections(nb)
    if not sections:
        raise ValueError("The notebook has no markdown headings.")
    chosen = None
    if isinstance(section, int) or (isinstance(section, str) and section.strip().isdigit() and not any(s["title"] == section for s in sections)):
        idx = int(section)
        chosen = next((s for s in sections if s["cell_index"] == idx), None)
    if chosen is None and isinstance(section, str):
        key = section.strip().lstrip("#").strip()
        exact = [s for s in sections if s["title"] == key]
        folded = [s for s in sections if s["title"].casefold() == key.casefold()]
        numbered = [s for s in sections if s["number"] == key]
        partial = [s for s in sections if key.casefold() in s["title"].casefold()]
        for group in (exact, folded, numbered, partial):
            if len(group) == 1:
                chosen = group[0]
                break
            if len(group) > 1:
                raise ValueError(
                    f"Section {section!r} is ambiguous: "
                    + ", ".join(f"{s['number']} {s['title']} (cell {s['cell_index']})" for s in group)
                )
    if chosen is None:
        raise ValueError(
            f"No section matches {section!r}. Sections: " + ", ".join(s["title"] for s in sections)
        )
    pos = sections.index(chosen)
    end = len(nb.cells)
    for s in sections[pos + 1 :]:
        if s["cell_index"] == chosen["cell_index"]:
            continue
        if s["level"] <= chosen["level"] or not include_subsections:
            end = s["cell_index"]
            break
    cells = list(range(chosen["cell_index"] + 1, end))
    return {
        "section": chosen["title"],
        "level": chosen["level"],
        "number": chosen["number"],
        "header_cell_index": chosen["cell_index"],
        "cell_indices": cells,
        "code_cell_indices": [i for i in cells if nb.cells[i].get("cell_type") == "code"],
        "total_cells": len(cells),
    }


# --------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_ADDR = re.compile(r"0x[0-9a-fA-F]{6,}")


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text)


def output_text(output: dict) -> str:
    kind = output.get("output_type")
    if kind == "stream":
        text = output.get("text", "")
        return "".join(text) if isinstance(text, list) else text
    if kind == "error":
        return strip_ansi("\n".join(output.get("traceback") or [f"{output.get('ename')}: {output.get('evalue')}"]))
    data = output.get("data") or {}
    for mime in ("text/plain", "text/markdown", "text/latex", "text/html"):
        if mime in data:
            value = data[mime]
            return "".join(value) if isinstance(value, list) else str(value)
    return ""


def normalize_outputs(outputs: list[dict]) -> list[dict]:
    """Comparable form of outputs: text with addresses masked, binaries hashed."""
    import hashlib

    norm: list[dict] = []
    for o in outputs or []:
        kind = o.get("output_type")
        item: dict[str, Any] = {"output_type": kind}
        if kind == "stream":
            item["name"] = o.get("name")
            item["text"] = _ADDR.sub("0x…", output_text(o))
        elif kind == "error":
            item["ename"] = o.get("ename")
            item["evalue"] = _ADDR.sub("0x…", str(o.get("evalue")))
        else:
            data = o.get("data") or {}
            for mime, value in sorted(data.items()):
                value = "".join(value) if isinstance(value, list) else value
                if mime.startswith("image/") and mime != "image/svg+xml":
                    item[mime] = "sha256:" + hashlib.sha256(str(value).encode()).hexdigest()[:16]
                elif isinstance(value, (dict, list)):
                    item[mime] = value
                else:
                    item[mime] = _ADDR.sub("0x…", str(value))
        norm.append(item)
    # Consecutive stream chunks of the same stream are one logical output.
    merged: list[dict] = []
    for item in norm:
        if merged and item["output_type"] == "stream" and merged[-1].get("output_type") == "stream" and merged[-1].get("name") == item.get("name"):
            merged[-1]["text"] += item["text"]
        else:
            merged.append(item)
    return merged


def diff_text(a: str, b: str, a_name: str = "a", b_name: str = "b", context: int = 2) -> str:
    import difflib

    return "".join(
        difflib.unified_diff(
            a.splitlines(keepends=True), b.splitlines(keepends=True), a_name, b_name, n=context
        )
    )


def outputs_as_text(norm: list[dict]) -> str:
    parts = []
    for item in norm:
        if item["output_type"] == "stream":
            parts.append(f"[{item.get('name')}]\n{item['text']}")
        elif item["output_type"] == "error":
            parts.append(f"[error] {item.get('ename')}: {item.get('evalue')}")
        else:
            for mime, value in item.items():
                if mime == "output_type":
                    continue
                parts.append(f"[{mime}]\n{value if isinstance(value, str) else value!r}")
    return "\n".join(p.rstrip("\n") for p in parts) + ("\n" if parts else "")


def human_ms(ms: float | None) -> str | None:
    if ms is None:
        return None
    if ms < 1000:
        return f"{ms:.0f}ms"
    if ms < 60000:
        return f"{ms / 1000:.1f}s"
    minutes, seconds = divmod(ms / 1000, 60)
    return f"{int(minutes)}m{seconds:04.1f}s"


def human_bytes(n: float | None) -> str | None:
    if n is None:
        return None
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"
