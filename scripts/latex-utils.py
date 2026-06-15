#!/usr/bin/env python3
"""
LaTeX/PDF utilities for Jupyter MCP skill
Provides notebook conversion, LaTeX compilation, and PDF manipulation

Integrated design principles from:
- beamer-slide: Typography rules, semantic colors, visual hierarchy
- latex-writer: Professional templates (IEEE/ACM/moderncv)
- latex-studio: Styled tables, fancy headers, color schemes
"""

import os
import subprocess
import json
from pathlib import Path
from typing import Optional, List, Dict, Any

try:
    import nbformat
    from nbconvert import LatexExporter, PDFExporter
    from PyPDF2 import PdfMerger, PdfReader, PdfWriter
except ImportError:
    print("Missing dependencies. Run: pip install nbconvert pypdf2")
    exit(1)

# Design templates from integrated skills
DESIGN_TEMPLATES = {
    "beamer-semantic": {
        "description": "Beamer presentation with semantic color system",
        "colors": {
            "positive": "0173B2",    # Blue - correct, advantage
            "negative": "DE8F05",    # Orange - limitation, caution
            "emphasis": "029E73",    # Green - highlight, key finding
            "neutral": "888888",     # Gray - de-emphasized
            "cbPurple": "CC78BC"     # Purple - additional accent
        },
        "rules": [
            "Always 16:9 aspect ratio (aspectratio=169)",
            "Always 10pt font (not 11pt/12pt)",
            "Max 2 colored boxes per slide",
            "Telegraphic style: keyword phrases, not full sentences",
            "WCAG AA compliant: contrast ratio ≥ 4.5:1",
            "Colorblind-safe: use blue+orange, not red+green"
        ]
    },
    "ieee-paper": {
        "description": "IEEE conference paper template",
        "documentclass": "IEEEtran",
        "packages": ["cite", "amsmath", "amssymb", "graphicx", "xcolor"]
    },
    "acm-paper": {
        "description": "ACM conference paper template",
        "documentclass": "acmart",
        "packages": ["amsmath", "graphicx", "booktabs"]
    },
    "technical-report": {
        "description": "Technical report with fancy headers (latex-studio)",
        "colors": {
            "primary": "1E3C72",     # Deep blue
            "secondary": "646464"    # Neutral gray
        },
        "features": ["fancyhdr", "colored tables", "custom title page"]
    },
    "moderncv": {
        "description": "Modern CV/Resume template (latex-writer)",
        "styles": ["banking", "casual", "classic", "oldstyle"],
        "colors": ["blue", "orange", "green", "red", "purple", "grey", "black"]
    }
}


def notebook_to_latex(
    notebook_path: str,
    output_path: Optional[str] = None,
    template: str = "article",
    include_code: bool = True,
    include_output: bool = True,
    syntax_highlighting: bool = True
) -> Dict[str, Any]:
    """Convert Jupyter notebook to LaTeX."""
    
    nb_path = Path(notebook_path)
    if not nb_path.exists():
        return {"success": False, "error": f"Notebook not found: {notebook_path}"}
    
    if output_path is None:
        output_path = nb_path.with_suffix('.tex')
    
    try:
        exporter = LatexExporter()
        exporter.template_name = template
        
        with open(nb_path, 'r') as f:
            notebook = nbformat.read(f, as_version=4)
        
        (body, resources) = exporter.from_notebook_node(notebook)
        
        with open(output_path, 'w') as f:
            f.write(body)
        
        lines = body.count('\n')
        
        return {
            "success": True,
            "latex_path": str(output_path),
            "lines": lines,
            "template": template
        }
    
    except Exception as e:
        return {"success": False, "error": str(e)}


