# Example: Notebook to PDF Academic Paper

## Scenario
Convert a Jupyter notebook data analysis to a publication-ready PDF paper.

```python
# 1. Convert notebook to LaTeX
result = notebook_to_latex(
    notebook_path="data_analysis.ipynb",
    output_path="paper.tex",
    template="article",
    include_code=True,
    include_output=True,
    syntax_highlighting=True
)

# 2. Edit LaTeX to add custom packages and formatting
latex_edit(
    tex_path="paper.tex",
    find="\\documentclass{article}",
    replace="\\documentclass[11pt,a4paper]{article}\n\\usepackage{natbib}\n\\usepackage{algorithm}\n\\usepackage{algorithmic}"
)

# 3. Insert a figure from notebook output
latex_insert_figure(
    tex_path="paper.tex",
    image_path="results_plot.png",
    caption="Experimental results showing model performance",
    label="fig:results",
    width="0.8\\textwidth",
    position="top"
)

# 4. Insert results table
data = [
    ["Model", "Accuracy", "F1-Score"],
    ["Baseline", "0.85", "0.83"],
    ["Proposed", "0.92", "0.90"]
]

latex_insert_table(
    tex_path="paper.tex",
    data=data,
    caption="Model performance comparison",
    label="tab:results",
    header_row=True
)

# 5. Compile to PDF (run twice for references)
pdf_result = compile_latex(
    tex_path="paper.tex",
    engine="pdflatex",
    clean_aux=True,
    runs=2
)

print(f"✅ PDF generated: {pdf_result['pdf_path']}")
print(f"   Size: {pdf_result['size_kb']} KB")
print(f"   Pages: {pdf_result['pages']}")
```

---

# Example: Create Research Presentation

## Scenario
Create a Beamer presentation from notebook sections.

```python
# 1. Create beamer template
latex_create(
    output_path="presentation.tex",
    template="beamer",
    title="Deep Learning for Time Series",
    author="Research Team",
    packages=["graphicx", "amsmath", "tikz"]
)

# 2. Extract sections from notebook
notebook = read_notebook("research.ipynb")
sections = list_sections()

# 3. Convert each section to a slide
for section in sections["sections"]:
    cells = get_section_cells(section=section["title"])
    
    # Create frame for each section
    slide_content = f"\\begin{{frame}}\n\\frametitle{{{section['title']}}}\n"
    
    for cell_idx in cells["cell_indices"]:
        cell = read_cell(index=cell_idx)
        
        if cell["type"] == "markdown":
            slide_content += cell["source"] + "\n"
        elif cell["type"] == "code":
            # Include code as listing
            slide_content += f"\\begin{{lstlisting}}[language=Python]\n{cell['source']}\n\\end{{lstlisting}}\n"
    
    slide_content += "\\end{frame}\n\n"
    
    latex_edit(
        tex_path="presentation.tex",
        insert_text=slide_content
    )

# 4. Compile presentation
compile_latex(
    tex_path="presentation.tex",
    engine="pdflatex"
)
```

---

# Example: Merge Multiple Notebook Reports

## Scenario
Create a comprehensive report from multiple analysis notebooks.

```python
# Individual notebooks for different analyses
notebooks = [
    {"path": "01_introduction.ipynb", "title": "Introduction"},
    {"path": "02_data_prep.ipynb", "title": "Data Preparation"},
    {"path": "03_eda.ipynb", "title": "Exploratory Analysis"},
    {"path": "04_modeling.ipynb", "title": "Model Training"},
    {"path": "05_results.ipynb", "title": "Results & Discussion"}
]

pdfs = []

# Convert each notebook to PDF
for nb in notebooks:
    result = notebook_to_pdf(
        notebook_path=nb["path"],
        template="article",
        engine="pdflatex"
    )
    
    if result["success"]:
        pdfs.append(result["pdf_path"])
        print(f"✅ {nb['title']}: {result['size_kb']} KB")

# Merge all PDFs with bookmarks
final_report = pdf_merge(
    pdf_paths=pdfs,
    output_path="comprehensive_report.pdf",
    bookmarks=[nb["title"] for nb in notebooks]
)

print(f"\n📚 Final report: {final_report['output_path']}")
print(f"   Total pages: {final_report['total_pages']}")
print(f"   Size: {final_report['size_kb']} KB")
```

