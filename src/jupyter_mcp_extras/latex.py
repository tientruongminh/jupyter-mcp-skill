"""LaTeX and PDF logic for jupyter-mcp-extras (no MCP imports).

* Markdown -> LaTeX with mistune (no pandoc).
* Notebook -> LaTeX with code, outputs, images and pandas tables.
* Compile with tectonic / xelatex / lualatex / pdflatex and parse the log.
* Static validation, small editing helpers, design templates.
* PDF merge / extract / metadata with pypdf.
"""

from __future__ import annotations

import base64
import difflib
import html as html_lib
import io
import posixpath
import re
import shutil
import subprocess
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

import mistune

from .backend import ExtrasError


class LatexError(ExtrasError):
    """A user-facing LaTeX/PDF error."""


# ---------------------------------------------------------------------------
# Escaping
# ---------------------------------------------------------------------------

_TEXT_ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "^": r"\textasciicircum{}",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "%": r"\%",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
    "|": r"\textbar{}",
}
_TEXT_RE = re.compile("|".join(re.escape(k) for k in _TEXT_ESCAPES))
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def latex_escape(text: str) -> str:
    """Escape plain text for LaTeX body text."""
    text = _CTRL_RE.sub("", text or "")
    return _TEXT_RE.sub(lambda m: _TEXT_ESCAPES[m.group(0)], text)


def strip_ansi(text: str) -> str:
    return _CTRL_RE.sub("", _ANSI_RE.sub("", text or ""))


def tt_escape(text: str) -> str:
    """Escape for monospace text, allowing line breaks after punctuation."""
    out = latex_escape(text)
    # Allow breaking long identifiers/paths.
    return re.sub(r"(\\_|/|\.|,|=)", r"\1\\allowbreak{}", out)


def url_escape(url: str) -> str:
    return url.replace("\\", "/").replace("%", r"\%").replace("#", r"\#").replace("{", "%7B").replace("}", "%7D")


def wrap_lines(text: str, width: int = 84) -> list[str]:
    lines: list[str] = []
    for line in text.split("\n"):
        line = line.expandtabs(4)
        while len(line) > width:
            lines.append(line[:width])
            line = "  " + line[width:]
        lines.append(line)
    return lines


def output_block(text: str, kind: str = "nboutput", width: int = 84) -> str:
    """Render arbitrary text as an escaped, wrapped monospace block."""
    text = strip_ansi(text).rstrip("\n")
    if not text.strip():
        return ""
    rendered = []
    for line in wrap_lines(text, width):
        lead = len(line) - len(line.lstrip(" "))
        body = tt_escape(line.lstrip(" "))
        prefix = f"\\hspace*{{{lead * 0.5:g}em}}" if lead else ""
        rendered.append((prefix + body) if (prefix or body) else r"\mbox{}")
    return f"\\begin{{{kind}}}\n" + "\\par\n".join(rendered) + f"\\par\n\\end{{{kind}}}\n"


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

DESIGN_TEMPLATES: dict[str, dict[str, Any]] = {
    "beamer-semantic": {
        "description": "Beamer presentation with a semantic, colour-blind-safe colour system",
        "applies_to": "beamer documents",
        "colors": {
            "positive": "0173B2",
            "negative": "DE8F05",
            "emphasis": "029E73",
            "neutral": "888888",
            "cbPurple": "CC78BC",
        },
        "macros": {"\\pos{x}": "positive colour", "\\con{x}": "negative colour", "\\HL{x}": "emphasis colour"},
        "rules": [
            "Always 16:9 aspect ratio (aspectratio=169)",
            "Always 10pt font (not 11pt/12pt)",
            "Max 2 colored boxes per slide",
            "Telegraphic style: keyword phrases, not full sentences",
            "WCAG AA compliant: contrast ratio >= 4.5:1",
            "Colorblind-safe: use blue+orange, not red+green",
        ],
    },
    "ieee-paper": {
        "description": "IEEE conference paper (IEEEtran, conference mode)",
        "applies_to": "article-like documents (replaces \\documentclass)",
        "documentclass": "IEEEtran",
        "class_options": ["conference"],
        "packages": ["cite", "amsmath", "amssymb", "graphicx", "xcolor"],
    },
    "acm-paper": {
        "description": "ACM conference paper (acmart, sigconf)",
        "applies_to": "article-like documents (replaces \\documentclass)",
        "documentclass": "acmart",
        "class_options": ["sigconf", "nonacm"],
        "packages": ["amsmath", "graphicx", "booktabs"],
    },
    "technical-report": {
        "description": "Technical report with fancy headers and coloured headings",
        "applies_to": "article/report documents",
        "colors": {"primary": "1E3C72", "secondary": "646464"},
        "features": ["fancyhdr", "coloured section titles", "coloured links"],
    },
    "moderncv": {
        "description": "Modern CV/Resume (moderncv class)",
        "applies_to": "moderncv documents (create one with latex_create template='moderncv')",
        "styles": ["banking", "casual", "classic", "oldstyle", "fancy"],
        "colors": ["blue", "orange", "green", "red", "purple", "grey", "black", "burgundy"],
    },
}

DOCUMENT_TEMPLATES: dict[str, dict[str, Any]] = {
    "article": {"class": "article", "options": ["11pt"], "kind": "article"},
    "report": {"class": "report", "options": ["11pt"], "kind": "report"},
    "book": {"class": "book", "options": ["11pt"], "kind": "report"},
    "minimal": {"class": "article", "options": [], "kind": "article", "minimal": True},
    "beamer": {"class": "beamer", "options": ["aspectratio=169", "10pt"], "kind": "beamer"},
    "beamer-semantic": {"class": "beamer", "options": ["aspectratio=169", "10pt"], "kind": "beamer", "design": "beamer-semantic"},
    "ieee-paper": {"class": "IEEEtran", "options": ["conference"], "kind": "article", "paper_option": False, "wrap": 50},
    "acm-paper": {"class": "acmart", "options": ["sigconf", "nonacm"], "kind": "article", "paper_option": False, "wrap": 50},
    "technical-report": {"class": "article", "options": ["11pt"], "kind": "article", "design": "technical-report"},
    "moderncv": {"class": "moderncv", "options": ["11pt", "sans"], "kind": "cv"},
}

ENGINES = ("tectonic", "xelatex", "lualatex", "pdflatex")


def template_names() -> list[str]:
    return list(DOCUMENT_TEMPLATES)


def _check_template(template: str) -> dict[str, Any]:
    if template not in DOCUMENT_TEMPLATES:
        raise LatexError(f"Unknown template {template!r}. Available: {', '.join(DOCUMENT_TEMPLATES)}")
    return DOCUMENT_TEMPLATES[template]


def uses_fontspec(engine: str) -> bool:
    return engine != "pdflatex"


def preamble(
    template: str = "article",
    engine: str = "xelatex",
    packages: list[str] | None = None,
    title: str | None = None,
    author: str | None = None,
    paper_size: str = "a4",
    date: str | None = r"\today",
    for_notebook: bool = False,
) -> str:
    """Return everything up to (not including) ``\\begin{document}``."""
    spec = _check_template(template)
    kind = spec["kind"]
    options = list(spec["options"])
    if spec.get("paper_option", True) and kind not in ("beamer",) and paper_size:
        paper = {"a4": "a4paper", "letter": "letterpaper", "a5": "a5paper", "legal": "legalpaper"}.get(paper_size.lower())
        if paper is None:
            raise LatexError("paper_size must be a4, letter, a5 or legal")
        options.append(paper)
    lines = [f"\\documentclass[{','.join(options)}]{{{spec['class']}}}" if options else f"\\documentclass{{{spec['class']}}}"]
    if uses_fontspec(engine):
        # tracinglostchars logs characters the font cannot show (reported by compile_tex).
        lines += [r"\usepackage{fontspec}", r"\tracinglostchars=1"]
    else:
        lines += [r"\usepackage[utf8]{inputenc}", r"\usepackage[T1]{fontenc}", r"\usepackage{lmodern}"]
    if kind == "cv":
        lines += [r"\moderncvstyle{banking}", r"\moderncvcolor{blue}", r"\usepackage[scale=0.8]{geometry}"]
    elif not spec.get("minimal") or for_notebook:
        base = ["amsmath", "amssymb", "graphicx", "booktabs", "xcolor", "listings"]
        if kind != "beamer" and spec.get("paper_option", True):
            base.append("geometry")  # IEEEtran/acmart set their own margins
        base += ["ulem"]
        for pkg in base:
            if spec["class"] == "acmart" and pkg in ("amssymb",):
                continue
            opt = "[normalem]" if pkg == "ulem" else ("[margin=2.5cm]" if pkg == "geometry" else "")
            lines.append(f"\\usepackage{opt}{{{pkg}}}")
    for pkg in packages or []:
        pkg = pkg.strip()
        if not pkg:
            continue
        lines.append(pkg if pkg.startswith("\\") else f"\\usepackage{{{pkg}}}")
    if not spec.get("minimal") or for_notebook:
        if spec["class"] not in ("beamer", "acmart") and kind != "cv":
            lines.append(r"\usepackage[hidelinks]{hyperref}")
        if kind != "cv":
            lines += _notebook_styles()
    design = spec.get("design")
    lines_text = "\n".join(lines) + "\n"
    if kind == "cv":
        given, _, family = (author or "First Last").partition(" ")
        lines_text += f"\\name{{{latex_escape(given)}}}{{{latex_escape(family)}}}\n"
        if title:
            lines_text += f"\\title{{{latex_escape(title)}}}\n"
    else:
        if title is not None:
            lines_text += f"\\title{{{title}}}\n"
        if author is not None:
            lines_text += f"\\author{{{author}}}\n"
        if date is not None and title is not None:
            lines_text += f"\\date{{{date}}}\n"
    if design:
        lines_text = _insert_design(lines_text + "\\begin{document}\n", design, {})[0].replace("\\begin{document}\n", "")
    return lines_text