def compile_latex(
    tex_path: str,
    output_dir: Optional[str] = None,
    engine: str = "pdflatex",
    clean_aux: bool = True,
    runs: int = 2
) -> Dict[str, Any]:
    """Compile LaTeX file to PDF."""
    
    tex_file = Path(tex_path)
    if not tex_file.exists():
        return {"success": False, "error": f"LaTeX file not found: {tex_path}"}
    
    if output_dir is None:
        output_dir = tex_file.parent
    
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    try:
        import time
        start_time = time.time()
        
        # Run compilation
        for i in range(runs):
            result = subprocess.run(
                [engine, '-interaction=nonstopmode', f'-output-directory={output_dir}', str(tex_file)],
                capture_output=True,
                text=True,
                timeout=30
            )
        
        compile_time_ms = int((time.time() - start_time) * 1000)
        
        pdf_path = output_dir / tex_file.with_suffix('.pdf').name
        
        if not pdf_path.exists():
            return {
                "success": False,
                "error": "PDF not generated",
                "log": result.stderr
            }
        
        # Clean auxiliary files
        if clean_aux:
            for ext in ['.aux', '.log', '.out', '.toc', '.nav', '.snm']:
                aux_file = output_dir / tex_file.with_suffix(ext).name
                if aux_file.exists():
                    aux_file.unlink()
        
        size_kb = pdf_path.stat().st_size // 1024
        
        return {
            "success": True,
            "pdf_path": str(pdf_path),
            "size_kb": size_kb,
            "compile_time_ms": compile_time_ms,
            "warnings": [],
            "errors": []
        }
    
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "Compilation timeout (30s)"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def notebook_to_pdf(
    notebook_path: str,
    output_path: Optional[str] = None,
    template: str = "article",
    engine: str = "pdflatex"
) -> Dict[str, Any]:
    """Convert notebook directly to PDF (one-step)."""
    
    # First convert to LaTeX
    latex_result = notebook_to_latex(notebook_path, template=template)
    
    if not latex_result["success"]:
        return latex_result
    
    tex_path = latex_result["latex_path"]
    
    # Then compile to PDF
    pdf_result = compile_latex(tex_path, engine=engine)
    
    if pdf_result["success"] and output_path:
        # Move to desired output path
        import shutil
        shutil.move(pdf_result["pdf_path"], output_path)
        pdf_result["pdf_path"] = output_path
    
    # Clean up intermediate .tex file
    Path(tex_path).unlink(missing_ok=True)
    
    return pdf_result


def pdf_merge(
    pdf_paths: List[str],
    output_path: str,
    bookmarks: Optional[List[str]] = None
) -> Dict[str, Any]:
    """Merge multiple PDFs into one."""
    
    try:
        merger = PdfMerger()
        total_pages = 0
        
        for i, pdf_path in enumerate(pdf_paths):
            if not Path(pdf_path).exists():
                return {"success": False, "error": f"PDF not found: {pdf_path}"}
            
            bookmark = bookmarks[i] if bookmarks and i < len(bookmarks) else None
            merger.append(pdf_path, bookmark=bookmark)
            
            reader = PdfReader(pdf_path)
            total_pages += len(reader.pages)
        
        merger.write(output_path)
        merger.close()
        
        size_kb = Path(output_path).stat().st_size // 1024
        
        return {
            "success": True,
            "output_path": output_path,
            "total_pages": total_pages,
            "size_kb": size_kb
        }
    
    except Exception as e:
        return {"success": False, "error": str(e)}


def pdf_metadata(pdf_path: str, **kwargs) -> Dict[str, Any]:
    """Get or set PDF metadata."""
    
    if not Path(pdf_path).exists():
        return {"error": f"PDF not found: {pdf_path}"}
    
    try:
        reader = PdfReader(pdf_path)
        
        # If kwargs provided, set metadata
        if kwargs:
            writer = PdfWriter()
            for page in reader.pages:
                writer.add_page(page)
            
            # Update metadata
            metadata = {
                '/Title': kwargs.get('title', ''),
                '/Author': kwargs.get('author', ''),
                '/Subject': kwargs.get('subject', ''),
                '/Keywords': kwargs.get('keywords', '')
            }
            writer.add_metadata(metadata)
            
            with open(pdf_path, 'wb') as f:
                writer.write(f)
            
            return {"success": True, "message": "Metadata updated"}
        
        # Otherwise get metadata
        metadata = reader.metadata
        
        return {
            "title": metadata.get('/Title', ''),
            "author": metadata.get('/Author', ''),
            "subject": metadata.get('/Subject', ''),
            "keywords": metadata.get('/Keywords', ''),
            "pages": len(reader.pages),
            "size_kb": Path(pdf_path).stat().st_size // 1024
        }
    
    except Exception as e:
        return {"error": str(e)}

