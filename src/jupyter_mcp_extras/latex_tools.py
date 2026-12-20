"""MCP tools for LaTeX and PDF work (notebook export, compile, edit, PDF utilities).

All paths are FileStore paths: relative to the Jupyter root (local mode) or the
Jupyter server's contents root (remote mode). Compilation happens in a local
temporary directory; inputs are copied there and the PDF is written back.
"""

from __future__ import annotations

import asyncio
import posixpath
import tempfile
from pathlib import Path
from typing import Any, Callable, Literal

from . import latex as L
from .backend import ExtrasError, norm_path

Engine = Literal["auto", "pdflatex", "xelatex", "lualatex", "tectonic"]
NotebookTemplate = Literal[
    "article", "report", "book", "beamer", "minimal",
    "ieee-paper", "acm-paper", "technical-report", "beamer-semantic",
]
CreateTemplate = Literal[
    "article", "report", "book", "beamer", "minimal",
    "ieee-paper", "acm-paper", "technical-report", "beamer-semantic", "moderncv",
]
Position = Literal["here", "top", "bottom", "page", "force", "auto"]


def _kb(n: int) -> float:
    return round(n / 1024, 1)


def _stem(path: str) -> str:
    return posixpath.splitext(posixpath.basename(path))[0]


def _dir(path: str) -> str:
    return posixpath.dirname(norm_path(path))


def _with_ext(path: str, ext: str) -> str:
    return posixpath.splitext(norm_path(path))[0] + ext


def _require_ext(path: str, exts: tuple[str, ...], what: str) -> str:
    path = norm_path(path)
    if not path:
        raise ExtrasError(f"{what} is required")
    if not path.lower().endswith(exts):
        raise ExtrasError(f"{what} must end with {' or '.join(exts)}: {path}")
    return path