---

# Example: Quick PDF Export with Custom Styling

## Scenario
Export notebook to PDF with custom paper size and layout.

```python
# One-step conversion with options
result = notebook_to_pdf(
    notebook_path="analysis.ipynb",
    output_path="report.pdf",
    template="article",
    engine="xelatex",  # Better for Unicode
    include_code=True,
    paper_size="a4"
)

if result["success"]:
    print(f"✅ PDF exported successfully")
    print(f"   Path: {result['pdf_path']}")
    print(f"   Pages: {result['pages']}")
    print(f"   Compile time: {result['compile_time_ms']}ms")
else:
    print(f"❌ Error: {result['error']}")
```

---

# Example: Extract and Reorganize PDF Pages

## Scenario
Extract specific pages from a generated PDF.

```python
# Generate full report
full_pdf = notebook_to_pdf("full_analysis.ipynb")

# Extract only results section (pages 10-15)
pdf_extract_pages(
    pdf_path=full_pdf["pdf_path"],
    pages=[10, 11, 12, 13, 14, 15],
    output_path="results_only.pdf"
)

# Get metadata
metadata = pdf_metadata("results_only.pdf")
print(f"Extracted {metadata['pages']} pages")
```

---

# Example: Validate LaTeX Before Compilation

## Scenario
Check LaTeX syntax to catch errors early.

```python
# Convert notebook to LaTeX
latex_result = notebook_to_latex("notebook.ipynb")

# Validate syntax
validation = latex_validate(tex_path=latex_result["latex_path"])

if validation["valid"]:
    print("✅ LaTeX syntax valid")
    
    # Safe to compile
    pdf_result = compile_latex(
        tex_path=latex_result["latex_path"],
        engine="pdflatex"
    )
else:
    print("❌ LaTeX errors found:")
    for error in validation["errors"]:
        print(f"   Line {error['line']}: {error['message']}")
    
    if validation["missing_packages"]:
        print("\n📦 Missing packages:")
        for pkg in validation["missing_packages"]:
            print(f"   - {pkg}")
```

---

# Example: Automated Report Pipeline

## Scenario
Complete automated workflow from notebook to final PDF.

```python
def generate_report(notebook_path: str) -> dict:
    """Complete notebook → PDF pipeline with validation."""
    
    print(f"📓 Processing {notebook_path}...")
    
    # Step 1: Validate notebook
    validation = validate_notebook(path=notebook_path)
    if not validation["valid"]:
        return {"success": False, "error": "Invalid notebook", "issues": validation["issues"]}
    
    # Step 2: Execute all cells
    execute_section(section="all")
    
    # Step 3: Convert to LaTeX
    latex_result = notebook_to_latex(
        notebook_path=notebook_path,
        template="article"
    )
    
    if not latex_result["success"]:
        return latex_result
    
    # Step 4: Validate LaTeX
    latex_validation = latex_validate(tex_path=latex_result["latex_path"])
    if not latex_validation["valid"]:
        return {"success": False, "error": "Invalid LaTeX", "issues": latex_validation["errors"]}
    
    # Step 5: Compile to PDF
    pdf_result = compile_latex(
        tex_path=latex_result["latex_path"],
        engine="pdflatex",
        runs=2
    )
    
    # Step 6: Add metadata
    if pdf_result["success"]:
        pdf_metadata(
            pdf_path=pdf_result["pdf_path"],
            title="Analysis Report",
            author="Data Science Team",
            subject="Data Analysis"
        )
    
    return pdf_result

# Use the pipeline
result = generate_report("my_analysis.ipynb")
print(json.dumps(result, indent=2))
```

---

**See also:**
- [latex-pdf-extension.md](./latex-pdf-extension.md) for complete tool reference
- [setup-latex.sh](../scripts/setup-latex.sh) for environment setup
- [latex-utils.py](../scripts/latex-utils.py) for Python utilities