def _notebook_styles() -> list[str]:
    return [
        r"\definecolor{nbcodebg}{HTML}{F7F7F7}",
        r"\definecolor{nbkeyword}{HTML}{0033B3}",
        r"\definecolor{nbstring}{HTML}{067D17}",
        r"\definecolor{nbcomment}{HTML}{8C8C8C}",
        r"\definecolor{nbprompt}{HTML}{9E9E9E}",
        r"\definecolor{nberror}{HTML}{B00020}",
        r"\lstdefinestyle{nbcode}{basicstyle=\ttfamily\small,backgroundcolor=\color{nbcodebg},"
        r"keywordstyle=\color{nbkeyword}\bfseries,stringstyle=\color{nbstring},commentstyle=\color{nbcomment}\itshape,"
        r"breaklines=true,breakatwhitespace=false,columns=fullflexible,keepspaces=true,showstringspaces=false,"
        r"frame=single,rulecolor=\color{nbcodebg},xleftmargin=4pt,xrightmargin=4pt,upquote=true,tabsize=4}",
        r"\lstdefinestyle{nbplain}{basicstyle=\ttfamily\small,backgroundcolor=\color{nbcodebg},breaklines=true,"
        r"columns=fullflexible,keepspaces=true,showstringspaces=false,frame=single,rulecolor=\color{nbcodebg},upquote=true,tabsize=4}",
        r"\newenvironment{nboutput}{\par\begingroup\small\ttfamily\raggedright\setlength{\parindent}{0pt}\setlength{\parskip}{0pt}}{\par\endgroup\medskip}",
        r"\newenvironment{nberroroutput}{\par\begingroup\small\ttfamily\raggedright\setlength{\parindent}{0pt}\setlength{\parskip}{0pt}\color{nberror}}{\par\endgroup\medskip}",
        r"\newcommand{\nbprompt}[1]{\par\noindent{\color{nbprompt}\scriptsize\ttfamily #1}\par\nopagebreak}",
    ]


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def _is_number(text: str) -> bool:
    return bool(re.fullmatch(r"\s*[-+]?(\d[\d,]*\.?\d*|\.\d+)([eE][-+]?\d+)?%?\s*", text or ""))


def tabular(
    rows: list[list[Any]],
    header_rows: int = 1,
    align: str | None = None,
    escape: bool = True,
    max_width_cols: int = 7,
) -> str:
    """A booktabs ``tabular`` (resized to the line width when wide)."""
    if not rows:
        raise LatexError("Table data is empty")
    width = max(len(r) for r in rows)
    norm = [[("" if c is None else str(c)) for c in r] + [""] * (width - len(r)) for r in rows]
    if align is None:
        cols = []
        body = norm[header_rows:] or norm
        for j in range(width):
            values = [r[j] for r in body if r[j].strip()]
            cols.append("r" if values and all(_is_number(v) for v in values) else "l")
        align = "".join(cols)
    align = align.replace("|", "")
    if len(align) != width:
        raise LatexError(f"align has {len(align)} columns but the data has {width}")
    if set(align) - set("lcr"):
        raise LatexError("align may only contain l, c and r")
    fmt = (lambda c: latex_escape(c)) if escape else (lambda c: c)
    out = [f"\\begin{{tabular}}{{{align}}}", r"\toprule"]
    for i, row in enumerate(norm):
        cells = [fmt(c) for c in row]
        if i < header_rows:
            cells = [f"\\textbf{{{c}}}" if c else c for c in cells]
        out.append(" & ".join(cells) + r" \\")
        if i == header_rows - 1 and header_rows and len(norm) > header_rows:
            out.append(r"\midrule")
    out.append(r"\bottomrule")
    out.append(r"\end{tabular}")
    body = "\n".join(out)
    if width > max_width_cols:
        body = "\\resizebox{\\linewidth}{!}{%\n" + body + "%\n}"
    return body


