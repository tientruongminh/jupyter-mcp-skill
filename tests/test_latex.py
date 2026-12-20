"""Tests for jupyter_mcp_extras.latex and the LaTeX/PDF MCP tools.

Run: .venv/bin/python -m pytest tests/test_latex.py -q
Compile tests are skipped when no LaTeX engine (tectonic/xelatex/lualatex/pdflatex) is installed.
"""

from __future__ import annotations

import asyncio
import base64
import io
import struct
import sys
import zlib
from pathlib import Path

import nbformat
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jupyter_mcp_extras import latex as L  # noqa: E402
from jupyter_mcp_extras.backend import Backend, Config, ExtrasError  # noqa: E402
from jupyter_mcp_extras.latex_tools import register_latex_tools  # noqa: E402

HAS_ENGINE = bool(L.available_engines())
needs_engine = pytest.mark.skipif(not HAS_ENGINE, reason="no LaTeX engine installed")
UNICODE_ENGINE = next((e for e in L.available_engines() if e != "pdflatex"), None)
needs_unicode_engine = pytest.mark.skipif(UNICODE_ENGINE is None, reason="no xelatex/lualatex/tectonic")


def tiny_png(w: int = 4, h: int = 4, rgb=(30, 60, 114)) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


PNG_B64 = base64.b64encode(tiny_png()).decode()

DATAFRAME_HTML = """<div><table border="1" class="dataframe">
<thead><tr style="text-align: right;"><th></th><th>name</th><th>score</th></tr></thead>
<tbody><tr><th>0</th><td>An_1</td><td>9.5</td></tr><tr><th>1</th><td>Bình &amp; Co</td><td>7</td></tr></tbody>
</table></div>"""


def make_notebook() -> nbformat.NotebookNode:
    nb = nbformat.v4.new_notebook()
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    code = nbformat.v4.new_code_cell("import pandas as pd\nprint('xin chào')\nx = {'a': 1}  # 100% _ok_", execution_count=1)
    code.outputs = [
        nbformat.v4.new_output("stream", name="stdout", text="Xin chào thế giới — 50% & $5\n" + "y" * 200 + "\n"),
        nbformat.v4.new_output("display_data", data={"image/png": PNG_B64, "text/plain": "<Figure>"}),
        nbformat.v4.new_output("execute_result", data={"text/html": DATAFRAME_HTML, "text/plain": "df"}, execution_count=1),
    ]
    err = nbformat.v4.new_code_cell("1/0", execution_count=2)
    err.outputs = [
        nbformat.v4.new_output(
            "error", ename="ZeroDivisionError", evalue="division by zero",
            traceback=["\x1b[0;31mZeroDivisionError\x1b[0m: division by zero"],
        )
    ]
    svg = nbformat.v4.new_code_cell("svg()", execution_count=3)
    svg.outputs = [nbformat.v4.new_output("display_data", data={"image/svg+xml": "<svg/>"})]
    hidden = nbformat.v4.new_code_cell("secret = 1", metadata={"tags": ["remove-cell"]})
    nb.cells = [
        nbformat.v4.new_markdown_cell("# Báo cáo phân tích\n\nĐây là **tiếng Việt** có dấu: Phương trình $E = mc^2$."),
        nbformat.v4.new_markdown_cell(
            "## Kết quả\n\n| Chỉ số | Giá trị |\n|---|---:|\n| Độ chính xác | 0.95 |\n\n$$\\sum_{i=1}^n x_i$$\n\n"
            "- mục một\n- mục hai\n\n> trích dẫn\n\n[Liên kết](https://example.com/a_b?x=1%20)"
        ),
        code,
        err,
        svg,
        hidden,
    ]
    return nb


# ---------------------------------------------------------------------------
# Converter
# ---------------------------------------------------------------------------


def test_escape_specials():
    out = L.latex_escape("a & b % c $ d # e _ f { g } ~ ^ \\")
    assert r"\&" in out and r"\%" in out and r"\$" in out and r"\#" in out and r"\_" in out
    assert r"\{" in out and r"\}" in out and r"\textasciitilde{}" in out and r"\textbackslash{}" in out