def register_latex_tools(mcp: Any, get_backend: Callable[[], Any]) -> None:
    """Register the 13 LaTeX/PDF tools on a FastMCP server."""

    def files():
        return get_backend().files

    # -- helpers shared by notebook_to_latex / notebook_to_pdf ---------------
    async def _convert(
        notebook_path: str | None,
        template: str,
        include_code: bool,
        include_output: bool,
        syntax_highlighting: bool,
        engine: str,
        title: str | None,
        author: str | None,
        paper_size: str,
        tex_path: str,
    ) -> dict[str, Any]:
        backend = get_backend()
        nb_path, nb = await backend.read_notebook(notebook_path)
        nb_dir = _dir(nb_path)
        assets_dir = f"{_stem(tex_path)}_files"

        def loader(url: str) -> bytes | None:
            p = norm_path(posixpath.normpath(posixpath.join(nb_dir, url)))
            try:
                return backend.files.read_bytes(p)
            except Exception:
                return None

        def run() -> dict[str, Any]:
            return L.notebook_to_latex(
                nb, template=template, include_code=include_code, include_output=include_output,
                syntax_highlighting=syntax_highlighting, engine=L.preamble_engine(engine),
                title=title, author=author, paper_size=paper_size, assets_dir=assets_dir,
                image_loader=loader,
            )

        result = await asyncio.to_thread(run)
        result["notebook_path"] = nb_path
        return result

    def _write_outputs(tex_path: str, result: dict[str, Any]) -> None:
        fs = files()
        base = _dir(tex_path)
        fs.write_text(tex_path, result["tex"])
        for rel, data in result["assets"].items():
            fs.write_bytes(posixpath.join(base, rel) if base else rel, data)

    def _compile_dir(
        workdir: Path, tex_name: str, engine: str, runs: int, timeout: int
    ) -> dict[str, Any]:
        return L.compile_tex(workdir, tex_name, engine=engine, runs=runs, timeout=timeout)

    # -----------------------------------------------------------------------
    @mcp.tool()
    async def notebook_to_latex(
        notebook_path: str | None = None,
        output_path: str | None = None,
        template: NotebookTemplate = "article",
        include_code: bool = True,
        include_output: bool = True,
        syntax_highlighting: bool = True,
        engine: Engine = "auto",
        title: str | None = None,
        author: str | None = None,
        paper_size: Literal["a4", "letter", "a5", "legal"] = "a4",
    ) -> dict[str, Any]:
        """Convert a notebook to a LaTeX (.tex) source file. No pandoc needed.

        Markdown becomes LaTeX (headings, lists, tables, links, math kept as-is), code cells
        become listings, outputs become text blocks, images (PNG/JPEG) are written to
        ``<stem>_files/`` next to the .tex, pandas DataFrames become booktabs tables.
        ``engine`` only picks the preamble style (fontspec for xelatex/lualatex/tectonic,
        inputenc for pdflatex). A leading ``# Title`` cell becomes the document title.
        Cell tags remove-cell / remove-input / remove-output are honoured.
        """
        nb_path = get_backend().resolve_notebook(notebook_path)
        tex_path = _require_ext(output_path or _with_ext(nb_path, ".tex"), (".tex",), "output_path")
        result = await _convert(nb_path, template, include_code, include_output, syntax_highlighting,
                                engine, title, author, paper_size, tex_path)
        await asyncio.to_thread(_write_outputs, tex_path, result)
        return {
            "success": True,
            "latex_path": tex_path,
            "lines": result["tex"].count("\n") + 1,
            "sections": [s["title"] for s in result["sections"]],
            "assets": sorted(posixpath.join(_dir(tex_path), a) if _dir(tex_path) else a for a in result["assets"]),
            "template": template,
            "warnings": result["warnings"],
        }

    @mcp.tool()
    async def notebook_to_pdf(
        notebook_path: str | None = None,
        output_path: str | None = None,
        template: NotebookTemplate = "article",
        engine: Engine = "auto",
        include_code: bool = True,
        include_output: bool = True,
        syntax_highlighting: bool = True,
        paper_size: Literal["a4", "letter", "a5", "legal"] = "a4",
        title: str | None = None,
        author: str | None = None,
        keep_tex: bool = False,
        timeout: int = 180,
    ) -> dict[str, Any]:
        """Convert a notebook straight to PDF through LaTeX.

        Engine "auto" picks the first installed of tectonic, xelatex, lualatex, pdflatex.
        Unicode text (e.g. Vietnamese) works with tectonic/xelatex/lualatex. With
        ``keep_tex`` the .tex and its ``<stem>_files/`` assets are saved next to the PDF.
        On failure, ``errors`` lists LaTeX errors with line numbers and ``log_tail`` the end of the log.
        """
        eng = await asyncio.to_thread(L.find_engine, engine)
        nb_path = get_backend().resolve_notebook(notebook_path)
        pdf_path = _require_ext(output_path or _with_ext(nb_path, ".pdf"), (".pdf",), "output_path")
        tex_path = _with_ext(pdf_path, ".tex")
        result = await _convert(nb_path, template, include_code, include_output, syntax_highlighting,
                                eng, title, author, paper_size, tex_path)
        tex_name = posixpath.basename(tex_path)

        def build() -> dict[str, Any]:
            with tempfile.TemporaryDirectory(prefix="jmx-latex-") as tmp:
                work = Path(tmp)
                (work / tex_name).write_text(result["tex"], encoding="utf-8")
                for rel, data in result["assets"].items():
                    target = work / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                return _compile_dir(work, tex_name, eng, 2, timeout)

        compiled = await asyncio.to_thread(build)
        if keep_tex or not compiled["success"]:
            await asyncio.to_thread(_write_outputs, tex_path, result)
        if not compiled["success"]:
            return {
                "success": False,
                "engine": compiled["engine"],
                "tex_path": tex_path,
                "errors": compiled["errors"],
                "missing_packages": compiled["missing_packages"],
                "warnings": compiled["warnings"][:20],
                "log_tail": compiled["log_tail"],
                "compile_time_ms": compiled["compile_time_ms"],
                "hint": "The .tex was saved; fix it with latex_edit and run compile_latex.",
            }
        await asyncio.to_thread(files().write_bytes, pdf_path, compiled["pdf"])
        out = {
            "success": True,
            "pdf_path": pdf_path,
            "size_kb": _kb(len(compiled["pdf"])),
            "pages": compiled["pages"],
            "compile_time_ms": compiled["compile_time_ms"],
            "engine": compiled["engine"],
            "warnings": compiled["warnings"][:20] + result["warnings"],
        }
        if keep_tex:
            out["tex_path"] = tex_path
        return out

    @mcp.tool()
    async def compile_latex(
        tex_path: str,
        output_dir: str | None = None,
        engine: Engine = "auto",
        clean_aux: bool = True,
        runs: int = 2,
        timeout: int = 180,
    ) -> dict[str, Any]:
        """Compile a .tex file to PDF.

        The .tex directory (images, .bib, included files) is copied to a temporary build
        directory; the PDF is written next to the .tex, or into ``output_dir``. ``runs`` is
        the number of passes for pdflatex/xelatex/lualatex (tectonic reruns by itself).
        With ``clean_aux=False`` the .log/.aux files are copied back as well.
        Returns parsed errors (message + line), warnings (overfull boxes, undefined
        references) and missing packages.
        """
        tex_path = _require_ext(tex_path, (".tex",), "tex_path")
        eng = await asyncio.to_thread(L.find_engine, engine)
        fs = files()
        if not await asyncio.to_thread(fs.exists, tex_path):
            raise ExtrasError(f"File not found: {tex_path}")
        src_dir = _dir(tex_path)
        out_dir = norm_path(output_dir) if output_dir else src_dir
        tex_name = posixpath.basename(tex_path)

        def build() -> dict[str, Any]:
            with tempfile.TemporaryDirectory(prefix="jmx-latex-") as tmp:
                work = Path(tmp) / "src"
                fs.download_tree(src_dir, work)
                if not (work / tex_name).exists():
                    (work / tex_name).write_bytes(fs.read_bytes(tex_path))
                return _compile_dir(work, tex_name, eng, runs, timeout)

        compiled = await asyncio.to_thread(build)
        stem = _stem(tex_path)

        def join(name: str) -> str:
            return posixpath.join(out_dir, name) if out_dir else name

        if not clean_aux:
            for name, data in compiled.get("aux_files", {}).items():
                await asyncio.to_thread(fs.write_bytes, join(name), data)
        if not compiled["success"]:
            return {
                "success": False,
                "pdf_path": None,
                "engine": compiled["engine"],
                "errors": compiled["errors"],
                "warnings": compiled["warnings"],
                "missing_packages": compiled["missing_packages"],
                "log_tail": compiled["log_tail"],
                "compile_time_ms": compiled["compile_time_ms"],
            }
        pdf_path = join(f"{stem}.pdf")
        await asyncio.to_thread(fs.write_bytes, pdf_path, compiled["pdf"])
        return {
            "success": True,
            "pdf_path": pdf_path,
            "size_kb": _kb(len(compiled["pdf"])),
            "pages": compiled["pages"],
            "engine": compiled["engine"],
            "warnings": compiled["warnings"],
            "errors": [],
            "compile_time_ms": compiled["compile_time_ms"],
        }

    @mcp.tool()
    async def latex_validate(
        tex_path: str,
        compile_check: bool = False,
        engine: Engine = "auto",
    ) -> dict[str, Any]:
        """Check a .tex file without compiling: brace balance, \\begin/\\end pairs (with line
        numbers), document structure, packages used but not loaded, duplicate labels and
        references to unknown labels. With ``compile_check`` it also compiles in a temporary
        directory (nothing is written back) and adds the compiler's errors.
        """
        tex_path = _require_ext(tex_path, (".tex",), "tex_path")
        fs = files()
        source = await asyncio.to_thread(fs.read_text, tex_path)
        result = await asyncio.to_thread(L.validate_latex, source)
        if compile_check:
            eng = await asyncio.to_thread(L.find_engine, engine)
            src_dir = _dir(tex_path)
            tex_name = posixpath.basename(tex_path)

            def build() -> dict[str, Any]:
                with tempfile.TemporaryDirectory(prefix="jmx-latex-") as tmp:
                    work = Path(tmp) / "src"
                    fs.download_tree(src_dir, work)
                    (work / tex_name).write_text(source, encoding="utf-8")
                    return _compile_dir(work, tex_name, eng, 1, 180)

            compiled = await asyncio.to_thread(build)
            result["compile"] = {
                "success": compiled["success"],
                "engine": compiled["engine"],
                "pages": compiled["pages"],
                "errors": compiled["errors"],
                "warnings": compiled["warnings"][:30],
                "compile_time_ms": compiled["compile_time_ms"],
            }
            for e in compiled["errors"]:
                result["errors"].append(dict(e, source="compiler"))
            for pkg in compiled["missing_packages"]:
                name = pkg.rsplit(".", 1)[0]
                if name not in result["missing_packages"]:
                    result["missing_packages"].append(name)
            result["valid"] = not result["errors"]
        return result

    @mcp.tool()
    async def latex_edit(
        tex_path: str,
        find: str | None = None,
        replace: str | None = None,
        regex: bool = False,
        count: int = 0,
        insert_at_line: int | None = None,
        insert_text: str | None = None,
        delete_lines: str | None = None,
    ) -> dict[str, Any]:
        """Edit a .tex file: find/replace (plain text or ``regex``; ``count`` 0 = all),
        insert ``insert_text`` before line ``insert_at_line`` (1-based; default: end), and/or
        delete lines ("12" or "12-15"). Order: replace, delete, insert. Fails if ``find`` is
        not found. Returns the number of changed lines and a numbered preview.
        """
        tex_path = _require_ext(tex_path, (".tex", ".sty", ".cls", ".bib"), "tex_path")
        fs = files()
        source = await asyncio.to_thread(fs.read_text, tex_path)
        new, info = await asyncio.to_thread(
            L.edit, source, find, replace, regex, count, insert_at_line, insert_text, delete_lines
        )
        if new != source:
            await asyncio.to_thread(fs.write_text, tex_path, new)
        return {"success": True, "tex_path": tex_path, **info}

    @mcp.tool()
    async def latex_create(
        output_path: str,
        template: CreateTemplate = "article",
        title: str | None = None,
        author: str | None = None,
        packages: list[str] | None = None,
        engine: Engine = "auto",
        paper_size: Literal["a4", "letter", "a5", "legal"] = "a4",
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Create a new .tex document from a template.

        Templates: article, report, book, beamer (16:9), minimal, ieee-paper (IEEEtran),
        acm-paper (acmart), technical-report, beamer-semantic, moderncv. ``packages`` are
        package names (or full ``\\usepackage[...]{...}`` lines). ``engine`` picks the font
        setup (fontspec unless pdflatex).
        """
        output_path = _require_ext(output_path, (".tex",), "output_path")
        fs = files()
        if not overwrite and await asyncio.to_thread(fs.exists, output_path):
            raise ExtrasError(f"{output_path} already exists (pass overwrite=true to replace it)")
        source = L.create(template, title, author, packages, L.preamble_engine(engine), paper_size)
        await asyncio.to_thread(fs.write_text, output_path, source)
        return {
            "success": True,
            "tex_path": output_path,
            "template_used": template,
            "lines": source.count("\n") + 1,
        }

    @mcp.tool()
    async def latex_insert_figure(
        tex_path: str,
        image_path: str,
        caption: str | None = None,
        label: str | None = None,
        width: str = "0.8\\textwidth",
        position: Position = "here",
        insert_at_line: int | None = None,
        after_marker: str | None = None,
    ) -> dict[str, Any]:
        """Insert a figure into a .tex file (default: just before \\end{document}; in a beamer
        document it is wrapped in its own frame). ``image_path`` is relative to the .tex
        directory (a path relative to the Jupyter root is converted when the file exists there).
        Use ``after_marker`` to insert after the first line containing that text.
        """
        tex_path = _require_ext(tex_path, (".tex",), "tex_path")
        fs = files()
        tex_dir = _dir(tex_path)
        img = norm_path(image_path)
        warnings: list[str] = []
        if not posixpath.isabs(img):
            rel_to_tex = posixpath.normpath(posixpath.join(tex_dir, img)) if tex_dir else img
            if not await asyncio.to_thread(fs.exists, rel_to_tex):
                if tex_dir and await asyncio.to_thread(fs.exists, img):
                    img = posixpath.relpath(img, tex_dir)
                else:
                    warnings.append(f"Image {image_path} not found relative to {tex_dir or 'the root'}")
        source = await asyncio.to_thread(fs.read_text, tex_path)
        block = L.figure_block(img, caption, label, width, position)
        new, line = L.insert_block(source, block, insert_at_line, after_marker, frame_title=caption)
        if "graphicx" in L.validate_latex(new)["missing_packages"]:
            warnings.append("graphicx is not loaded; add \\usepackage{graphicx} (latex_edit)")
        await asyncio.to_thread(fs.write_text, tex_path, new)
        return {"success": True, "inserted_at_line": line, "latex_code": block, "warnings": warnings}

    @mcp.tool()
    async def latex_insert_table(
        tex_path: str,
        data: list[list[Any]],
        caption: str | None = None,
        label: str | None = None,
        header_row: bool = True,
        align: str | None = None,
        position: Position = "here",
        insert_at_line: int | None = None,
        after_marker: str | None = None,
    ) -> dict[str, Any]:
        """Insert a booktabs table built from a 2D array (first row = header when
        ``header_row``). Cell text is escaped. ``align`` like "lrr" (default: numbers right,
        text left). Default position: just before \\end{document} (own frame in beamer).
        """
        tex_path = _require_ext(tex_path, (".tex",), "tex_path")
        fs = files()
        source = await asyncio.to_thread(fs.read_text, tex_path)
        block = L.table_block(data, caption, label, header_row, align, position)
        new, line = L.insert_block(source, block, insert_at_line, after_marker, frame_title=caption)
        warnings = []
        if "booktabs" in L.validate_latex(new)["missing_packages"]:
            warnings.append("booktabs is not loaded; add \\usepackage{booktabs} (latex_edit)")
        await asyncio.to_thread(fs.write_text, tex_path, new)
        return {"success": True, "inserted_at_line": line, "latex_code": block, "warnings": warnings}

    @mcp.tool()
    async def pdf_merge(
        pdf_paths: list[str],
        output_path: str,
        bookmarks: list[str] | None = None,
    ) -> dict[str, Any]:
        """Merge PDFs in the given order. ``bookmarks`` (one title per input) become
        outline entries pointing at the first page of each part."""
        if not pdf_paths:
            raise ExtrasError("pdf_paths is empty")
        output_path = _require_ext(output_path, (".pdf",), "output_path")
        fs = files()
        paths = [_require_ext(p, (".pdf",), "pdf_paths entry") for p in pdf_paths]
        datas = [await asyncio.to_thread(fs.read_bytes, p) for p in paths]
        merged, pages = await asyncio.to_thread(L.pdf_merge, datas, bookmarks)
        await asyncio.to_thread(fs.write_bytes, output_path, merged)
        return {"success": True, "output_path": output_path, "total_pages": pages, "size_kb": _kb(len(merged))}

    @mcp.tool()
    async def pdf_extract_pages(
        pdf_path: str,
        pages: list[int] | str,
        output_path: str,
    ) -> dict[str, Any]:
        """Copy selected pages (1-based) into a new PDF. ``pages`` is a list like [1, 3]
        or a string like "1-3,7,-1" (-1 = last page). Order and repeats are kept."""
        pdf_path = _require_ext(pdf_path, (".pdf",), "pdf_path")
        output_path = _require_ext(output_path, (".pdf",), "output_path")
        fs = files()
        data = await asyncio.to_thread(fs.read_bytes, pdf_path)
        out, selected = await asyncio.to_thread(L.pdf_extract, data, pages)
        await asyncio.to_thread(fs.write_bytes, output_path, out)
        return {
            "success": True,
            "output_path": output_path,
            "pages_extracted": len(selected),
            "pages": selected,
            "size_kb": _kb(len(out)),
        }

    @mcp.tool()
    async def pdf_metadata(
        pdf_path: str,
        title: str | None = None,
        author: str | None = None,
        subject: str | None = None,
        keywords: list[str] | None = None,
    ) -> dict[str, Any]:
        """Read PDF metadata; when any of title/author/subject/keywords is given, set
        those fields (the file is rewritten in place) and return the updated metadata."""
        pdf_path = _require_ext(pdf_path, (".pdf",), "pdf_path")
        fs = files()
        data = await asyncio.to_thread(fs.read_bytes, pdf_path)
        updated = False
        if any(v is not None for v in (title, author, subject, keywords)):
            data = await asyncio.to_thread(L.pdf_set_metadata, data, title, author, subject, keywords)
            await asyncio.to_thread(fs.write_bytes, pdf_path, data)
            updated = True
        info = await asyncio.to_thread(L.pdf_info, data)
        info["updated"] = updated
        info["pdf_path"] = pdf_path
        return info

    @mcp.tool()
    async def list_design_templates() -> dict[str, Any]:
        """List the design templates (beamer-semantic, ieee-paper, acm-paper,
        technical-report, moderncv) with colours, packages and rules, plus the document
        templates accepted by latex_create / notebook_to_latex."""
        return L.list_design_templates()

    @mcp.tool()
    async def apply_design_template(
        tex_path: str,
        template: Literal["beamer-semantic", "ieee-paper", "acm-paper", "technical-report", "moderncv"],
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Apply a design template to an existing .tex file. Idempotent: the inserted preamble
        block is marked and replaced on re-apply. Options: ``colors`` {name: "RRGGBB"} to
        override template colours; ``header_text`` for technical-report; ``style`` / ``color``
        for moderncv. ieee-paper / acm-paper replace \\documentclass.
        """
        tex_path = _require_ext(tex_path, (".tex",), "tex_path")
        fs = files()
        source = await asyncio.to_thread(fs.read_text, tex_path)
        new, info = L.apply_design_template(source, template, options or {})
        if new != source:
            await asyncio.to_thread(fs.write_text, tex_path, new)
        return {"success": True, "tex_path": tex_path, "template": template, "changed": new != source, **info}