class _HTMLTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[dict[str, Any]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._section = "body"
        self.text_after: list[str] = []
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._depth += 1
            self.tables.append({"head": [], "body": []})
        elif not self.tables:
            return
        elif tag == "thead":
            self._section = "head"
        elif tag == "tbody":
            self._section = "body"
        elif tag == "tr":
            self._row = []
            self._all_th = True
        elif tag in ("td", "th"):
            if tag == "td":
                self._all_th = False
            self._cell = []
            span = dict(attrs).get("colspan")
            self._colspan = int(span) if span and str(span).isdigit() else 1
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if not self.tables:
            return
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            self._row.append(text)
            self._row.extend([""] * (getattr(self, "_colspan", 1) - 1))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            t = self.tables[-1]
            if self._section == "body" and self._all_th and not t["body"] and not t["head"]:
                t["head"].append(self._row)
            else:
                t[self._section].append(self._row)
            self._row = None
        elif tag == "thead":
            self._section = "body"
        elif tag == "table":
            self._depth -= 1

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
        elif self.tables and self._depth == 0 and data.strip():
            self.text_after.append(data.strip())


def html_tables(html: str) -> tuple[list[dict[str, Any]], str]:
    parser = _HTMLTableParser()
    parser.feed(html)
    parser.close()
    return parser.tables, " ".join(parser.text_after)


def html_table_to_latex(html: str, max_rows: int = 50) -> str | None:
    tables, trailing = html_tables(html)
    if not tables:
        return None
    chunks = []
    for t in tables:
        head, body = t["head"], t["body"]
        extra = len(body) - max_rows
        if extra > 0:
            body = body[:max_rows] + [[f"... {extra} more rows"]]
        rows = head + body
        if not rows:
            continue
        chunks.append("\\begin{center}\\small\n" + tabular(rows, header_rows=len(head)) + "\n\\end{center}\n")
    if trailing:
        chunks.append(latex_escape(trailing) + "\n\n")
    return "".join(chunks) or None


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

_CELL_SEP = "\x1fJMXCELL\x1f"
_FRAME_MARK = "\x1fJMXFRAME\x1f"
_MATH_TOKEN = "jmxmath{}z"
_MATH_RE = re.compile(
    r"(?P<code>```.*?```|~~~.*?~~~|`[^`\n]+`)"
    r"|(?P<display>\$\$.+?\$\$)"
    r"|(?P<bracket>\\\[.+?\\\])"
    r"|(?P<env>\\begin\{(?P<envname>equation|align|gather|multline|eqnarray|alignat|flalign)(?P<star>\*?)\}.*?\\end\{(?P=envname)(?P=star)\})"
    r"|(?P<inline>(?<![\\$])\$(?!\s)(?:[^$\n]|\\\$)+?(?<![\s\\])\$(?!\d))",
    re.S,
)

_HEADINGS = {
    "article": ["section", "subsection", "subsubsection", "paragraph", "subparagraph", "subparagraph"],
    "report": ["chapter", "section", "subsection", "subsubsection", "paragraph", "subparagraph"],
}


class LatexRenderer(mistune.HTMLRenderer):
    """mistune renderer producing LaTeX."""

    def __init__(
        self,
        kind: str = "article",
        image_resolver: Callable[[str, str], str | None] | None = None,
        engine: str = "xelatex",
    ) -> None:
        super().__init__(escape=False)
        self.kind = kind
        self.image_resolver = image_resolver
        self.engine = engine
        self.sections: list[dict[str, Any]] = []
        self._aligns: list[str] = []

    # inline
    def text(self, text: str) -> str:
        return latex_escape(text)

    def emphasis(self, text: str) -> str:
        return f"\\emph{{{text}}}"

    def strong(self, text: str) -> str:
        return f"\\textbf{{{text}}}"

    def strikethrough(self, text: str) -> str:
        return f"\\sout{{{text}}}"

    def codespan(self, text: str) -> str:
        return f"\\texttt{{{tt_escape(html_lib.unescape(text))}}}"

    def link(self, text: str, url: str, title: str | None = None) -> str:
        url = html_lib.unescape(url)
        plain = re.sub(r"\\[a-zA-Z]+\{\}|\\", "", text)
        if plain.strip() == url.strip() or not text.strip():
            return f"\\url{{{url_escape(url)}}}"
        if url.startswith("#"):
            return text
        return f"\\href{{{url_escape(url)}}}{{{text}}}"

    def image(self, text: str, url: str, title: str | None = None) -> str:
        url = html_lib.unescape(url)
        path = self.image_resolver(url, text) if self.image_resolver else None
        if not path:
            return f"[Image: {text or url_escape(url)}]"
        height = "0.75\\textheight" if self.kind == "beamer" else "0.6\\textheight"
        return f"\\includegraphics[width=0.8\\linewidth,height={height},keepaspectratio]{{{path}}}"

    def linebreak(self) -> str:
        return "\\\\\n"

    def softbreak(self) -> str:
        return "\n"

    def inline_html(self, html: str) -> str:
        if re.match(r"<br\s*/?>", html, re.I):
            return "\\\\\n"
        return ""

    # blocks
    def paragraph(self, text: str) -> str:
        return text.strip() + "\n\n"

    def heading(self, text: str, level: int, **attrs: Any) -> str:
        plain = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?\{([^{}]*)\}", r"\2", text)
        plain = re.sub(r"\\([{}$&#_%])", r"\1", plain).replace("\\textbackslash", "\\")
        self.sections.append({"title": plain.strip(), "level": level})
        if self.kind == "beamer":
            if level == 1:
                return f"{_FRAME_MARK}{text}{_FRAME_MARK}\\section{{{text}}}\n"
            if level == 2:
                return f"{_FRAME_MARK}{text}{_FRAME_MARK}\\subsection{{{text}}}\n"
            return f"\\textbf{{{text}}}\\par\n\n"
        names = _HEADINGS["report" if self.kind == "report" else "article"]
        return f"\\{names[min(level, 6) - 1]}{{{text}}}\n\n"

    def blank_line(self) -> str:
        return ""

    def thematic_break(self) -> str:
        return "\\par\\noindent\\rule{\\linewidth}{0.4pt}\\par\n\n"

    def block_text(self, text: str) -> str:
        return text

    def block_code(self, code: str, info: str | None = None) -> str:
        lang = (info or "").strip().split()[0] if info else ""
        return code_block(code, lang, engine=self.engine, highlight=True)

    def block_quote(self, text: str) -> str:
        return f"\\begin{{quote}}\n{text.strip()}\n\\end{{quote}}\n\n"

    def block_html(self, html: str) -> str:
        table = html_table_to_latex(html)
        if table:
            return table
        if re.match(r"\s*<br\s*/?>\s*$", html, re.I):
            return "\n\n"
        text = re.sub(r"<[^>]+>", " ", html)
        text = html_lib.unescape(text).strip()
        return (latex_escape(text) + "\n\n") if text else ""

    def block_error(self, text: str) -> str:
        return latex_escape(text)

    def list(self, text: str, ordered: bool, **attrs: Any) -> str:
        env = "enumerate" if ordered else "itemize"
        return f"\\begin{{{env}}}\n{text}\\end{{{env}}}\n\n"

    def list_item(self, text: str) -> str:
        return f"\\item {text.strip()}\n"

    # tables
    def table(self, text: str) -> str:
        aligns = "".join({"left": "l", "center": "c", "right": "r"}.get(a or "", "l") for a in self._aligns)
        self._aligns = []
        rows = [r for r in text.split("\n") if r.strip()]
        header = rows[:1]
        body = rows[1:]
        width = len(aligns) or 1
        out = [f"\\begin{{tabular}}{{{aligns or 'l'}}}", r"\toprule"]
        for r in header:
            out.append(r)
            out.append(r"\midrule")
        out.extend(body)
        out += [r"\bottomrule", r"\end{tabular}"]
        inner = "\n".join(out)
        if width > 7:
            inner = "\\resizebox{\\linewidth}{!}{%\n" + inner + "%\n}"
        return "\\begin{center}\\small\n" + inner + "\n\\end{center}\n\n"

    def table_head(self, text: str) -> str:
        cells = [c for c in text.split(_CELL_SEP)][:-1]
        return " & ".join(f"\\textbf{{{c}}}" if c else c for c in cells) + " \\\\\n"

    def table_body(self, text: str) -> str:
        return text

    def table_row(self, text: str) -> str:
        cells = text.split(_CELL_SEP)[:-1]
        return " & ".join(cells) + " \\\\\n"

    def table_cell(self, text: str, align: str | None = None, head: bool = False) -> str:
        if head:
            self._aligns.append(align or "left")
        return text.strip() + _CELL_SEP


def _protect_math(markdown: str) -> tuple[str, list[str]]:
    stash: list[str] = []

    def repl(m: re.Match) -> str:
        if m.group("code"):
            return m.group("code")
        raw = m.group(0)
        if m.group("display"):
            inner = raw[2:-2].strip()
            if re.match(r"\\begin\{", inner):
                latex = "\n" + inner + "\n"
            else:
                latex = "\n\\[\n" + inner + "\n\\]\n"
        elif m.group("bracket"):
            latex = "\n" + raw + "\n"
        elif m.group("env"):
            latex = "\n" + raw + "\n"
        else:
            latex = raw
        stash.append(latex)
        return _MATH_TOKEN.format(len(stash) - 1)

    return _MATH_RE.sub(repl, markdown), stash


def _restore_math(text: str, stash: list[str]) -> str:
    for i in range(len(stash) - 1, -1, -1):
        text = text.replace(_MATH_TOKEN.format(i), stash[i])
    return text


def markdown_to_latex(
    markdown: str,
    kind: str = "article",
    image_resolver: Callable[[str, str], str | None] | None = None,
    engine: str = "xelatex",
    sections: list[dict[str, Any]] | None = None,
) -> str:
    """Convert Markdown (with $math$) to a LaTeX fragment."""
    protected, stash = _protect_math(markdown or "")
    renderer = LatexRenderer(kind=kind, image_resolver=image_resolver, engine=engine)
    md = mistune.create_markdown(renderer=renderer, plugins=["table", "strikethrough", "url"])
    out = md(protected)
    if sections is not None:
        sections.extend(renderer.sections)
    return _restore_math(out if isinstance(out, str) else str(out), stash)


# ---------------------------------------------------------------------------
# Code
# ---------------------------------------------------------------------------

_LISTINGS_LANGS = {
    "python": "Python", "py": "Python", "python3": "Python", "ipython": "Python", "ipython3": "Python",
    "r": "R", "sql": "SQL", "bash": "bash", "sh": "bash", "shell": "bash", "c": "C", "cpp": "C++",
    "c++": "C++", "java": "Java", "julia": "", "javascript": "", "js": "", "json": "", "html": "HTML",
    "xml": "XML", "tex": "TeX", "latex": "TeX", "matlab": "Matlab", "go": "Go", "ruby": "Ruby",
}


def code_block(code: str, language: str = "", engine: str = "xelatex", highlight: bool = True) -> str:
    code = strip_ansi(code).rstrip("\n")
    if not code.strip():
        return ""
    non_ascii = any(ord(ch) > 127 for ch in code)
    if engine == "pdflatex" and non_ascii:
        # listings cannot handle multi-byte UTF-8 under pdflatex.
        return output_block(code, "nboutput").replace("nboutput", "nboutput", 1)
    lst_lang = _LISTINGS_LANGS.get((language or "").lower(), "")
    opts = ["style=nbcode" if highlight else "style=nbplain"]
    if highlight and lst_lang:
        opts.append(f"language={lst_lang}")
    code = code.replace("\\end{lstlisting}", "\\end {lstlisting}")
    return f"\\begin{{lstlisting}}[{','.join(opts)}]\n{code}\n\\end{{lstlisting}}\n"


# ---------------------------------------------------------------------------
# Notebook conversion
# ---------------------------------------------------------------------------

_IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "application/pdf": "pdf"}


def _text(value: Any) -> str:
    if isinstance(value, list):
        return "".join(value)
    return value or ""


def _tags(cell: dict) -> set[str]:
    meta = cell.get("metadata") or {}
    tags = set(meta.get("tags") or [])
    jupyter = meta.get("jupyter") or {}
    if jupyter.get("source_hidden"):
        tags.add("hide-input")
    if jupyter.get("outputs_hidden"):
        tags.add("hide-output")
    return {t.replace("_", "-") for t in tags}