def test_markdown_headings_emphasis_code():
    tex = L.markdown_to_latex("# One\n## Two\n### Three\n\n*em* **bold** `a_b` ~~gone~~")
    assert r"\section{One}" in tex and r"\subsection{Two}" in tex and r"\subsubsection{Three}" in tex
    assert r"\emph{em}" in tex and r"\textbf{bold}" in tex and r"\texttt{a\_" in tex and r"\sout{gone}" in tex
    rep = L.markdown_to_latex("# Ch", kind="report")
    assert r"\chapter{Ch}" in rep


def test_markdown_math_passthrough():
    tex = L.markdown_to_latex("Inline $a_1 + b^2$ and cost \\$5.\n\n$$\\frac{a}{b}$$\n\n\\begin{align}x&=1\\end{align}")
    assert "$a_1 + b^2$" in tex
    assert r"\frac{a}{b}" in tex and r"\[" in tex
    assert r"\begin{align}x&=1\end{align}" in tex
    # Code spans keep dollars literal.
    assert r"\$" in L.markdown_to_latex("`$x$`")


def test_markdown_table_and_lists_links():
    tex = L.markdown_to_latex("| a | b_c |\n|:-:|--:|\n| 1 | 2 |\n\n1. x\n2. y\n\n[t](http://e.com/a_b) <http://e.com>")
    assert r"\begin{tabular}{cr}" in tex and r"\toprule" in tex and r"\midrule" in tex and r"\bottomrule" in tex
    assert r"\textbf{b\_c}" in tex
    assert r"\begin{enumerate}" in tex
    assert r"\href{http://e.com/a_b}{t}" in tex and r"\url{http://e.com}" in tex


def test_markdown_image_resolver():
    seen = []
    tex = L.markdown_to_latex("![alt](img/p.png)", image_resolver=lambda u, a: seen.append(u) or "files/p.png")
    assert seen == ["img/p.png"] and r"\includegraphics" in tex and "files/p.png" in tex
    assert "[Image: alt]" in L.markdown_to_latex("![alt](x.png)")


def test_html_dataframe_table():
    tex = L.html_table_to_latex(DATAFRAME_HTML)
    assert r"\begin{tabular}" in tex and r"Bình \& Co" in tex and r"An\_1" in tex
    big = "<table><tr><th>a</th></tr>" + "".join(f"<tr><td>{i}</td></tr>" for i in range(80)) + "</table>"
    assert "30 more rows" in L.html_table_to_latex(big, max_rows=50)


def test_notebook_to_latex_content():
    res = L.notebook_to_latex(make_notebook(), engine="xelatex", assets_dir="report_files")
    tex = res["tex"]
    assert res["title"] == "Báo cáo phân tích"
    assert r"\title{Báo cáo phân tích}" in tex and r"\maketitle" in tex
    assert r"\usepackage{fontspec}" in tex and "inputenc" not in tex
    assert r"\subsection{Kết quả}" in tex or r"\section{Kết quả}" in tex
    assert r"\begin{lstlisting}[style=nbcode,language=Python]" in tex
    assert "Xin chào thế giới" in tex and r"50\%" in tex
    assert "report_files/cell2_output1.png" in tex and "report_files/cell2_output1.png" in res["assets"]
    assert res["assets"]["report_files/cell2_output1.png"] == tiny_png()
    assert r"\begin{nberroroutput}" in tex and "\x1b" not in tex and "ZeroDivisionError" in tex
    assert "SVG output omitted" in tex and any("SVG" in w for w in res["warnings"])
    assert "secret" not in tex
    assert "$E = mc^2$" in tex
    assert [s["title"] for s in res["sections"]] == ["Kết quả"]
    assert L.validate_latex(tex)["valid"], L.validate_latex(tex)