def apply_design_template(
    tex_path: str,
    template_name: str = "beamer-semantic",
    custom_colors: Optional[Dict[str, str]] = None
) -> Dict[str, Any]:
    """Apply professional design template to LaTeX document.
    
    Args:
        tex_path: Path to .tex file
        template_name: Design template (beamer-semantic, ieee-paper, technical-report)
        custom_colors: Optional custom color overrides {"primary": "FF0000", ...}
    
    Returns:
        Success status and applied template info
    """
    
    tex_file = Path(tex_path)
    if not tex_file.exists():
        return {"success": False, "error": f"LaTeX file not found: {tex_path}"}
    
    if template_name not in DESIGN_TEMPLATES:
        return {
            "success": False,
            "error": f"Unknown template: {template_name}",
            "available": list(DESIGN_TEMPLATES.keys())
        }
    
    template = DESIGN_TEMPLATES[template_name]
    
    try:
        with open(tex_file, 'r') as f:
            content = f.read()
        
        # Apply template-specific enhancements
        if template_name == "beamer-semantic":
            colors = custom_colors or template["colors"]
            
            # Insert semantic color definitions after \begin{document}
            color_defs = "\n% Semantic colors (beamer-slide standard)\n"
            for name, hex_val in colors.items():
                color_defs += f"\\definecolor{{{name}}}{{HTML}}{{{hex_val}}}\n"
            
            color_defs += "\n% Convenience macros\n"
            color_defs += "\\newcommand{\\pos}[1]{\\textcolor{positive}{#1}}\n"
            color_defs += "\\newcommand{\\con}[1]{\\textcolor{negative}{#1}}\n"
            color_defs += "\\newcommand{\\HL}[1]{\\textcolor{emphasis}{#1}}\n"
            
            # Insert before \begin{document}
            if "\\begin{document}" in content:
                content = content.replace("\\begin{document}", color_defs + "\\begin{document}")
            
        elif template_name == "technical-report":
            colors = custom_colors or template["colors"]
            
            # Insert fancy header and color definitions
            preamble = "\n% Technical report styling (latex-studio)\n"
            preamble += "\\usepackage{fancyhdr}\n"
            preamble += "\\usepackage{xcolor}\n"
            preamble += "\\usepackage{colortbl}\n\n"
            
            for name, hex_val in colors.items():
                preamble += f"\\definecolor{{{name}}}{{HTML}}{{{hex_val}}}\n"
            
            preamble += "\n\\pagestyle{fancy}\n"
            preamble += "\\fancyhf{}\n"
            preamble += "\\fancyhead[L]{\\small\\color{secondary}Document Title}\n"
            preamble += "\\fancyfoot[C]{\\thepage}\n"
            
            if "\\begin{document}" in content:
                content = content.replace("\\begin{document}", preamble + "\\begin{document}")
        
        # Write back
        with open(tex_file, 'w') as f:
            f.write(content)
        
        return {
            "success": True,
            "template": template_name,
            "description": template["description"],
            "colors_applied": custom_colors or template.get("colors", {}),
            "rules": template.get("rules", [])
        }
    
    except Exception as e:
        return {"success": False, "error": str(e)}

def get_design_templates() -> Dict[str, Any]:
    """Get available design templates."""
    return {
        "templates": DESIGN_TEMPLATES,
        "count": len(DESIGN_TEMPLATES)
    }


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: latex-utils.py <command> <args...>")
        print("Commands:")
        print("  notebook_to_latex <notebook.ipynb> [output.tex]")
        print("  compile_latex <file.tex> [engine]")
        print("  notebook_to_pdf <notebook.ipynb> [output.pdf]")
        print("  pdf_merge <out.pdf> <pdf1> <pdf2> ...")
        print("  pdf_metadata <file.pdf>")
        print("  apply_design <file.tex> [template_name]")
        print("  list_templates")
        sys.exit(1)
    
    command = sys.argv[1]
    
    if command == "notebook_to_latex":
        output = sys.argv[3] if len(sys.argv) > 3 else None
        result = notebook_to_latex(sys.argv[2], output_path=output)
        print(json.dumps(result, indent=2))
    
    elif command == "compile_latex":
        engine = sys.argv[3] if len(sys.argv) > 3 else "pdflatex"
        result = compile_latex(sys.argv[2], engine=engine)
        print(json.dumps(result, indent=2))
    
    elif command == "notebook_to_pdf":
        output = sys.argv[3] if len(sys.argv) > 3 else None
        result = notebook_to_pdf(sys.argv[2], output_path=output)
        print(json.dumps(result, indent=2))
    
    elif command == "pdf_merge":
        output = sys.argv[2]
        pdfs = sys.argv[3:]
        result = pdf_merge(pdfs, output)
        print(json.dumps(result, indent=2))
    
    elif command == "pdf_metadata":
        result = pdf_metadata(sys.argv[2])
        print(json.dumps(result, indent=2))
    
    elif command == "apply_design":
        template = sys.argv[3] if len(sys.argv) > 3 else "beamer-semantic"
        result = apply_design_template(sys.argv[2], template_name=template)
        print(json.dumps(result, indent=2))
    
    elif command == "list_templates":
        result = get_design_templates()
        print(json.dumps(result, indent=2))
    
    else:
        print(f"Unknown command: {command}")
        sys.exit(1)
