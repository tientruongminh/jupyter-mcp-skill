# LaTeX & PDF Tools (jupyter-mcp-extras)

13 MCP tools to turn notebooks into LaTeX/PDF, compile and edit `.tex` files, and
merge/split PDFs. Code: `src/jupyter_mcp_extras/latex.py` (pure logic) and
`src/jupyter_mcp_extras/latex_tools.py` (MCP wrappers).

- **No pandoc, no nbconvert.** Markdown is converted with `mistune`; PDFs are handled with `pypdf`.
- **Engines:** `tectonic`, `xelatex`, `lualatex`, `pdflatex`. `engine="auto"` picks the
  first one installed, in that order. Tectonic is recommended: one binary, it downloads
  the packages it needs, and it handles Unicode (Vietnamese) out of the box.
- **Paths** are notebook-server paths (relative to the Jupyter root), the same as the
  other extras tools. They work for both local and remote servers — see
  [Remote servers](#remote-servers).

## Tool overview

| Tool | What it does |
|------|--------------|
| `notebook_to_latex` | Notebook → `.tex` (+ images in `<stem>_files/`) |
| `notebook_to_pdf` | Notebook → PDF in one step |
| `compile_latex` | `.tex` → PDF, with parsed errors/warnings |
| `latex_validate` | Static checks; optional compile check |
| `latex_edit` | Find/replace (plain or regex), insert lines, delete lines |
| `latex_create` | New `.tex` from a template |
| `latex_insert_figure` | Insert a `figure` environment |
| `latex_insert_table` | Insert a `table` from a 2-D list |
| `pdf_merge` | Merge PDFs, one bookmark per input |
| `pdf_extract_pages` | Copy pages (`[1,3]` or `"1-3,7,-1"`) into a new PDF |
| `pdf_metadata` | Read, or set, title/author/subject/keywords |
| `list_design_templates` | List design and document templates |
| `apply_design_template` | Apply a design template to a `.tex` file (idempotent) |

User errors (missing file, wrong extension, no engine installed, `find` text not found,
bad page spec, …) are raised as tool errors with a clear message. A failed **compile**
is not an error: it returns `success: false` with the diagnostics.

---

## Notebook conversion

### `notebook_to_latex`

| Parameter | Type | Default | Notes |
|-----------|------|---------|-------|
| `notebook_path` | str | active notebook | `.ipynb` path |
| `output_path` | str | `<notebook>.tex` | must end in `.tex` |
| `template` | str | `"article"` | `article`, `report`, `book`, `beamer`, `minimal`, `ieee-paper`, `acm-paper`, `technical-report`, `beamer-semantic` |
| `include_code` | bool | `true` | code cells as listings |
| `include_output` | bool | `true` | stream / text / images / tables / errors |
| `syntax_highlighting` | bool | `true` | coloured `listings` style |
| `engine` | str | `"auto"` | selects only the preamble style; the engine does not have to be installed |
| `title`, `author` | str | — | defaults: first `# Heading` cell / notebook metadata |
| `paper_size` | str | `"a4"` | `a4`, `letter`, `a5`, `legal` |

Returns:
```json
{
  "success": true,
  "latex_path": "reports/analysis.tex",
  "lines": 312,
  "sections": ["Dữ liệu", "Kết quả"],
  "assets": ["reports/analysis_files/output_3_0.png"],
  "template": "article",
  "warnings": ["cell 7: SVG output skipped (no PNG version)"]
}
```

**Conversion mapping**

| Notebook content | LaTeX |
|------------------|-------|
| `#`…`####` headings | `\section` … `\paragraph` (`\chapter` for report/book; frames for beamer) |
| First cell `# Title` | document title (removed from the body) |
| bold / italic / code / strike / links | `\textbf` / `\emph` / `\texttt` / `\sout` / `\href` |
| lists, quotes, rules | `itemize` / `enumerate`, `quote`, `\rule` |
| Markdown tables | `tabular` + booktabs (wide tables are scaled to `\linewidth`) |
| `$…$`, `$$…$$`, `\begin{equation}` | kept verbatim |
| Markdown images / attachments | `\includegraphics` (local and attachment images are copied into `<stem>_files/`) |
| code cells | `lstlisting` with an `In [n]:` prompt |
| stream / `text/plain` | wrapped verbatim block; ANSI colours are stripped |
| `image/png`, `image/jpeg` | written to `<stem>_files/`, then `\includegraphics` |
| `text/html` DataFrame | booktabs table (first 50 rows) |
| errors | red block with the traceback, ANSI stripped |
| `text/latex` | inserted as-is |
| SVG-only output | skipped, with a warning |

Cell tags `remove-cell`, `remove-input` and `remove-output` are respected.

### `notebook_to_pdf`

This tool takes the same parameters as `notebook_to_latex`. There are three differences:
- `output_path` defaults to `<notebook>.pdf`.
- It adds `keep_tex` (default `false`), which saves the `.tex` and its assets next to the PDF.
- It adds `timeout` (default 180 s).

The build happens in a temporary directory, and only the PDF is written back.

Success:
```json
{"success": true, "pdf_path": "analysis.pdf", "size_kb": 84.2, "pages": 3,
 "compile_time_ms": 4100, "engine": "tectonic", "warnings": []}
```
On failure, the `.tex` is always saved so you can fix it:
```json
{"success": false, "engine": "tectonic", "tex_path": "analysis.tex",
 "errors": [{"message": "Undefined control sequence.", "line": 57}],
 "missing_packages": [], "warnings": [], "log_tail": "...", "compile_time_ms": 900,
 "hint": "The .tex was saved; fix it with latex_edit and run compile_latex."}
```

---

## Compilation & validation

### `compile_latex`

| Parameter | Default | Notes |
|-----------|---------|-------|
| `tex_path` | — | `.tex` file |
| `output_dir` | dir of the `.tex` | where the PDF goes |
| `engine` | `"auto"` | |
| `clean_aux` | `true` | `false` also copies `.log`/`.aux` back |
| `runs` | `2` | passes for pdflatex/xelatex/lualatex; tectonic reruns by itself |
| `timeout` | `180` | seconds |

The tool copies the whole directory of the `.tex` into a temporary build directory. That includes images, `.bib` files and `\input` files, but not dotfiles, and the copy is capped at 200 MB. It then compiles there and writes back `<stem>.pdf`.

Success: `{success, pdf_path, size_kb, pages, engine, warnings, errors: [], compile_time_ms}`.
Failure: `{success: false, pdf_path: null, engine, errors, warnings, missing_packages, log_tail, compile_time_ms}`.

`errors` items are `{"message", "line"}`. `warnings` include:
- overfull/underfull boxes
- undefined references
- package warnings
- `Font X has no glyph for: ế ớ`, which means the font silently dropped those characters

### `latex_validate`

`latex_validate(tex_path, compile_check=False, engine="auto")` runs these static checks, with line numbers:
- unbalanced braces
- `\begin`/`\end` mismatches
- a missing `\documentclass`, `\begin{document}` or `\end{document}`
- commands or environments used without their package, for example `\includegraphics` without `graphicx`
- duplicate `\label`s
- `\ref`s to unknown labels

```json
{"valid": false,
 "errors": [{"line": 14, "message": "\\begin{itemize} closed by \\end{enumerate}"}],
 "warnings": ["Reference to undefined label 'fig:x' (line 20)"],
 "missing_packages": ["booktabs"], "document_class": "article",
 "packages": ["graphicx", "hyperref"], "labels": ["sec:intro"]}
```
With `compile_check=true`, the file is also compiled in a temporary directory, and nothing is written back.
- The compiler's errors are appended to `errors`, tagged `"source": "compiler"`.
- A `compile` object is added with these keys: `success`, `engine`, `pages`, `errors`, `warnings`, `compile_time_ms`.

---

## Editing

### `latex_edit`
`latex_edit(tex_path, find=None, replace=None, regex=False, count=0, insert_at_line=None, insert_text=None, delete_lines=None)`

The operations run in this order: replace, then delete, then insert.
- **Replace:** `count=0` replaces every match. With `regex=true`, `replace` may use `\1` group references.
- **Delete:** `delete_lines` takes `"12"` or `"12-15"`.
- **Insert:** `insert_at_line` is 1-based and inserts before that line. If it is omitted, the text is appended at the end.

If `find` is not found, the call raises an error.

Returns `{success, tex_path, replacements, lines_modified, lines, preview}`. `preview` shows numbered lines around the change.

The tool also accepts `.sty`, `.cls` and `.bib` files.

### `latex_create`
`latex_create(output_path, template="article", title=None, author=None, packages=None, engine="auto", paper_size="a4", overwrite=False)`

- **Templates:** `article`, `report`, `book`, `beamer` (16:9), `minimal`, `ieee-paper` (IEEEtran), `acm-paper` (acmart), `technical-report`, `beamer-semantic`, `moderncv`.
- **`packages`:** each entry is a package name or a full `\usepackage[...]{...}` line.
- **`overwrite`:** the call fails if the file already exists, unless `overwrite=true`.
- **Returns:** `{success, tex_path, template_used, lines}`.

### `latex_insert_figure`
`latex_insert_figure(tex_path, image_path, caption=None, label=None, width="0.8\\textwidth", position="here", insert_at_line=None, after_marker=None)`

- **`position`:** `here` → `[h]`, `top` → `[t]`, `bottom` → `[b]`, `page` → `[p]`, `force` → `[H]`, `auto` → `[htbp]`.
- **`image_path`:** give it relative to the Jupyter root. The tool rewrites it relative to the `.tex` directory. If the image does not exist, you get a warning.
- **Where the block goes:** by default it is inserted before `\end{document}`. In beamer it is wrapped in a new frame titled with the caption. `insert_at_line` inserts before that line, and `after_marker` places it after the first line that contains that text.
- **Packages:** the preamble is not changed. If `graphicx` is not loaded, `warnings` says so. `force` (`[H]`) needs `\usepackage{float}`.
- **Returns:** `{success, inserted_at_line, latex_code, warnings}`.

### `latex_insert_table`
`latex_insert_table(tex_path, data, caption=None, label=None, header_row=True, align=None, position="here", insert_at_line=None, after_marker=None)`

- **`data`:** a 2-D list. Cells are LaTeX-escaped.
- **`align`:** for example `"lrr"`. The default is `l` for text columns and `r` for numeric ones.
- **Style:** booktabs rules. If `booktabs` is not loaded, `warnings` says so; add it with `latex_edit`. Placement works as in `latex_insert_figure`.
- **Returns:** `{success, inserted_at_line, latex_code, warnings}`.

---

## PDF tools

| Tool | Signature | Returns |
|------|-----------|---------|
| `pdf_merge` | `(pdf_paths, output_path, bookmarks=None)` | `{success, output_path, total_pages, size_kb}`; one outline entry per input (defaults to the file name) |
| `pdf_extract_pages` | `(pdf_path, pages, output_path)` | `{success, output_path, pages_extracted, pages, size_kb}`; `pages` is 1-based: `[1,3]` or `"1-3,7,-1"` (`-1` = last). Order and repeats are kept. |
| `pdf_metadata` | `(pdf_path, title=None, author=None, subject=None, keywords=None)` | `{title, author, subject, keywords, creator, producer, pages, size_kb, created, updated, pdf_path}`. Any non-null field rewrites the file in place. |

---

## Design templates

`list_design_templates()` returns `{templates: {...}, document_templates: [...], count}`.
Each design template lists its colours, packages, rules and notes.

`apply_design_template(tex_path, template, options=None)` takes one of these templates:
`beamer-semantic`, `ieee-paper`, `acm-paper`, `technical-report`, `moderncv`.
- **What it inserts:** a preamble block between `% jupyter-mcp-extras:design` markers. Applying the tool again replaces that block, so it is idempotent.
- **Document class:** `ieee-paper` and `acm-paper` also replace `\documentclass`.
- **Options:**
  - `colors`: `{name: "RRGGBB"}`
  - `header_text`: technical-report only
  - `style` and `color`: moderncv only
- **Returns:** `{success, tex_path, template, changed, colors_applied, rules, notes, description}`.

See [latex-design-guide.md](latex-design-guide.md) for the design rules behind each template.

---

## Preamble per engine

| Engine | Font / encoding setup |
|--------|-----------------------|
| `tectonic`, `xelatex`, `lualatex` | `fontspec`, Latin Modern; `\tracinglostchars=1`, so a missing glyph is reported, not silently dropped |
| `pdflatex` | `inputenc` utf8 + `fontenc` T1 + `lmodern`. Vietnamese needs `vntex`, so prefer a fontspec engine for Vietnamese |

Notebook documents also get:
- `listings` + `xcolor` for code
- `graphicx`, `booktabs`, `hyperref`, `amsmath`
- `geometry` (not for beamer or two-column classes)

**Known limitation:**
- **The problem:** `acm-paper` (acmart) uses Inconsolata for monospace, and Inconsolata has no glyphs for some Vietnamese letters (ế, ớ, …). In code and output blocks those letters disappear. Body text is fine.
- **What you see:** the compile warnings say `Font Inconsolatazi4-Regular.otf has no glyph for: …`.
- **Workaround:** use another template, or after converting, add `\setmonofont{Latin Modern Mono}` with `latex_edit`.

---

## Installing an engine

```bash
# Tectonic (recommended: single binary, fetches packages on demand)
curl --proto '=https' --tlsv1.2 -fsSL https://drop-sh.fullyjustified.net | sh
mv tectonic ~/.local/bin/            # or: brew install tectonic / conda install -c conda-forge tectonic

# Or a TeX Live distribution
sudo apt-get install texlive-xetex texlive-latex-extra texlive-fonts-recommended   # Debian/Ubuntu
brew install --cask mactex-no-gui                                                   # macOS

# Python deps (installed with the extras package)
pip install mistune pypdf
```

- **On first use, tectonic downloads packages.** The first compile of a new template can take about a minute. Later compiles take a few seconds.
- **Where it looks for an engine:** only on the `PATH` of the MCP server process. If your MCP client starts the server with a minimal environment, add the engine's directory (for example `~/.local/bin`) to `PATH` in the server config.
- **If no engine is found:** the tool error says so and names the engines that are available.

---

## Remote servers

The LaTeX engine runs on the machine running the MCP server. It does **not** run on the Jupyter server.

- **Paths:** every path is a Jupyter path. On a remote server, files are read and written through the Jupyter contents API.
- **Compile tools** (`compile_latex`, `latex_validate` with `compile_check`) download the `.tex` directory into a local temporary directory, compile it there, and upload the PDF. Keep large data files out of that directory, because the download is capped at 200 MB.
- **`notebook_to_pdf`** reads the notebook, builds the document locally, and uploads only the PDF. With `keep_tex`, or when the compile fails, it also uploads the `.tex` and the assets.
- **Images:** a Markdown image with a relative path is read from the notebook's directory on the server.

---

## Security

- **Untrusted input:** tectonic runs with `--untrusted`, and the other engines run with `-no-shell-escape`. Notebook text is escaped before it goes into LaTeX.
- **Timeouts:** every compile has a timeout (default 180 s) and runs in a fresh temporary directory, which is deleted afterwards.
- **Paths:** relative paths resolve against the Jupyter root. The local backend also accepts absolute paths, so the tools can read and write anything the MCP server user can.

---

## CLI

`scripts/latex-utils.py` uses the same code, but on local files:

```bash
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
```
- **Output:** JSON.
- **Exit codes:** 0 = ok, 1 = compile or validation failure, 2 = usage or input error.

See [latex-examples.md](latex-examples.md) for end-to-end workflows.