def test_notebook_to_latex_options():
    nb = make_notebook()
    res = L.notebook_to_latex(nb, include_code=False, include_output=False, engine="pdflatex", title="T")
    assert "lstlisting" not in res["tex"] and "nboutput}" not in res["tex"].split("begin{document}")[1]
    assert r"\usepackage[utf8]{inputenc}" in res["tex"] and not res["assets"]
    plain = L.notebook_to_latex(nb, syntax_highlighting=False)["tex"]
    assert "style=nbplain" in plain
    beamer = L.notebook_to_latex(nb, template="beamer")["tex"]
    assert r"\begin{frame}" in beamer and r"\titlepage" in beamer
    assert L.validate_latex(beamer)["valid"], L.validate_latex(beamer)
    with pytest.raises(ExtrasError):
        L.notebook_to_latex(nb, template="nope")


# ---------------------------------------------------------------------------
# Validator and editing helpers
# ---------------------------------------------------------------------------

GOOD = r"""\documentclass{article}
\usepackage{graphicx}
\begin{document}
\section{A}\label{sec:a}
See \ref{sec:a}. 50\% \{ok\} % a { comment
\includegraphics{x.png}
\end{document}
"""


def test_validate_good():
    r = L.validate_latex(GOOD)
    assert r["valid"] and not r["errors"] and r["document_class"] == "article"


def test_validate_problems():
    bad = (
        "\\documentclass{article}\n\\begin{document}\n\\begin{itemize}\n\\item {x\n"
        "\\end{enumerate}\n\\toprule \\href{a}{b} \\begin{lstlisting}\n{{{\n\\end{lstlisting}\n"
        "\\label{a}\\label{a}\\ref{zzz}\n\\end{document}\n"
    )
    r = L.validate_latex(bad)
    assert not r["valid"]
    msgs = " ".join(e["message"] for e in r["errors"])
    assert "Unclosed brace" in msgs
    assert "itemize" in msgs
    assert {"booktabs", "hyperref", "listings"} <= set(r["missing_packages"])
    assert any("Duplicate" in w for w in r["warnings"]) and any("zzz" in w for w in r["warnings"])
    lines = {e["line"] for e in r["errors"] if "brace" in e["message"]}
    assert 4 in lines  # the lstlisting braces are ignored
    r2 = L.validate_latex("\\documentclass{article}\n\\begin{document}\n")
    assert any("end{document}" in e["message"] or "never closed" in e["message"] for e in r2["errors"])


def test_edit_replace_insert_delete():
    new, info = L.edit(GOOD, find=r"\section{A}", replace=r"\section{B}")
    assert r"\section{B}" in new and info["replacements"] == 1 and info["lines_modified"] == 1
    new, _ = L.edit(new, find=r"\\section\{(\w)\}", replace=r"\\subsection{\1}", regex=True)
    assert r"\subsection{B}" in new
    new, info = L.edit(new, insert_at_line=4, insert_text="% inserted")
    assert new.split("\n")[3] == "% inserted"
    new, _ = L.edit(new, delete_lines="4")
    assert "% inserted" not in new
    with pytest.raises(ExtrasError):
        L.edit(GOOD, find="not there", replace="x")
    with pytest.raises(ExtrasError):
        L.edit(GOOD)


def test_create_templates_valid():
    for t in L.template_names():
        src = L.create(t, title="Tiêu đề", author="Tác giả", packages=["siunitx"])
        r = L.validate_latex(src)
        assert r["valid"], (t, r["errors"])
        assert "siunitx" in src
    assert "aspectratio=169" in L.create("beamer")
    assert "inputenc" in L.create("article", engine="pdflatex")