def notebook_to_latex(
    nb: dict,
    template: str = "article",
    include_code: bool = True,
    include_output: bool = True,
    syntax_highlighting: bool = True,
    engine: str = "xelatex",
    title: str | None = None,
    author: str | None = None,
    paper_size: str = "a4",
    assets_dir: str = "notebook_files",
    image_loader: Callable[[str], bytes | None] | None = None,
    max_table_rows: int = 50,
) -> dict[str, Any]:
    """Convert a notebook (nbformat dict) to a LaTeX document.

    ``image_loader(relative_url)`` returns the bytes of a local image referenced from
    Markdown (relative to the notebook), or None when it cannot be found.

    Returns ``{"tex", "assets": {relpath: bytes}, "sections", "warnings"}``.
    """
    spec = _check_template(template)
    if spec["kind"] == "cv":
        raise LatexError("moderncv is a CV template; it cannot hold a notebook. Use latex_create instead.")
    kind = spec["kind"]
    if engine not in ENGINES:
        raise LatexError(f"engine must be one of {', '.join(ENGINES)}")
    language = ((nb.get("metadata") or {}).get("kernelspec") or {}).get("language") or (
        (nb.get("metadata") or {}).get("language_info") or {}
    ).get("name", "python")
    assets: dict[str, bytes] = {}
    warnings: list[str] = []
    sections: list[dict[str, Any]] = []
    cells = list(nb.get("cells") or [])

    # A leading "# Title" markdown heading becomes the document title.
    if title is None and cells and cells[0].get("cell_type") == "markdown":
        src = _text(cells[0].get("source")).lstrip()
        m = re.match(r"#\s+(.+?)\s*#*\s*(\n|$)", src)
        if m:
            title = m.group(1)
            rest = src[m.end():]
            cells[0] = dict(cells[0], source=rest)
    nb_meta = nb.get("metadata") or {}
    if title is None and nb_meta.get("title"):
        title = str(nb_meta["title"])
    if author is None and nb_meta.get("authors"):
        names = [a.get("name", "") if isinstance(a, dict) else str(a) for a in nb_meta["authors"]]
        author = ", ".join(n for n in names if n)

    def add_asset(name: str, data: bytes) -> str:
        rel = posixpath.join(assets_dir, name)
        assets[rel] = data
        return rel

    # Monospace output is wrapped to fit the text width (\small tt is ~5.2pt per char).
    wrap = spec.get("wrap") or (80 if kind == "beamer" else 84)
    chunks: list[str] = []
    for ci, cell in enumerate(cells):
        ctype = cell.get("cell_type")
        tags = _tags(cell)
        if tags & {"remove-cell", "hide-cell"}:
            continue
        if ctype == "markdown":
            attachments = cell.get("attachments") or {}

            def resolver(url: str, alt: str, _ci: int = ci, _att: dict = attachments) -> str | None:
                if url.startswith("attachment:"):
                    name = url.split(":", 1)[1]
                    bundle = _att.get(name) or {}
                    for mime, ext in _IMAGE_EXT.items():
                        if mime in bundle:
                            data = base64.b64decode(_text(bundle[mime]))
                            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", posixpath.splitext(name)[0])
                            return add_asset(f"cell{_ci}_att_{safe}.{ext}", data)
                    warnings.append(f"cell {_ci}: attachment {name} has no PNG/JPEG/PDF data")
                    return None
                if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):
                    warnings.append(f"cell {_ci}: remote image {url} not embedded")
                    return None
                ext = posixpath.splitext(url.split("?")[0])[1].lower()
                if ext not in (".png", ".jpg", ".jpeg", ".pdf"):
                    warnings.append(f"cell {_ci}: image {url} has an unsupported format ({ext or 'none'})")
                    return None
                data = image_loader(url) if image_loader else None
                if data is None:
                    warnings.append(f"cell {_ci}: image {url} not found")
                    return None
                safe = re.sub(r"[^A-Za-z0-9_.-]", "_", posixpath.basename(url))
                return add_asset(f"cell{_ci}_md_{safe}", data)

            chunks.append(markdown_to_latex(_text(cell.get("source")), kind, resolver, engine, sections))
        elif ctype == "raw":
            meta = cell.get("metadata") or {}
            fmt = (meta.get("raw_mimetype") or meta.get("format") or "").lower()
            if fmt in ("text/latex", "latex", "tex"):
                chunks.append(_text(cell.get("source")) + "\n")
        elif ctype == "code":
            src = _text(cell.get("source"))
            ec = cell.get("execution_count")
            if include_code and src.strip() and not (tags & {"remove-input", "hide-input"}):
                prompt = f"In [{ec if ec is not None else ' '}]:"
                chunks.append(f"\\nbprompt{{{latex_escape(prompt)}}}\n")
                chunks.append(code_block(src, language, engine=engine, highlight=syntax_highlighting))
            if include_output and not (tags & {"remove-output", "hide-output"}):
                for oi, out in enumerate(cell.get("outputs") or []):
                    chunks.append(
                        _render_output(out, ci, oi, add_asset, kind, engine, warnings, max_table_rows, wrap)
                    )
    body = "".join(c for c in chunks if c)

    if kind == "beamer":
        body = _beamerize(body)
    pre = preamble(template, engine, title=latex_escape(title) if title else None,
                   author=latex_escape(author) if author else (None if title is None else ""),
                   paper_size=paper_size, for_notebook=True)
    head = ""
    if title:
        head = "\\begin{frame}\n\\titlepage\n\\end{frame}\n\n" if kind == "beamer" else "\\maketitle\n\n"
    tex = pre + "\n\\begin{document}\n\n" + head + body.rstrip() + "\n\n\\end{document}\n"
    return {"tex": tex, "assets": assets, "sections": sections, "warnings": warnings, "title": title}


def _render_output(
    out: dict,
    ci: int,
    oi: int,
    add_asset: Callable[[str, bytes], str],
    kind: str,
    engine: str,
    warnings: list[str],
    max_rows: int,
    wrap: int = 84,
) -> str:
    otype = out.get("output_type")
    if otype == "stream":
        env = "nberroroutput" if out.get("name") == "stderr" else "nboutput"
        return output_block(_text(out.get("text")), env, wrap)
    if otype == "error":
        tb = "\n".join(out.get("traceback") or []) or f"{out.get('ename')}: {out.get('evalue')}"
        return output_block(tb, "nberroroutput", wrap)
    if otype not in ("execute_result", "display_data"):
        return ""
    data = out.get("data") or {}
    height = "0.7\\textheight" if kind == "beamer" else "0.5\\textheight"
    for mime in ("application/pdf", "image/png", "image/jpeg"):
        if mime in data:
            raw = base64.b64decode(_text(data[mime]))
            rel = add_asset(f"cell{ci}_output{oi}.{_IMAGE_EXT[mime]}", raw)
            return (
                "\\begin{center}\n"
                f"\\includegraphics[width=0.8\\linewidth,height={height},keepaspectratio]{{{rel}}}\n"
                "\\end{center}\n"
            )
    if "text/latex" in data:
        return _text(data["text/latex"]).strip() + "\n\n"
    if "text/html" in data and "<table" in _text(data["text/html"]).lower():
        table = html_table_to_latex(_text(data["text/html"]), max_rows=max_rows)
        if table:
            return table
    if "text/markdown" in data:
        return markdown_to_latex(_text(data["text/markdown"]), kind, None, engine)
    if "image/svg+xml" in data and "text/plain" not in data:
        warnings.append(f"cell {ci}: SVG output skipped (no PNG version)")
        return "\\textit{[SVG output omitted]}\n\n"
    if "text/plain" in data:
        return output_block(_text(data["text/plain"]), "nboutput", wrap)
    if data:
        warnings.append(f"cell {ci}: output types {sorted(data)} not rendered")
    return ""


def _beamerize(body: str) -> str:
    """Group content into frames at level-1/2 headings."""
    parts = body.split(_FRAME_MARK)
    # parts: [pre, title1, content1, title2, content2, ...]
    frames: list[str] = []

    def frame(title: str | None, content: str) -> None:
        sec = ""
        m = re.match(r"\s*(\\(?:sub)?section\{.*?\}\n)", content, re.S)
        if m:
            sec, content = m.group(1), content[m.end():]
        if not content.strip() and title is not None:
            frames.append(sec)
            if sec.startswith("\\section"):
                frames.append(f"\\begin{{frame}}\n\\centering\\Large {title}\n\\end{{frame}}\n")
            return
        if not content.strip():
            frames.append(sec)
            return
        head = f"{{{title}}}" if title is not None else ""
        frames.append(sec + f"\\begin{{frame}}[fragile,allowframebreaks]{head}\n{content.strip()}\n\\end{{frame}}\n")

    frame(None, parts[0])
    for i in range(1, len(parts) - 1, 2):
        frame(parts[i], parts[i + 1])
    return "\n".join(f for f in frames if f)


# ---------------------------------------------------------------------------
# Compilation
# ---------------------------------------------------------------------------


def available_engines() -> list[str]:
    return [e for e in ENGINES if shutil.which(e)]


def find_engine(engine: str = "auto") -> str:
    engine = (engine or "auto").lower()
    if engine == "auto":
        found = available_engines()
        if not found:
            raise LatexError(
                "No LaTeX engine found. Install tectonic (single binary, fetches packages on demand) "
                "or TeX Live (xelatex/pdflatex) and make sure it is on PATH. "
                "See references/latex-pdf-extension.md#installing-an-engine."
            )
        return found[0]
    if engine not in ENGINES:
        raise LatexError(f"engine must be auto or one of {', '.join(ENGINES)}")
    if not shutil.which(engine):
        raise LatexError(f"LaTeX engine {engine!r} is not installed (available: {', '.join(available_engines()) or 'none'})")
    return engine


