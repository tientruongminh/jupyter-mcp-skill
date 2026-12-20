# LaTeX & PDF — Worked Examples

Tool calls are shown in Python-like syntax. Arguments are keywords, and paths are Jupyter paths.
`engine` is left at `"auto"`, which picks tectonic → xelatex → lualatex → pdflatex, whichever is installed first.
Tool reference: [latex-pdf-extension.md](latex-pdf-extension.md).

---

## 1. Notebook → PDF in one step

```python
r = notebook_to_pdf(notebook_path="analysis.ipynb", output_path="out/analysis.pdf",
                    template="article", title="Báo cáo phân tích", author="Nhóm dữ liệu")

if r["success"]:
    print(r["pdf_path"], r["pages"], "pages,", r["size_kb"], "KB via", r["engine"])
    for w in r["warnings"]:            # overfull boxes, skipped SVG outputs, missing glyphs …
        print("warning:", w)
else:
    for e in r["errors"]:              # [{"message": ..., "line": ...}]
        print(f"line {e['line']}: {e['message']}")
    print(r["log_tail"])
    # r["tex_path"] was saved: fix it with latex_edit, then compile_latex (example 3)
```

- Code-free report for readers: `include_code=False`.
- Code only, no outputs: `include_output=False`.
- Hide single cells: tag them `remove-cell`, `remove-input` or `remove-output`.
- Keep the `.tex` and images next to the PDF: `keep_tex=True`.

---

## 2. Academic paper: convert, edit, add figure and table, compile

```python
t = notebook_to_latex(notebook_path="data_analysis.ipynb", output_path="paper/paper.tex",
                      template="ieee-paper", title="Forecasting Demand with Gradient Boosting")
# t["assets"] -> ["paper/paper_files/output_4_0.png", ...]; t["sections"] -> headings

# Add packages after \documentclass (regex so any class options match)
latex_edit(tex_path="paper/paper.tex",
           find=r"(\\documentclass(\[[^\]]*\])?\{[^}]*\})",
           replace=r"\1\n\\usepackage{natbib}", regex=True, count=1)

latex_insert_figure(tex_path="paper/paper.tex", image_path="paper/figures/results.png",
                    caption="Model performance over time", label="fig:results",
                    width="\\linewidth", position="top", after_marker="\\section{Results}")

latex_insert_table(tex_path="paper/paper.tex",
                   data=[["Model", "Accuracy", "F1"],
                         ["Baseline", 0.85, 0.83],
                         ["Proposed", 0.92, 0.90]],
                   caption="Model comparison", label="tab:results")   # numbers right-aligned

v = latex_validate(tex_path="paper/paper.tex")
if not v["valid"]:
    print(v["errors"], v["missing_packages"])

pdf = compile_latex(tex_path="paper/paper.tex")    # writes paper/paper.pdf
```

`image_path` is relative to the Jupyter root. The tool rewrites it relative to the `.tex` directory, so the result here is `figures/results.png`.

---

## 3. Fix a failed compile

```python
r = compile_latex(tex_path="report.tex")
if not r["success"]:
    e = r["errors"][0]                      # e.g. {"message": "Undefined control sequence.", "line": 57}
    latex_edit(tex_path="report.tex", delete_lines=str(e["line"]))       # or find/replace
    if r["missing_packages"]:
        print("install or remove:", r["missing_packages"])
    r = compile_latex(tex_path="report.tex")
```

To see the full log, call `compile_latex(..., clean_aux=False)`. This copies `report.log` (when the engine writes one) and `.aux` next to the `.tex`.

To check a file without writing anything, use `latex_validate(tex_path="report.tex", compile_check=True)`. It compiles in a temporary directory and merges the compiler's errors into `errors`.

---

## 4. Presentation from a notebook

```python
# Every "#"/"##" heading becomes a frame; code and outputs go on the frame.
notebook_to_pdf(notebook_path="research.ipynb", output_path="talk.pdf",
                template="beamer-semantic", include_code=False, title="Deep Learning for Time Series")
```

Or build the slides by hand:

```python
latex_create(output_path="talk/talk.tex", template="beamer",
             title="Deep Learning for Time Series", author="Research Team")
apply_design_template(tex_path="talk/talk.tex", template="beamer-semantic",
                      options={"colors": {"positive": "1F4E79"}})         # safe to re-run
latex_insert_figure(tex_path="talk/talk.tex", image_path="talk/loss.png",
                    caption="Training loss")                               # a new frame titled "Training loss"
latex_insert_table(tex_path="talk/talk.tex", data=[["Metric", "Value"], ["MAE", 1.23]],
                   caption="Results")
compile_latex(tex_path="talk/talk.tex")
```

---

## 5. Merge several notebooks into one report

```python
parts = [("01_intro.ipynb", "Introduction"), ("02_eda.ipynb", "Exploratory analysis"),
         ("03_model.ipynb", "Modelling"), ("04_results.ipynb", "Results")]
pdfs, names = [], []
for path, name in parts:
    r = notebook_to_pdf(notebook_path=path, output_path=f"build/{path[:-6]}.pdf")
    if r["success"]:
        pdfs.append(r["pdf_path"]); names.append(name)
    else:
        print(path, r["errors"][:3])

m = pdf_merge(pdf_paths=pdfs, output_path="build/report.pdf", bookmarks=names)
pdf_metadata(pdf_path=m["output_path"], title="Quarterly analysis",
             author="Data team", keywords=["sales", "forecast"])
print(m["total_pages"], "pages,", m["size_kb"], "KB")
```

---

## 6. Extract pages, read metadata

```python
pdf_extract_pages(pdf_path="build/report.pdf", pages="1,10-15,-1", output_path="build/summary.pdf")
info = pdf_metadata(pdf_path="build/summary.pdf")      # read-only: no fields given
print(info["pages"], info["title"], info["producer"])
```

`pages` is 1-based. `-1` means the last page. Order and repeats are kept, so `"3,1"` puts page 3 first.

---

## 7. Vietnamese and other non-Latin text

`tectonic`, `xelatex` and `lualatex` load `fontspec`, so Vietnamese works without extra setup. With `pdflatex`, add `vntex`, or better, install tectonic.

If a template's font lacks a glyph, the compile still succeeds, but `warnings` contains:

```
Font Inconsolatazi4-Regular.otf has no glyph for: ế ớ (characters dropped; choose another font)
```

This happens with `acm-paper`, whose monospace font (Inconsolata) is used for code. Fix it by switching to Latin Modern Mono, which ships with every TeX distribution and covers Vietnamese:

```python
latex_edit(tex_path="paper.tex", find="\\begin{document}",
           replace="\\setmonofont{Latin Modern Mono}\n\\begin{document}", count=1)
```

---

## 8. Same thing from the shell

```bash
scripts/latex-utils.py to-pdf analysis.ipynb -o out/analysis.pdf --template report
scripts/latex-utils.py validate out/analysis.tex
scripts/latex-utils.py merge a.pdf b.pdf -o all.pdf --bookmarks "Part A" "Part B"
scripts/latex-utils.py extract all.pdf --pages 1-3,7 -o part.pdf
```

**See also:** [latex-pdf-extension.md](latex-pdf-extension.md) (tool reference, install, remote servers) · [latex-design-guide.md](latex-design-guide.md) (design rules) · [latex-utils.py](../scripts/latex-utils.py) (CLI)