def test_figure_table_insert():
    fig = L.figure_block("img/a.png", caption="Cap & 1", label="fig:a", position="top")
    assert "[t]" in fig and r"Cap \& 1" in fig and r"\label{fig:a}" in fig
    new, line = L.insert_block(GOOD, fig)
    lines = new.split("\n")
    assert lines[line - 1].startswith(r"\begin{figure}") and new.rstrip().endswith(r"\end{document}")
    tbl = L.table_block([["Name", "Val"], ["a_b", 1.5], ["c", 2]], caption="T")
    assert r"\begin{tabular}{lr}" in tbl and r"a\_b" in tbl and r"\textbf{Name}" in tbl
    beamer = L.create("beamer")
    new, _ = L.insert_block(beamer, fig, frame_title="Cap")
    assert "\\begin{frame}{Cap}\n\\begin{figure}" in new
    new, line = L.insert_block(GOOD, "X", after_marker=r"\section{A}")
    assert new.split("\n")[line - 1] == "X"
    with pytest.raises(ExtrasError):
        L.table_block([])


def test_design_templates_idempotent():
    assert {"beamer-semantic", "ieee-paper", "acm-paper", "technical-report", "moderncv"} <= set(
        L.list_design_templates()["templates"]
    )
    beamer = L.create("beamer")
    once, info = L.apply_design_template(beamer, "beamer-semantic")
    twice, _ = L.apply_design_template(once, "beamer-semantic")
    assert once == twice and once.count("jupyter-mcp-extras:design beamer-semantic") == 1
    assert "0173B2" in once and r"\pos" in once and info["rules"]
    tr, _ = L.apply_design_template(L.create("article"), "technical-report", {"colors": {"primary": "#112233"}})
    assert "112233" in tr and "fancyhdr" in tr and L.validate_latex(tr)["valid"]
    ieee, _ = L.apply_design_template(L.create("article"), "ieee-paper")
    assert r"\documentclass[conference]{IEEEtran}" in ieee and "geometry" not in ieee
    with pytest.raises(ExtrasError):
        L.apply_design_template(L.create("article"), "beamer-semantic")


# ---------------------------------------------------------------------------
# PDF helpers
# ---------------------------------------------------------------------------


def blank_pdf(pages: int, title: str = "") -> bytes:
    from pypdf import PdfWriter

    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    if title:
        w.add_metadata({"/Title": title})
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_parse_pages():
    assert L.parse_pages("1-3,7", 10) == [1, 2, 3, 7]
    assert L.parse_pages([2, "4-5"], 10) == [2, 4, 5]
    assert L.parse_pages("-1", 10) == [10]
    assert L.parse_pages("8-", 10) == [8, 9, 10]
    with pytest.raises(ExtrasError):
        L.parse_pages("11", 10)
    with pytest.raises(ExtrasError):
        L.parse_pages("x", 10)


def test_pdf_merge_extract_metadata():
    from pypdf import PdfReader

    merged, total = L.pdf_merge([blank_pdf(2), blank_pdf(3)], bookmarks=["Part A", "Part B"])
    assert total == 5
    reader = PdfReader(io.BytesIO(merged))
    titles = [o.title for o in reader.outline]
    assert titles == ["Part A", "Part B"]
    assert reader.get_destination_page_number(reader.outline[1]) == 2
    part, sel = L.pdf_extract(merged, "1,4-5")
    assert sel == [1, 4, 5] and L.pdf_page_count(part) == 3
    updated = L.pdf_set_metadata(part, title="Tiêu đề", author="Me", keywords=["a", "b"])
    info = L.pdf_info(updated)
    assert info["title"] == "Tiêu đề" and info["author"] == "Me" and info["keywords"] == ["a", "b"]
    assert info["pages"] == 3 and info["size_kb"] > 0