def preamble_engine(engine: str = "auto") -> str:
    """Engine whose preamble conventions to use, without requiring it to be installed."""
    if engine and engine != "auto":
        if engine not in ENGINES:
            raise LatexError(f"engine must be auto or one of {', '.join(ENGINES)}")
        return engine
    found = available_engines()
    return found[0] if found else "xelatex"


_TECTONIC_V2: bool | None = None


def _tectonic_v2() -> bool:
    global _TECTONIC_V2
    if _TECTONIC_V2 is None:
        try:
            r = subprocess.run(["tectonic", "-X", "compile", "--help"], capture_output=True, timeout=30)
            _TECTONIC_V2 = r.returncode == 0
        except Exception:
            _TECTONIC_V2 = False
    return _TECTONIC_V2


_MISSING_CHAR_RE = re.compile(r"Missing character: There is no (.*?) in font ([^!;]+)")


def _note_missing_char(line: str, missing_chars: dict[str, set[str]]) -> bool:
    """Record a "Missing character" diagnostic (log file or tectonic's stdout form).

    The glyph itself is often mangled in the log, so prefer the ``(U+XXXX)`` code.
    """
    mc = _MISSING_CHAR_RE.search(line)
    if not mc:
        return False
    raw, font = mc.group(1), mc.group(2).strip()
    font = re.sub(r"^\[([^\]]+)\].*$", r"\1", font)
    code = re.search(r"U\+([0-9A-Fa-f]{4,6})", raw)
    ch = chr(int(code.group(1), 16)) if code else raw.split(" ")[0]
    missing_chars.setdefault(font, set()).add(ch)
    return True


def parse_log(log: str, extra: str = "") -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    missing: list[str] = []
    missing_chars: dict[str, set[str]] = {}
    lines = log.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(?:\./)?([^:\s]+\.(?:tex|sty|cls)):(\d+): (.*)", line)
        if line.startswith("! ") or m:
            msg = m.group(3) if m else line[2:]
            lineno = int(m.group(2)) if m else None
            if lineno is None:
                for nxt in lines[i + 1:i + 12]:
                    lm = re.match(r"^l\.(\d+)", nxt)
                    if lm:
                        lineno = int(lm.group(1))
                        break
            entry = {"message": msg.strip(), "line": lineno}
            if entry not in errors:
                errors.append(entry)
        pm = re.search(r"File `([^']+\.(?:sty|cls))' not found", line)
        if pm and pm.group(1) not in missing:
            missing.append(pm.group(1))
        if _note_missing_char(line, missing_chars):
            pass
        elif line.startswith(("Overfull", "Underfull")):
            warnings.append(line.strip())
        elif "LaTeX Warning:" in line or re.match(r"^Package \S+ Warning:", line):
            text = line.strip()
            # Warnings may wrap onto the next line.
            if i + 1 < len(lines) and lines[i + 1].startswith("(") and not lines[i + 1].startswith("(./"):
                text += " " + lines[i + 1].strip()
            warnings.append(text)
    for line in extra.splitlines():
        if _note_missing_char(line, missing_chars):
            continue
        m = re.match(r"^error: (?:(\S+?):(\d+): )?(.*)", line.strip())
        if m:
            entry = {"message": m.group(3).strip(), "line": int(m.group(2)) if m.group(2) else None}
            key = entry["message"].rstrip(".")
            if key and not any(e["message"].rstrip(".") == key for e in errors):
                errors.append(entry)
        pm = re.search(r"([\w-]+\.(?:sty|cls))\W+not found", line)
        if pm and pm.group(1) not in missing:
            missing.append(pm.group(1))
    # Tectonic's closing "halted on potentially-recoverable error" only repeats the real error.
    if len(errors) > 1:
        errors = [e for e in errors if not e["message"].startswith("halted on ")] or errors
    for font, chars in missing_chars.items():
        warnings.insert(0, f"Font {font} has no glyph for: {' '.join(sorted(chars))} (characters dropped; choose another font)")
    # Collapse duplicate warnings, keep order.
    seen: set[str] = set()
    uniq = [w for w in warnings if not (w in seen or seen.add(w))]
    return {"errors": errors, "warnings": uniq[:100], "missing_packages": missing}


def pdf_page_count(data: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(data)).pages)


def compile_tex(
    workdir: Path,
    tex_name: str,
    engine: str = "auto",
    runs: int = 2,
    timeout: int = 180,
) -> dict[str, Any]:
    """Compile ``workdir/tex_name``. Returns pdf bytes (or None) plus parsed diagnostics."""
    engine = find_engine(engine)
    tex = workdir / tex_name
    if not tex.is_file():
        raise LatexError(f"{tex_name} not found in the build directory")
    stem = tex.stem
    outdir = tex.parent
    runs = max(1, min(int(runs or 1), 5))
    t0 = time.monotonic()
    out_text = ""
    try:
        if engine == "tectonic":
            if _tectonic_v2():
                cmd = ["tectonic", "-X", "compile", "--keep-logs", "--untrusted", tex.name]
            else:
                cmd = ["tectonic", "--keep-logs", "--untrusted", tex.name]
            r = subprocess.run(cmd, cwd=outdir, capture_output=True, text=True, timeout=timeout)
            out_text = (r.stdout or "") + "\n" + (r.stderr or "")
        else:
            cmd = [engine, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "-no-shell-escape", tex.name]
            for _ in range(runs):
                r = subprocess.run(cmd, cwd=outdir, capture_output=True, text=True, timeout=timeout)
                out_text = (r.stdout or "") + "\n" + (r.stderr or "")
                if r.returncode != 0:
                    break
                log_path = outdir / f"{stem}.log"
                if log_path.exists() and "Rerun to get" not in log_path.read_text(errors="replace"):
                    if _ > 0:
                        break
    except subprocess.TimeoutExpired:
        return {
            "success": False, "engine": engine, "pdf": None, "pages": 0,
            "errors": [{"message": f"Compilation timed out after {timeout}s", "line": None}],
            "warnings": [], "missing_packages": [], "compile_time_ms": int((time.monotonic() - t0) * 1000),
            "log_tail": "",
        }
    elapsed = int((time.monotonic() - t0) * 1000)
    log_path = outdir / f"{stem}.log"
    log = log_path.read_text(errors="replace") if log_path.exists() else ""
    parsed = parse_log(log, out_text)
    pdf_path = outdir / f"{stem}.pdf"
    pdf = pdf_path.read_bytes() if pdf_path.exists() else None
    success = pdf is not None and r.returncode == 0
    pages = 0
    if pdf:
        try:
            pages = pdf_page_count(pdf)
        except Exception:
            pages = 0
    if not success and not parsed["errors"]:
        tail = [ln for ln in out_text.strip().splitlines() if ln.strip()][-5:]
        parsed["errors"].append({"message": " | ".join(tail) or "compilation failed", "line": None})
    return {
        "success": success,
        "engine": engine,
        "pdf": pdf if success else None,
        "pages": pages,
        "errors": parsed["errors"],
        "warnings": parsed["warnings"],
        "missing_packages": parsed["missing_packages"],
        "compile_time_ms": elapsed,
        "log": log,
        "log_tail": "" if success else "\n".join((log or out_text).strip().splitlines()[-40:]),
        "aux_files": {p.name: p.read_bytes() for p in outdir.iterdir() if p.is_file() and p.stem == stem and p.suffix in (".log", ".aux", ".toc", ".out", ".nav", ".snm", ".bbl", ".blg")},
    }


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

