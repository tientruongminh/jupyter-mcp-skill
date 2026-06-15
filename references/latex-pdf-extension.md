# LaTeX & PDF Export Extension

Extension for Jupyter MCP skill to create, compile, edit, and export LaTeX documents and PDFs.

## Features

### 1. **Notebook to LaTeX Conversion**
Convert Jupyter notebooks to LaTeX format with customizable templates.

### 2. **LaTeX Compilation**
Compile `.tex` files to PDF using `pdflatex`, `xelatex`, or `lualatex`.

### 3. **PDF Export**
Direct notebook to PDF export with various styling options.

### 4. **LaTeX Editing**
Edit LaTeX source files with syntax validation and preview.

---

## Tools Overview

### Notebook Conversion Tools

#### `notebook_to_latex`
Convert notebook to LaTeX source.

**Parameters:**
- `notebook_path` (string, required): Path to .ipynb file
- `output_path` (string, optional): Output .tex file path
- `template` (string, optional): LaTeX template ("article", "report", "book", "beamer")
- `include_code` (boolean, optional): Include code cells. Default: true
- `include_output` (boolean, optional): Include cell outputs. Default: true
- `syntax_highlighting` (boolean, optional): Enable syntax highlighting. Default: true

**Returns:**
```json
{
  "success": true,
  "latex_path": "/path/to/output.tex",
  "lines": 450,
  "sections": ["Introduction", "Methods", "Results"]
}
```

#### `notebook_to_pdf`
Direct notebook to PDF conversion (one-step).

**Parameters:**
- `notebook_path` (string, required): Path to .ipynb file
- `output_path` (string, optional): Output PDF path
- `template` (string, optional): Document template
- `engine` (string, optional): LaTeX engine ("pdflatex", "xelatex", "lualatex"). Default: "pdflatex"
- `include_code` (boolean, optional): Include code. Default: true
- `paper_size` (string, optional): "a4", "letter". Default: "a4"

**Returns:**
```json
{
  "success": true,
  "pdf_path": "/path/to/output.pdf",
  "size_kb": 1024,
  "pages": 15,
  "compile_time_ms": 3500
}
```

---

### LaTeX Compilation Tools

#### `compile_latex`
Compile LaTeX file to PDF.

**Parameters:**
- `tex_path` (string, required): Path to .tex file
- `output_dir` (string, optional): Output directory
- `engine` (string, optional): "pdflatex", "xelatex", "lualatex". Default: "pdflatex"
- `clean_aux` (boolean, optional): Remove auxiliary files. Default: true
- `runs` (integer, optional): Number of compilation runs (for references). Default: 2

**Returns:**
```json
{
  "success": true,
  "pdf_path": "/path/to/output.pdf",
  "size_kb": 856,
  "pages": 12,
  "warnings": [],
  "errors": [],
  "compile_time_ms": 2800
}
```

#### `latex_validate`
Validate LaTeX syntax without full compilation.

**Parameters:**
- `tex_path` (string, required): Path to .tex file

**Returns:**
```json
{
  "valid": true,
  "warnings": ["Overfull hbox at line 45"],
  "errors": [],
  "missing_packages": []
}
```

---

### LaTeX Editing Tools

#### `latex_edit`
Edit LaTeX source file.

**Parameters:**
- `tex_path` (string, required): Path to .tex file
- `find` (string, optional): Text to find
- `replace` (string, optional): Replacement text
- `insert_at_line` (integer, optional): Insert text at line number
- `insert_text` (string, optional): Text to insert

**Returns:**
```json
{
  "success": true,
  "lines_modified": 3,
  "preview": "\\section{Introduction}\n..."
}
```

#### `latex_create`
Create new LaTeX document from template.

**Parameters:**
- `output_path` (string, required): Output .tex file path
- `template` (string, required): "article", "report", "book", "beamer", "minimal"
- `title` (string, optional): Document title
- `author` (string, optional): Author name
- `packages` (array[string], optional): LaTeX packages to include

**Returns:**
```json
{
  "success": true,
  "tex_path": "/path/to/new.tex",
  "template_used": "article",
  "lines": 25
}
```

#### `latex_insert_figure`
Insert figure into LaTeX document.

**Parameters:**
- `tex_path` (string, required): Path to .tex file
- `image_path` (string, required): Path to image file
- `caption` (string, optional): Figure caption
- `label` (string, optional): Figure label for \ref
- `width` (string, optional): Figure width (e.g., "0.8\\textwidth")
- `position` (string, optional): "here", "top", "bottom", "page". Default: "here"

**Returns:**
```json
{
  "success": true,
  "inserted_at_line": 45,
  "latex_code": "\\begin{figure}[h]\n\\centering\n..."
}
```

#### `latex_insert_table`
Insert table into LaTeX document.

**Parameters:**
- `tex_path` (string, required): Path to .tex file
- `data` (array[array], required): Table data (2D array)
- `caption` (string, optional): Table caption
- `label` (string, optional): Table label
- `header_row` (boolean, optional): First row is header. Default: true

**Returns:**
```json
{
  "success": true,
  "inserted_at_line": 67,
  "latex_code": "\\begin{table}[h]\n..."
}
```

---

### PDF Manipulation Tools

#### `pdf_merge`
Merge multiple PDFs into one.

**Parameters:**
- `pdf_paths` (array[string], required): Paths to PDF files
- `output_path` (string, required): Output merged PDF path
- `bookmarks` (array[string], optional): Bookmark names for each PDF

**Returns:**
```json
{
  "success": true,
  "output_path": "/path/to/merged.pdf",
  "total_pages": 45,
  "size_kb": 2048
}
```

#### `pdf_extract_pages`
Extract specific pages from PDF.

