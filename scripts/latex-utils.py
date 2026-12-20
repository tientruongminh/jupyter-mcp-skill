#!/usr/bin/env python3
"""LaTeX/PDF command-line utilities for local files.

A thin CLI over ``jupyter_mcp_extras.latex`` (the same code the MCP tools use).
No pandoc needed. Engines: tectonic, xelatex, lualatex, pdflatex (auto = first found).

Examples:
  scripts/latex-utils.py to-latex analysis.ipynb --template report
  scripts/latex-utils.py to-pdf analysis.ipynb -o out/analysis.pdf --engine tectonic
  scripts/latex-utils.py compile paper.tex --runs 2
  scripts/latex-utils.py validate paper.tex
  scripts/latex-utils.py merge a.pdf b.pdf -o all.pdf --bookmarks "Part A" "Part B"
  scripts/latex-utils.py extract all.pdf --pages 1-3,7 -o part.pdf
  scripts/latex-utils.py metadata all.pdf --title "Report" --keywords a b
  scripts/latex-utils.py templates
  scripts/latex-utils.py create slides.tex --template beamer --title "Talk"
  scripts/latex-utils.py design slides.tex beamer-semantic
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    import nbformat

    from jupyter_mcp_extras import latex as L
    from jupyter_mcp_extras.backend import ExtrasError
except ImportError as exc:  # pragma: no cover
    sys.exit(f"Missing dependency ({exc}). Install: pip install nbformat mistune pypdf")

TEMPLATES = L.template_names()
ENGINES = ["auto", *L.ENGINES]


def emit(obj: dict) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _convert(args: argparse.Namespace, tex_path: Path, engine: str) -> dict:
    nb_path = Path(args.notebook)
    nb = nbformat.read(nb_path, as_version=4)

    def loader(url: str) -> bytes | None:
        p = (nb_path.parent / url).resolve()
        return p.read_bytes() if p.is_file() else None

    return L.notebook_to_latex(
        nb,
        template=args.template,
        include_code=not args.no_code,
        include_output=not args.no_output,
        syntax_highlighting=not args.no_highlight,
        engine=engine,
        title=args.title,
        author=args.author,
        paper_size=args.paper_size,
        assets_dir=f"{tex_path.stem}_files",
        image_loader=loader,
    )


def _write(tex_path: Path, result: dict) -> None:
    tex_path.parent.mkdir(parents=True, exist_ok=True)
    tex_path.write_text(result["tex"], encoding="utf-8")
    for rel, data in result["assets"].items():
        target = tex_path.parent / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def cmd_to_latex(args: argparse.Namespace) -> int:
    tex_path = Path(args.output or Path(args.notebook).with_suffix(".tex"))
    result = _convert(args, tex_path, L.preamble_engine(args.engine))
    _write(tex_path, result)
    emit({
        "success": True,
        "latex_path": str(tex_path),
        "lines": result["tex"].count("\n") + 1,
        "sections": [s["title"] for s in result["sections"]],
        "assets": sorted(result["assets"]),
        "warnings": result["warnings"],
    })
    return 0


def cmd_to_pdf(args: argparse.Namespace) -> int:
    engine = L.find_engine(args.engine)
    pdf_path = Path(args.output or Path(args.notebook).with_suffix(".pdf"))
    tex_path = pdf_path.with_suffix(".tex")
    result = _convert(args, tex_path, engine)
    with tempfile.TemporaryDirectory(prefix="latex-utils-") as tmp:
        work = Path(tmp)
        _write(work / tex_path.name, result)
        compiled = L.compile_tex(work, tex_path.name, engine=engine, runs=2, timeout=args.timeout)
    if args.keep_tex or not compiled["success"]:
        _write(tex_path, result)
    if not compiled["success"]:
        emit({"success": False, "tex_path": str(tex_path), "errors": compiled["errors"],
              "missing_packages": compiled["missing_packages"], "log_tail": compiled["log_tail"]})
        return 1
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.write_bytes(compiled["pdf"])
    emit({
        "success": True,
        "pdf_path": str(pdf_path),
        "size_kb": round(len(compiled["pdf"]) / 1024, 1),
        "pages": compiled["pages"],
        "engine": compiled["engine"],
        "compile_time_ms": compiled["compile_time_ms"],
        "warnings": compiled["warnings"][:20] + result["warnings"],
    })
    return 0


def cmd_compile(args: argparse.Namespace) -> int:
    tex = Path(args.tex).resolve()
    if not tex.is_file():
        raise ExtrasError(f"File not found: {args.tex}")
    out_dir = Path(args.output_dir).resolve() if args.output_dir else tex.parent
    with tempfile.TemporaryDirectory(prefix="latex-utils-") as tmp:
        work = Path(tmp) / "src"
        shutil.copytree(tex.parent, work, ignore=shutil.ignore_patterns(".*", "__pycache__", "node_modules"))
        compiled = L.compile_tex(work, tex.name, engine=args.engine, runs=args.runs, timeout=args.timeout)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.keep_aux:
        for name, data in compiled.get("aux_files", {}).items():
            (out_dir / name).write_bytes(data)
    if not compiled["success"]:
        emit({"success": False, "errors": compiled["errors"], "warnings": compiled["warnings"],
              "missing_packages": compiled["missing_packages"], "log_tail": compiled["log_tail"]})
        return 1
    pdf = out_dir / f"{tex.stem}.pdf"
    pdf.write_bytes(compiled["pdf"])
    emit({"success": True, "pdf_path": str(pdf), "size_kb": round(len(compiled["pdf"]) / 1024, 1),
          "pages": compiled["pages"], "engine": compiled["engine"], "warnings": compiled["warnings"],
          "compile_time_ms": compiled["compile_time_ms"]})
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    result = L.validate_latex(Path(args.tex).read_text(encoding="utf-8"))
    emit(result)
    return 0 if result["valid"] else 1


def cmd_merge(args: argparse.Namespace) -> int:
    data, pages = L.pdf_merge([Path(p).read_bytes() for p in args.pdfs], args.bookmarks)
    Path(args.output).write_bytes(data)
    emit({"success": True, "output_path": args.output, "total_pages": pages, "size_kb": round(len(data) / 1024, 1)})
    return 0


def cmd_extract(args: argparse.Namespace) -> int:
    data, selected = L.pdf_extract(Path(args.pdf).read_bytes(), args.pages)
    Path(args.output).write_bytes(data)
    emit({"success": True, "output_path": args.output, "pages_extracted": len(selected), "pages": selected})
    return 0


def cmd_metadata(args: argparse.Namespace) -> int:
    path = Path(args.pdf)
    data = path.read_bytes()
    if any(v is not None for v in (args.title, args.author, args.subject, args.keywords)):
        data = L.pdf_set_metadata(data, args.title, args.author, args.subject, args.keywords)
        path.write_bytes(data)
    emit(L.pdf_info(data))
    return 0


def cmd_templates(args: argparse.Namespace) -> int:
    emit(L.list_design_templates())
    return 0


def cmd_create(args: argparse.Namespace) -> int:
    out = Path(args.output)
    if out.exists() and not args.overwrite:
        raise ExtrasError(f"{out} already exists (use --overwrite)")
    src = L.create(args.template, args.title, args.author, args.packages, L.preamble_engine(args.engine))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(src, encoding="utf-8")
    emit({"success": True, "tex_path": str(out), "template_used": args.template, "lines": src.count("\n") + 1})
    return 0


def cmd_design(args: argparse.Namespace) -> int:
    path = Path(args.tex)
    options = json.loads(args.options) if args.options else {}
    source = path.read_text(encoding="utf-8")
    new, info = L.apply_design_template(source, args.template, options)
    if new != source:
        path.write_text(new, encoding="utf-8")
    emit({"success": True, "tex_path": str(path), "changed": new != source, **info})
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def notebook_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("notebook")
        sp.add_argument("-o", "--output")
        sp.add_argument("--template", default="article", choices=[t for t in TEMPLATES if t != "moderncv"])
        sp.add_argument("--engine", default="auto", choices=ENGINES)
        sp.add_argument("--title")
        sp.add_argument("--author")
        sp.add_argument("--paper-size", default="a4", choices=["a4", "letter", "a5", "legal"])
        sp.add_argument("--no-code", action="store_true", help="omit code cells")
        sp.add_argument("--no-output", action="store_true", help="omit cell outputs")
        sp.add_argument("--no-highlight", action="store_true", help="no syntax colouring")

    sp = sub.add_parser("to-latex", help="notebook -> .tex")
    notebook_args(sp)
    sp.set_defaults(func=cmd_to_latex)

    sp = sub.add_parser("to-pdf", help="notebook -> PDF")
    notebook_args(sp)
    sp.add_argument("--keep-tex", action="store_true")
    sp.add_argument("--timeout", type=int, default=180)
    sp.set_defaults(func=cmd_to_pdf)

    sp = sub.add_parser("compile", help=".tex -> PDF")
    sp.add_argument("tex")
    sp.add_argument("--output-dir")
    sp.add_argument("--engine", default="auto", choices=ENGINES)
    sp.add_argument("--runs", type=int, default=2)
    sp.add_argument("--timeout", type=int, default=180)
    sp.add_argument("--keep-aux", action="store_true", help="copy .log/.aux next to the PDF")
    sp.set_defaults(func=cmd_compile)

    sp = sub.add_parser("validate", help="static checks of a .tex file")
    sp.add_argument("tex")
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("merge", help="merge PDFs")
    sp.add_argument("pdfs", nargs="+")
    sp.add_argument("-o", "--output", required=True)
    sp.add_argument("--bookmarks", nargs="*")
    sp.set_defaults(func=cmd_merge)

    sp = sub.add_parser("extract", help="extract pages into a new PDF")
    sp.add_argument("pdf")
    sp.add_argument("--pages", required=True, help='e.g. "1-3,7,-1"')
    sp.add_argument("-o", "--output", required=True)
    sp.set_defaults(func=cmd_extract)

    sp = sub.add_parser("metadata", help="read (or set) PDF metadata")
    sp.add_argument("pdf")
    sp.add_argument("--title")
    sp.add_argument("--author")
    sp.add_argument("--subject")
    sp.add_argument("--keywords", nargs="*")
    sp.set_defaults(func=cmd_metadata)

    sp = sub.add_parser("templates", help="list design templates")
    sp.set_defaults(func=cmd_templates)

    sp = sub.add_parser("create", help="new .tex from a template")
    sp.add_argument("output")
    sp.add_argument("--template", default="article", choices=TEMPLATES)
    sp.add_argument("--title")
    sp.add_argument("--author")
    sp.add_argument("--packages", nargs="*")
    sp.add_argument("--engine", default="auto", choices=ENGINES)
    sp.add_argument("--overwrite", action="store_true")
    sp.set_defaults(func=cmd_create)

    sp = sub.add_parser("design", help="apply a design template to a .tex file")
    sp.add_argument("tex")
    sp.add_argument("template", choices=sorted(L.DESIGN_TEMPLATES))
    sp.add_argument("--options", help='JSON, e.g. \'{"colors": {"primary": "112233"}}\'')
    sp.set_defaults(func=cmd_design)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ExtrasError, OSError, ValueError) as exc:
        emit({"success": False, "error": str(exc)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