COMMAND_PACKAGES = {
    "includegraphics": "graphicx", "graphicspath": "graphicx", "resizebox": "graphicx", "scalebox": "graphicx",
    "rotatebox": "graphicx",
    "toprule": "booktabs", "midrule": "booktabs", "bottomrule": "booktabs", "cmidrule": "booktabs",
    "href": "hyperref", "url": "hyperref", "hypersetup": "hyperref", "autoref": "hyperref",
    "lstinline": "listings", "lstset": "listings", "lstdefinestyle": "listings", "lstinputlisting": "listings",
    "textcolor": "xcolor", "definecolor": "xcolor", "colorbox": "xcolor", "color": "xcolor", "fcolorbox": "xcolor",
    "text": "amsmath", "DeclareMathOperator": "amsmath", "eqref": "amsmath", "dfrac": "amsmath", "tfrac": "amsmath",
    "mathbb": "amssymb", "mathfrak": "amssymb", "checkmark": "amssymb", "varnothing": "amssymb",
    "SI": "siunitx", "si": "siunitx", "num": "siunitx", "qty": "siunitx", "unit": "siunitx",
    "tikz": "tikz", "usetikzlibrary": "tikz",
    "fancyhead": "fancyhdr", "fancyfoot": "fancyhdr", "fancyhf": "fancyhdr",
    "sout": "ulem", "uline": "ulem",
    "multirow": "multirow", "rowcolor": "colortbl", "cellcolor": "colortbl",
    "geometry": "geometry", "setmainfont": "fontspec", "setsansfont": "fontspec", "setmonofont": "fontspec",
    "fontspec": "fontspec", "lipsum": "lipsum", "FloatBarrier": "placeins", "hl": "soul",
    "subcaption": "subcaption", "captionsetup": "caption", "cref": "cleveref", "Cref": "cleveref",
    "citep": "natbib", "citet": "natbib", "mintinline": "minted", "inputminted": "minted",
    "tcbset": "tcolorbox", "newtcolorbox": "tcolorbox", "allsectionsfont": "sectsty", "titleformat": "titlesec",
}
ENV_PACKAGES = {
    "lstlisting": "listings", "align": "amsmath", "align*": "amsmath", "gather": "amsmath", "gather*": "amsmath",
    "multline": "amsmath", "multline*": "amsmath", "equation*": "amsmath", "split": "amsmath", "cases": "amsmath",
    "pmatrix": "amsmath", "bmatrix": "amsmath", "vmatrix": "amsmath", "matrix": "amsmath", "aligned": "amsmath",
    "tikzpicture": "tikz", "minted": "minted", "longtable": "longtable", "tabularx": "tabularx",
    "subfigure": "subcaption", "tcolorbox": "tcolorbox", "Verbatim": "fancyvrb", "axis": "pgfplots",
    "multicols": "multicol", "algorithmic": "algorithmic", "algorithm": "algorithm",
}
CLASS_PROVIDES = {
    "beamer": {"graphicx", "xcolor", "hyperref", "amsmath", "amssymb", "amsthm", "pgf", "geometry"},
    "acmart": {"graphicx", "xcolor", "hyperref", "amsmath", "amssymb", "booktabs", "natbib", "geometry", "caption"},
    "moderncv": {"graphicx", "xcolor", "hyperref", "url", "fontawesome5"},
    "IEEEtran": set(),
}
PACKAGE_PROVIDES = {
    "tikz": {"xcolor", "pgf", "graphicx"}, "pgfplots": {"tikz", "xcolor", "pgf", "graphicx"},
    "amssymb": {"amsfonts"}, "mathtools": {"amsmath"}, "minted": {"fancyvrb", "xcolor"},
    "tcolorbox": {"xcolor", "tikz", "pgf"}, "colortbl": {"color"}, "url": set(), "unicode-math": {"fontspec"},
    "siunitx": set(), "physics": {"amsmath"},
}
VERBATIM_ENVS = ("verbatim", "verbatim*", "lstlisting", "minted", "Verbatim", "comment", "filecontents")


def _strip_comments_and_verbatim(source: str) -> list[str]:
    """Lines with comments removed and verbatim content blanked (line count preserved)."""
    out: list[str] = []
    in_verb: str | None = None
    for line in source.split("\n"):
        if in_verb:
            end = f"\\end{{{in_verb}}}"
            if end in line:
                out.append(line[line.index(end):])
                in_verb = None
            else:
                out.append("")
            continue
        clean = re.sub(r"(?<!\\)%.*", "", line)
        clean = re.sub(r"\\verb\*?(.)(.*?)\1", "", clean)
        clean = re.sub(r"\\lstinline(\[[^\]]*\])?(.)(.*?)\2", "", clean) if "\\lstinline{" not in clean else clean
        for env in VERBATIM_ENVS:
            begin = f"\\begin{{{env}}}"
            if begin in clean and f"\\end{{{env}}}" not in clean[clean.index(begin):]:
                in_verb = env
                clean = clean[: clean.index(begin) + len(begin)]
                break
        out.append(clean)
    return out


def validate_latex(source: str) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    lines = _strip_comments_and_verbatim(source)
    text = "\n".join(lines)

    # Braces
    stack: list[int] = []
    for ln, line in enumerate(lines, 1):
        i = 0
        while i < len(line):
            ch = line[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "{":
                stack.append(ln)
            elif ch == "}":
                if stack:
                    stack.pop()
                else:
                    errors.append({"line": ln, "message": "Unmatched closing brace '}'"})
            i += 1
    for ln in stack[:10]:
        errors.append({"line": ln, "message": "Unclosed brace '{'"})

    # Environments
    env_stack: list[tuple[str, int]] = []
    for ln, line in enumerate(lines, 1):
        for m in re.finditer(r"\\(begin|end)\s*\{([^}]+)\}", line):
            kind, name = m.group(1), m.group(2).strip()
            if kind == "begin":
                env_stack.append((name, ln))
            elif env_stack and env_stack[-1][0] == name:
                env_stack.pop()
            elif any(n == name for n, _ in env_stack):
                while env_stack and env_stack[-1][0] != name:
                    n, l0 = env_stack.pop()
                    errors.append({"line": l0, "message": f"\\begin{{{n}}} is never closed (closed by \\end{{{name}}} at line {ln})"})
                env_stack.pop()
            else:
                errors.append({"line": ln, "message": f"\\end{{{name}}} without matching \\begin{{{name}}}"})
    for name, ln in env_stack:
        errors.append({"line": ln, "message": f"\\begin{{{name}}} is never closed"})

    # Document structure
    dc = re.search(r"\\documentclass\s*(\[[^\]]*\])?\s*\{([^}]+)\}", text)
    doc_class = dc.group(2).strip() if dc else None
    if doc_class:
        if "\\begin{document}" not in text:
            errors.append({"line": None, "message": "Missing \\begin{document}"})
        if "\\end{document}" not in text:
            errors.append({"line": None, "message": "Missing \\end{document}"})
    else:
        warnings.append("No \\documentclass: treated as a fragment to \\input into another document")

    # Packages
    loaded: set[str] = set()
    for m in re.finditer(r"\\(?:usepackage|RequirePackage)\s*(\[[^\]]*\])?\s*\{([^}]+)\}", text):
        for p in m.group(2).split(","):
            loaded.add(p.strip())
    provided = set(loaded) | CLASS_PROVIDES.get(doc_class or "", set())
    changed = True
    while changed:
        changed = False
        for p in list(provided):
            extra = PACKAGE_PROVIDES.get(p, set()) - provided
            if extra:
                provided |= extra
                changed = True
    if "color" in provided:
        provided.add("xcolor-basic")
    missing: dict[str, int] = {}
    for ln, line in enumerate(lines, 1):
        for m in re.finditer(r"\\([A-Za-z]+)", line):
            cmd = m.group(1)
            if cmd in ("begin", "end"):
                continue
            pkg = COMMAND_PACKAGES.get(cmd)
            if pkg == "xcolor" and cmd == "color" and "color" in provided:
                continue
            if cmd == "url" and "url" in provided:
                continue
            if cmd == "text" and doc_class == "beamer":
                continue
            if pkg and pkg not in provided:
                missing.setdefault(pkg, ln)
        for m in re.finditer(r"\\begin\s*\{([^}]+)\}", line):
            pkg = ENV_PACKAGES.get(m.group(1).strip())
            if pkg and pkg not in provided:
                missing.setdefault(pkg, ln)
    if "pagestyle{fancy}" in text.replace(" ", "") and "fancyhdr" not in provided:
        missing.setdefault("fancyhdr", 0)
    if "fontspec" in loaded:
        warnings.append("fontspec needs xelatex, lualatex or tectonic (not pdflatex)")

    # Labels and references
    labels: dict[str, int] = {}
    for ln, line in enumerate(lines, 1):
        for m in re.finditer(r"\\label\s*\{([^}]+)\}", line):
            name = m.group(1)
            if name in labels:
                warnings.append(f"Duplicate \\label{{{name}}} at lines {labels[name]} and {ln}")
            else:
                labels[name] = ln
    for ln, line in enumerate(lines, 1):
        for m in re.finditer(r"\\(?:ref|eqref|autoref|pageref|cref|Cref|nameref)\s*\{([^}]+)\}", line):
            for name in m.group(1).split(","):
                if name.strip() not in labels:
                    warnings.append(f"Line {ln}: reference to undefined label '{name.strip()}'")
    for pkg, ln in missing.items():
        errors.append({"line": ln or None, "message": f"Package '{pkg}' is used but not loaded (add \\usepackage{{{pkg}}})"})
    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "missing_packages": sorted(missing),
        "document_class": doc_class,
        "packages": sorted(loaded),
        "labels": sorted(labels),
    }


# ---------------------------------------------------------------------------
# Editing
# ---------------------------------------------------------------------------