def test_parse_log():
    log = (
        "./doc.tex:12: Undefined control sequence.\nl.12 \\foo\n"
        "! LaTeX Error: File `missing.sty' not found.\n\nl.3 \\usepackage\n"
        "Overfull \\hbox (12.0pt too wide) in paragraph at lines 5--6\n"
        "LaTeX Warning: Reference `x' on page 1 undefined on input line 9.\n"
        "Missing character: There is no ế (U+1EBF) in font [Inconsolatazi4-Regular.otf]/OT!\n"
    )
    r = L.parse_log(log)
    assert {"message": "Undefined control sequence.", "line": 12} in r["errors"]
    assert any(e["line"] == 3 for e in r["errors"])
    assert r["missing_packages"] == ["missing.sty"]
    assert any(w.startswith("Overfull") for w in r["warnings"]) and any("Reference" in w for w in r["warnings"])
    assert any("no glyph" in w and "ế" in w for w in r["warnings"])
    # Tectonic writes no .log; the same diagnostic arrives on stdout with a mangled glyph.
    out = "warning: a.tex:67: Missing character: There is no \ufffd\ufffd (U+1EDB) in font [Inconsolatazi4-Regular.otf]/OT:script=latn;!"
    r2 = L.parse_log("", out)
    assert r2["warnings"] == ["Font Inconsolatazi4-Regular.otf has no glyph for: ớ (characters dropped; choose another font)"]
    assert r2["errors"] == []


# ---------------------------------------------------------------------------
# Tools (LocalFileStore backend)
# ---------------------------------------------------------------------------


class Recorder:
    def __init__(self):
        self.tools = {}

    def tool(self, *a, **k):
        def deco(fn):
            self.tools[fn.__name__] = fn
            return fn

        return deco


@pytest.fixture
def env(tmp_path):
    backend = Backend(Config(root_dir=tmp_path, state_dir=tmp_path / ".state"))
    rec = Recorder()
    register_latex_tools(rec, lambda: backend)
    (tmp_path / "work").mkdir()
    nbformat.write(make_notebook(), tmp_path / "work" / "report.ipynb")
    return rec.tools, tmp_path


def run(coro):
    return asyncio.run(coro)


EXPECTED_TOOLS = {
    "notebook_to_latex", "notebook_to_pdf", "compile_latex", "latex_validate", "latex_edit",
    "latex_create", "latex_insert_figure", "latex_insert_table", "pdf_merge", "pdf_extract_pages",
    "pdf_metadata", "list_design_templates", "apply_design_template",
}


def _mcp_server():
    try:
        from mcp.server.mcpserver import MCPServer  # mcp >= 2

        return MCPServer("t")
    except ImportError:
        from mcp.server.fastmcp import FastMCP  # mcp 1.x

        return FastMCP("t")


def test_register_with_mcp_server(env):
    _, root = env
    backend = Backend(Config(root_dir=root, state_dir=root / ".state"))
    mcp = _mcp_server()
    register_latex_tools(mcp, lambda: backend)
    names = {t.name for t in run(mcp.list_tools())}
    assert EXPECTED_TOOLS <= names and len(EXPECTED_TOOLS) == 13
    (root / "a.pdf").write_bytes(blank_pdf(2))
    # Round-trip through the server's argument validation.
    result = run(mcp.call_tool("pdf_extract_pages", {"pdf_path": "a.pdf", "pages": "2", "output_path": "b.pdf"}))
    assert (root / "b.pdf").exists(), result


def test_tool_notebook_to_latex(env):
    tools, root = env
    r = run(tools["notebook_to_latex"]("work/report.ipynb", engine="xelatex"))
    assert r["success"] and r["latex_path"] == "work/report.tex" and r["sections"] == ["Kết quả"]
    assert (root / "work/report_files/cell2_output1.png").read_bytes() == tiny_png()
    assert "report_files/cell2_output1.png" in (root / "work/report.tex").read_text()