**Parameters:**
- `pdf_path` (string, required): Input PDF path
- `pages` (array[integer], required): Page numbers to extract
- `output_path` (string, required): Output PDF path

**Returns:**
```json
{
  "success": true,
  "output_path": "/path/to/extracted.pdf",
  "pages_extracted": 5
}
```

#### `pdf_metadata`
Get or set PDF metadata.

**Parameters:**
- `pdf_path` (string, required): PDF file path
- `title` (string, optional): Set title
- `author` (string, optional): Set author
- `subject` (string, optional): Set subject
- `keywords` (array[string], optional): Set keywords

**Returns:**
```json
{
  "title": "Research Paper",
  "author": "John Doe",
  "subject": "Machine Learning",
  "keywords": ["AI", "ML", "Neural Networks"],
  "pages": 15,
  "size_kb": 1024,
  "created": "2026-06-15T10:30:00Z"
}
```

---

## Templates

### Article Template
```latex
\documentclass[11pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage{graphicx}
\usepackage{amsmath}
\usepackage{hyperref}

\title{{{TITLE}}}
\author{{{AUTHOR}}}
\date{\today}

\begin{document}
\maketitle

{{CONTENT}}

\end{document}
```

### Beamer Template (Presentations)
```latex
\documentclass{beamer}
\usetheme{Madrid}
\usepackage[utf8]{inputenc}
\usepackage{graphicx}

\title{{{TITLE}}}
\author{{{AUTHOR}}}
\date{\today}

\begin{document}

\frame{\titlepage}

{{CONTENT}}

\end{document}
```

---

## Usage Examples

### Example 1: Notebook to PDF (One-Step)
```python
# Convert notebook directly to PDF
notebook_to_pdf(
    notebook_path="analysis.ipynb",
    output_path="report.pdf",
    template="article",
    engine="pdflatex",
    include_code=True
)
```

### Example 2: Custom LaTeX Workflow
```python
# 1. Convert to LaTeX
notebook_to_latex(
    notebook_path="analysis.ipynb",
    output_path="report.tex",
    template="article"
)

# 2. Edit LaTeX (add custom packages)
latex_edit(
    tex_path="report.tex",
    find="\\documentclass{article}",
    replace="\\documentclass[12pt]{article}\n\\usepackage{natbib}"
)

# 3. Insert figure
latex_insert_figure(
    tex_path="report.tex",
    image_path="plot.png",
    caption="Results visualization",
    label="fig:results"
)

# 4. Compile to PDF
compile_latex(
    tex_path="report.tex",
    engine="pdflatex",
    clean_aux=True
)
```

### Example 3: Create Presentation
```python
# Create beamer presentation
latex_create(
    output_path="presentation.tex",
    template="beamer",
    title="Research Findings",
    author="Jane Doe"
)

# Add content from notebook cells
for cell in notebook.cells:
    if cell.type == "markdown":
        latex_edit(
            tex_path="presentation.tex",
            insert_text=f"\\begin{{frame}}\n{cell.source}\n\\end{{frame}}\n"
        )
    
# Compile
compile_latex(
    tex_path="presentation.tex",
    engine="pdflatex"
)
```

### Example 4: Merge Multiple Reports
```python
# Compile individual sections
sections = ["intro.ipynb", "methods.ipynb", "results.ipynb"]
pdfs = []

for section in sections:
    result = notebook_to_pdf(
        notebook_path=section,
        template="article"
    )
    pdfs.append(result["pdf_path"])

# Merge into final report
pdf_merge(
    pdf_paths=pdfs,
    output_path="full_report.pdf",
    bookmarks=["Introduction", "Methods", "Results"]
)
```

---

## Prerequisites

### Required Software
```bash
# LaTeX distribution
sudo apt-get install texlive-full  # Ubuntu/Debian
brew install mactex              # macOS

# Python packages
pip install nbconvert pypdf2 pylatex
```

### Optional Packages
```bash
# For advanced features
pip install pandoc  # Alternative converter
pip install pdf2image  # PDF preview
```

---

## Configuration

### Engine Selection
- **pdflatex**: Fast, standard LaTeX engine
- **xelatex**: Unicode support, system fonts
- **lualatex**: Lua scripting, modern features

### Template Customization
Create custom templates in `~/.jupyter/templates/latex/`:
```
~/.jupyter/templates/latex/
├── custom_article.tplx
├── custom_report.tplx
└── custom_beamer.tplx
```

---

## Error Handling

### Common Errors

**Missing LaTeX packages:**
```json
{
  "success": false,
  "error": "Missing LaTeX package: amsmath",
  "suggestion": "Install with: tlmgr install amsmath"
}
```

**Compilation errors:**
```json
{
  "success": false,
  "errors": [
    {
      "line": 45,
      "message": "Undefined control sequence \\foo",
      "severity": "error"
    }
  ]
}
```

---

## Best Practices

1. **Always validate** LaTeX before compilation
2. **Use clean_aux=True** to remove temporary files
3. **Run 2+ times** for references and citations
4. **Check warnings** for overfull boxes and other issues
5. **Use xelatex** for non-Latin scripts
6. **Cache compiled PDFs** to avoid recompilation

---

## Performance Notes

- LaTeX compilation: 1-5 seconds (depends on document size)
- PDF merge: Fast (<1s for most documents)
- Notebook conversion: ~100ms per cell

---

## Security Considerations

- Sanitize user input in LaTeX (avoid shell injection)
- Limit compilation timeout (prevent infinite loops)
- Validate file paths (prevent directory traversal)
- Restrict package imports (avoid malicious packages)

---

**Status:** Specification complete, ready for implementation  
**Integration:** Extends jupyter-mcp skill  
**Version:** 1.1.0 (LaTeX extension)