def _line_range(spec: Any, n: int) -> tuple[int, int]:
    if isinstance(spec, (list, tuple)) and len(spec) == 2:
        a, b = int(spec[0]), int(spec[1])
    elif isinstance(spec, int):
        a = b = spec
    elif isinstance(spec, str) and re.fullmatch(r"\s*\d+\s*(-\s*\d+\s*)?", spec):
        parts = [int(p) for p in spec.split("-")]
        a, b = parts[0], parts[-1]
    else:
        raise LatexError("delete_lines must be a line number, 'start-end' or [start, end]")
    if not (1 <= a <= b <= n):
        raise LatexError(f"delete_lines {a}-{b} is outside the file (1-{n})")
    return a, b


def edit(
    source: str,
    find: str | None = None,
    replace: str | None = None,
    regex: bool = False,
    count: int = 0,
    insert_at_line: int | None = None,
    insert_text: str | None = None,
    delete_lines: Any = None,
) -> tuple[str, dict[str, Any]]:
    if find is None and insert_text is None and delete_lines is None:
        raise LatexError("Nothing to do: give find/replace, insert_text (with insert_at_line) or delete_lines")
    new = source
    replacements = 0
    if find is not None:
        if replace is None:
            raise LatexError("replace is required with find")
        if regex:
            try:
                pattern = re.compile(find, re.M)
            except re.error as e:
                raise LatexError(f"Invalid regex: {e}") from e
            new, replacements = pattern.subn(replace, new, count=max(0, count))
        else:
            replacements = new.count(find) if count <= 0 else min(new.count(find), count)
            new = new.replace(find, replace, count if count > 0 else -1)
        if replacements == 0:
            raise LatexError(f"Text to find was not found: {find[:80]!r}")
    if delete_lines is not None:
        lines = new.split("\n")
        a, b = _line_range(delete_lines, len(lines))
        del lines[a - 1:b]
        new = "\n".join(lines)
    if insert_text is not None:
        lines = new.split("\n")
        at = insert_at_line if insert_at_line is not None else len(lines) + 1
        if not (1 <= at <= len(lines) + 1):
            raise LatexError(f"insert_at_line must be between 1 and {len(lines) + 1}")
        lines[at - 1:at - 1] = insert_text.rstrip("\n").split("\n")
        new = "\n".join(lines)
    old_lines, new_lines = source.split("\n"), new.split("\n")
    changed = 0
    first_changed = None
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False).get_opcodes():
        if tag != "equal":
            changed += max(i2 - i1, j2 - j1)
            if first_changed is None:
                first_changed = j1
    first_changed = first_changed or 0
    lo, hi = max(0, first_changed - 3), min(len(new_lines), first_changed + 5)
    preview = "\n".join(f"{k + 1:>5}: {new_lines[k]}" for k in range(lo, hi))
    return new, {"replacements": replacements, "lines_modified": changed, "preview": preview, "lines": len(new_lines)}


def create(
    template: str = "article",
    title: str | None = None,
    author: str | None = None,
    packages: list[str] | None = None,
    engine: str = "xelatex",
    paper_size: str = "a4",
) -> str:
    spec = _check_template(template)
    kind = spec["kind"]
    t = latex_escape(title) if title else ("Title" if kind != "cv" else None)
    a = latex_escape(author) if author else ("Author" if kind != "cv" else None)
    pre = preamble(template, engine, packages, title=t if kind != "cv" else title, author=a if kind != "cv" else author, paper_size=paper_size)
    if kind == "beamer":
        body = (
            "\\begin{frame}\n\\titlepage\n\\end{frame}\n\n"
            "\\section{Introduction}\n\\begin{frame}{Introduction}\n\\begin{itemize}\n  \\item First point\n\\end{itemize}\n\\end{frame}\n"
        )
    elif kind == "cv":
        body = "\\makecvtitle\n\n\\section{Experience}\n\\cventry{2024--now}{Role}{Company}{City}{}{Description}\n"
    elif kind == "report":
        body = "\\maketitle\n\\tableofcontents\n\n\\chapter{Introduction}\n% Your content here\n"
    elif spec.get("minimal"):
        body = ("\\maketitle\n\n" if title else "") + "% Your content here\n"
    else:
        body = "\\maketitle\n\n\\section{Introduction}\n% Your content here\n"
    return pre + "\n\\begin{document}\n\n" + body + "\n\\end{document}\n"


_POSITIONS = {"here": "h", "top": "t", "bottom": "b", "page": "p", "force": "H", "auto": "htbp"}


def _position(position: str) -> str:
    p = _POSITIONS.get((position or "here").lower(), position)
    if not re.fullmatch(r"!?[htbpH]+", p or ""):
        raise LatexError("position must be here, top, bottom, page, force, auto or a placement like 'htbp'")
    return p


def figure_block(
    image_path: str,
    caption: str | None = None,
    label: str | None = None,
    width: str = "0.8\\textwidth",
    position: str = "here",
) -> str:
    out = [f"\\begin{{figure}}[{_position(position)}]", "\\centering", f"\\includegraphics[width={width}]{{{image_path}}}"]
    if caption:
        out.append(f"\\caption{{{latex_escape(caption)}}}")
    if label:
        out.append(f"\\label{{{label}}}")
    out.append("\\end{figure}")
    return "\n".join(out)


def table_block(
    data: list[list[Any]],
    caption: str | None = None,
    label: str | None = None,
    header_row: bool = True,
    align: str | None = None,
    position: str = "here",
) -> str:
    if not data or not all(isinstance(r, (list, tuple)) for r in data):
        raise LatexError("data must be a non-empty 2D array (list of rows)")
    out = [f"\\begin{{table}}[{_position(position)}]", "\\centering"]
    if caption:
        out.append(f"\\caption{{{latex_escape(caption)}}}")
    if label:
        out.append(f"\\label{{{label}}}")
    out.append(tabular([list(r) for r in data], header_rows=1 if header_row else 0, align=align))
    out.append("\\end{table}")
    return "\n".join(out)


def document_class(source: str) -> str | None:
    m = re.search(r"^[^%\n]*\\documentclass\s*(\[[^\]]*\])?\s*\{([^}]+)\}", source, re.M)
    return m.group(2).strip() if m else None


def insert_block(
    source: str,
    block: str,
    at_line: int | None = None,
    after_marker: str | None = None,
    frame_title: str | None = None,
) -> tuple[str, int]:
    """Insert ``block``; default before ``\\end{document}``. Returns (source, first line)."""
    lines = source.split("\n")
    if at_line is not None:
        if not (1 <= at_line <= len(lines) + 1):
            raise LatexError(f"at_line must be between 1 and {len(lines) + 1}")
        idx = at_line - 1
    elif after_marker:
        hits = [i for i, ln in enumerate(lines) if after_marker in ln]
        if not hits:
            raise LatexError(f"Marker not found: {after_marker!r}")
        idx = hits[0] + 1
    else:
        hits = [i for i, ln in enumerate(lines) if re.match(r"\s*\\end\{document\}", ln)]
        idx = hits[-1] if hits else len(lines)
        if document_class(source) == "beamer":
            title = f"{{{latex_escape(frame_title)}}}" if frame_title else ""
            block = f"\\begin{{frame}}{title}\n{block}\n\\end{{frame}}"
    new_lines = block.rstrip("\n").split("\n")
    pad = [""] if idx > 0 and lines[idx - 1].strip() else []
    lines[idx:idx] = pad + new_lines + [""]
    return "\n".join(lines), idx + len(pad) + 1


# ---------------------------------------------------------------------------
# Design templates
# ---------------------------------------------------------------------------

_DESIGN_BLOCK = re.compile(r"% jupyter-mcp-extras:design \S+ begin\n.*?% jupyter-mcp-extras:design end\n", re.S)


def list_design_templates() -> dict[str, Any]:
    return {
        "templates": DESIGN_TEMPLATES,
        "document_templates": template_names(),
        "count": len(DESIGN_TEMPLATES),
    }


def _hex(value: str) -> str:
    v = value.strip().lstrip("#")
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", v):
        raise LatexError(f"Colour {value!r} must be a 6-digit hex value like 1E3C72")
    return v.upper()


def _has_package(source: str, pkg: str) -> bool:
    return bool(re.search(r"^[^%\n]*\\usepackage\s*(\[[^\]]*\])?\s*\{[^}]*\b" + re.escape(pkg) + r"\b[^}]*\}", source, re.M))