def test_tool_edit_create_insert_validate(env):
    tools, root = env
    r = run(tools["latex_create"]("doc/main.tex", template="article", title="Hello", packages=["siunitx"]))
    assert r["success"] and r["template_used"] == "article" and r["lines"] > 5
    with pytest.raises(ExtrasError):
        run(tools["latex_create"]("doc/main.tex"))
    (root / "doc/img").mkdir()
    (root / "doc/img/p.png").write_bytes(tiny_png())
    f = run(tools["latex_insert_figure"]("doc/main.tex", "doc/img/p.png", caption="Hình 1", label="fig:p"))
    assert "{img/p.png}" in f["latex_code"] and not f["warnings"]
    t = run(tools["latex_insert_table"]("doc/main.tex", [["a", "b"], [1, 2]], caption="Bảng", label="tab:t"))
    assert t["success"] and t["inserted_at_line"] > f["inserted_at_line"]
    e = run(tools["latex_edit"]("doc/main.tex", find="Hello", replace="Xin chào"))
    assert e["lines_modified"] == 1 and "Xin chào" in (root / "doc/main.tex").read_text()
    v = run(tools["latex_validate"]("doc/main.tex"))
    assert v["valid"], v
    d = run(tools["apply_design_template"]("doc/main.tex", "technical-report"))
    assert d["changed"]
    d2 = run(tools["apply_design_template"]("doc/main.tex", "technical-report"))
    assert not d2["changed"]
    assert "templates" in run(tools["list_design_templates"]())


def test_tool_pdf_utils(env):
    tools, root = env
    (root / "a.pdf").write_bytes(blank_pdf(2))
    (root / "b.pdf").write_bytes(blank_pdf(1))
    m = run(tools["pdf_merge"](["a.pdf", "b.pdf"], "out/m.pdf", bookmarks=["A", "B"]))
    assert m["total_pages"] == 3 and (root / "out/m.pdf").exists()
    x = run(tools["pdf_extract_pages"]("out/m.pdf", "2-3", "out/x.pdf"))
    assert x["pages_extracted"] == 2
    meta = run(tools["pdf_metadata"]("out/x.pdf", title="T", keywords=["k1", "k2"]))
    assert meta["updated"] and meta["title"] == "T" and meta["keywords"] == ["k1", "k2"] and meta["pages"] == 2
    assert run(tools["pdf_metadata"]("out/x.pdf"))["title"] == "T"


@needs_unicode_engine
def test_tool_notebook_to_pdf_end_to_end(env):
    from pypdf import PdfReader

    tools, root = env
    r = run(tools["notebook_to_pdf"]("work/report.ipynb", engine=UNICODE_ENGINE, keep_tex=True))
    assert r["success"], r
    assert r["pdf_path"] == "work/report.pdf" and r["pages"] >= 1 and r["size_kb"] > 1
    reader = PdfReader(root / "work/report.pdf")
    assert len(reader.pages) == r["pages"]
    text = " ".join(p.extract_text() for p in reader.pages)
    for needle in ("Báo cáo phân tích", "Kết quả", "Xin chào thế giới", "ZeroDivisionError"):
        assert needle in text, needle
    assert (root / "work/report.tex").exists() and (root / "work/report_files/cell2_output1.png").exists()


@needs_engine
def test_tool_compile_latex_and_errors(env):
    tools, root = env
    engine = UNICODE_ENGINE or "pdflatex"
    run(tools["latex_create"]("doc/main.tex", title="Doc", engine=engine))
    (root / "doc/p.png").write_bytes(tiny_png())
    run(tools["latex_insert_figure"]("doc/main.tex", "p.png", caption="Pic"))
    r = run(tools["compile_latex"]("doc/main.tex", engine=engine, output_dir="build"))
    assert r["success"], r
    assert r["pdf_path"] == "build/main.pdf" and (root / "build/main.pdf").exists() and r["pages"] >= 1
    run(tools["latex_edit"]("doc/main.tex", find=r"\maketitle", replace=r"\maketitle \undefinedmacro"))
    bad = run(tools["compile_latex"]("doc/main.tex", engine=engine))
    assert not bad["success"] and bad["errors"]
    assert any("Undefined control sequence" in e["message"] for e in bad["errors"]), bad["errors"]
    v = run(tools["latex_validate"]("doc/main.tex", compile_check=True, engine=engine))
    assert not v["valid"] and v["compile"]["success"] is False


def test_find_engine_errors():
    with pytest.raises(ExtrasError):
        L.find_engine("bogus")