def _insert_design(source: str, name: str, options: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if name not in DESIGN_TEMPLATES:
        raise LatexError(f"Unknown design template {name!r}. Available: {', '.join(DESIGN_TEMPLATES)}")
    if "\\begin{document}" not in source:
        raise LatexError("The document has no \\begin{document}")
    tpl = DESIGN_TEMPLATES[name]
    source = _DESIGN_BLOCK.sub("", source)
    cls = document_class(source)
    notes: list[str] = []
    snippet: list[str] = []
    colors = dict(tpl.get("colors") or {}) if isinstance(tpl.get("colors"), dict) else {}
    for k, v in (options.get("colors") or {}).items():
        colors[k] = v
    colors = {k: _hex(v) for k, v in colors.items()}

    def need(pkg: str, opt: str = "") -> None:
        if not _has_package(source, pkg) and not (cls == "beamer" and pkg in ("xcolor", "hyperref")):
            snippet.append(f"\\usepackage{opt}{{{pkg}}}")

    if name == "beamer-semantic":
        if cls != "beamer":
            raise LatexError("beamer-semantic needs a beamer document (\\documentclass{beamer})")
        m = re.search(r"\\documentclass\s*(\[([^\]]*)\])?\s*\{beamer\}", source)
        opts = [o.strip() for o in (m.group(2) or "").split(",") if o.strip()] if m else []
        opts = [o for o in opts if not re.fullmatch(r"\d+pt", o) and not o.startswith("aspectratio")]
        opts = ["aspectratio=169", "10pt"] + opts
        source = source[: m.start()] + f"\\documentclass[{','.join(opts)}]{{beamer}}" + source[m.end():]
        snippet += [f"\\definecolor{{{k}}}{{HTML}}{{{v}}}" for k, v in colors.items()]
        snippet += [
            "\\providecommand{\\pos}[1]{\\textcolor{positive}{#1}}",
            "\\providecommand{\\con}[1]{\\textcolor{negative}{#1}}",
            "\\providecommand{\\HL}[1]{\\textcolor{emphasis}{#1}}",
            "\\setbeamercolor{structure}{fg=positive}",
            "\\setbeamercolor{alerted text}{fg=negative}",
            "\\setbeamertemplate{navigation symbols}{}",
        ]
        notes.append("Set 16:9 and 10pt on \\documentclass")
    elif name in ("ieee-paper", "acm-paper"):
        m = re.search(r"\\documentclass\s*(\[[^\]]*\])?\s*\{[^}]+\}", source)
        if not m:
            raise LatexError("No \\documentclass to replace")
        if cls == "beamer":
            raise LatexError(f"{name} cannot be applied to a beamer presentation")
        line = f"\\documentclass[{','.join(tpl['class_options'])}]{{{tpl['documentclass']}}}"
        source = source[: m.start()] + line + source[m.end():]
        cls = tpl["documentclass"]
        for pkg in tpl["packages"]:
            if not (cls == "acmart" and pkg in CLASS_PROVIDES["acmart"]):
                need(pkg)
        if cls == "acmart":
            source = re.sub(r"^\s*\\usepackage\s*(\[[^\]]*\])?\s*\{(amssymb|amsfonts)\}\s*\n", "", source, flags=re.M)
        source = re.sub(r"^\s*\\usepackage\s*(\[[^\]]*\])?\s*\{geometry\}\s*\n", "", source, flags=re.M)
        notes.append(f"Replaced \\documentclass with {tpl['documentclass']}; removed geometry (the class sets margins)")
    elif name == "technical-report":
        if cls == "beamer":
            raise LatexError("technical-report cannot be applied to a beamer presentation")
        need("xcolor")
        need("fancyhdr")
        need("sectsty")
        snippet += [f"\\definecolor{{{k}}}{{HTML}}{{{v}}}" for k, v in colors.items()]
        header = latex_escape(options.get("header_text") or "Technical Report")
        snippet += [
            "\\pagestyle{fancy}",
            "\\fancyhf{}",
            f"\\fancyhead[L]{{\\small\\color{{secondary}}{header}}}",
            "\\fancyhead[R]{\\small\\color{secondary}\\leftmark}",
            "\\fancyfoot[C]{\\thepage}",
            "\\renewcommand{\\headrulewidth}{0.4pt}",
            "\\allsectionsfont{\\color{primary}}",
        ]
        if _has_package(source, "hyperref"):
            snippet.append("\\hypersetup{colorlinks=true,linkcolor=primary,urlcolor=primary,citecolor=primary}")
    elif name == "moderncv":
        if cls != "moderncv":
            raise LatexError("moderncv applies only to moderncv documents; create one with latex_create(template='moderncv')")
        style = options.get("style") or "banking"
        color = options.get("color") or "blue"
        if style not in tpl["styles"] or color not in tpl["colors"]:
            raise LatexError(f"style must be one of {tpl['styles']} and color one of {tpl['colors']}")
        source = re.sub(r"\\moderncvstyle\{[^}]*\}", f"\\\\moderncvstyle{{{style}}}", source)
        source = re.sub(r"\\moderncvcolor\{[^}]*\}", f"\\\\moderncvcolor{{{color}}}", source)
        notes.append(f"style={style}, color={color}")
    if snippet:
        block = f"% jupyter-mcp-extras:design {name} begin\n" + "\n".join(snippet) + "\n% jupyter-mcp-extras:design end\n"
        idx = source.index("\\begin{document}")
        source = source[:idx] + block + source[idx:]
    return source, {"colors_applied": colors, "notes": notes, "rules": tpl.get("rules", []), "description": tpl["description"]}


def apply_design_template(source: str, template: str, options: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    return _insert_design(source, template, options or {})


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def parse_pages(pages: Any, total: int) -> list[int]:
    """1-indexed page numbers from a list or a spec like "1-3,7,-1" (-1 = last)."""
    result: list[int] = []

    def add(p: int) -> None:
        if p < 0:
            p = total + 1 + p
        if not (1 <= p <= total):
            raise LatexError(f"Page {p} is outside the document (1-{total})")
        result.append(p)

    if isinstance(pages, int):
        add(pages)
    elif isinstance(pages, (list, tuple)):
        for p in pages:
            if isinstance(p, str):
                result.extend(parse_pages(p, total))
            else:
                add(int(p))
    elif isinstance(pages, str):
        for part in [x.strip() for x in pages.split(",") if x.strip()]:
            m = re.fullmatch(r"(-?\d+)?\s*-\s*(-?\d+)?", part) if not re.fullmatch(r"-\d+", part) else None
            if m and (m.group(1) or m.group(2)):
                a = int(m.group(1)) if m.group(1) else 1
                b = int(m.group(2)) if m.group(2) else total
                if a < 0:
                    a = total + 1 + a
                if b < 0:
                    b = total + 1 + b
                if a > b:
                    raise LatexError(f"Invalid page range {part!r}")
                for p in range(a, b + 1):
                    add(p)
            elif re.fullmatch(r"-?\d+", part):
                add(int(part))
            else:
                raise LatexError(f"Invalid page spec {part!r}")
    else:
        raise LatexError("pages must be a list of page numbers or a string like '1-3,7'")
    if not result:
        raise LatexError("No pages selected")
    return result


def pdf_merge(pdfs: list[bytes], bookmarks: list[str] | None = None) -> tuple[bytes, int]:
    from pypdf import PdfReader, PdfWriter

    if len(pdfs) < 1:
        raise LatexError("Give at least one PDF")
    writer = PdfWriter()
    for i, data in enumerate(pdfs):
        reader = PdfReader(io.BytesIO(data))
        start = len(writer.pages)
        writer.append(reader)
        if bookmarks and i < len(bookmarks) and bookmarks[i]:
            writer.add_outline_item(title=bookmarks[i], page_number=start)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue(), len(writer.pages)


def pdf_extract(data: bytes, pages: Any) -> tuple[bytes, list[int]]:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(data))
    selected = parse_pages(pages, len(reader.pages))
    writer = PdfWriter()
    for p in selected:
        writer.add_page(reader.pages[p - 1])
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue(), selected


def _pdf_date(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return value.isoformat()
    except AttributeError:
        return str(value)


def pdf_info(data: bytes) -> dict[str, Any]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    meta = reader.metadata or {}
    keywords = str(meta.get("/Keywords") or "")
    created = modified = None
    try:
        created = _pdf_date(reader.metadata.creation_date) if reader.metadata else None
        modified = _pdf_date(reader.metadata.modification_date) if reader.metadata else None
    except Exception:
        created = str(meta.get("/CreationDate") or "") or None
    return {
        "title": str(meta.get("/Title") or ""),
        "author": str(meta.get("/Author") or ""),
        "subject": str(meta.get("/Subject") or ""),
        "keywords": [k.strip() for k in re.split(r"[,;]", keywords) if k.strip()],
        "creator": str(meta.get("/Creator") or ""),
        "producer": str(meta.get("/Producer") or ""),
        "pages": len(reader.pages),
        "size_kb": round(len(data) / 1024, 1),
        "created": created,
        "modified": modified,
    }


def pdf_set_metadata(
    data: bytes,
    title: str | None = None,
    author: str | None = None,
    subject: str | None = None,
    keywords: list[str] | str | None = None,
) -> bytes:
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader(io.BytesIO(data))
    writer = PdfWriter(clone_from=reader)
    meta: dict[str, str] = {}
    if title is not None:
        meta["/Title"] = title
    if author is not None:
        meta["/Author"] = author
    if subject is not None:
        meta["/Subject"] = subject
    if keywords is not None:
        meta["/Keywords"] = keywords if isinstance(keywords, str) else ", ".join(keywords)
    stamp = time.strftime("D:%Y%m%d%H%M%S+00'00'", time.gmtime())
    meta["/ModDate"] = stamp
    writer.add_metadata(meta)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()
