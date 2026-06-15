#!/usr/bin/env python3
"""
LaTeX/PDF utilities for Jupyter MCP skill
Provides notebook conversion, LaTeX compilation, and PDF manipulation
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


def pdf_metadata(pdf_path: str) -> Dict[str, Any]:
    """Get PDF metadata."""
    
    if not Path(pdf_path).exists():
        return {"error": f"PDF not found: {pdf_path}"}
    
    try:
        reader = PdfReader(pdf_path)
        metadata = reader.metadata
        
        return {
            "title": metadata.get('/Title', ''),
            "author": metadata.get('/Author', ''),
            "subject": metadata.get('/Subject', ''),
            "pages": len(reader.pages),
            "size_kb": Path(pdf_path).stat().st_size // 1024
        }
    
    except Exception as e:
        return {"error": str(e)}


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 3:
        print("Usage: latex-utils.py <command> <args...>")
        print("Commands: notebook_to_latex, compile_latex, notebook_to_pdf, pdf_merge")
        sys.exit(1)
    
    command = sys.argv[1]
    
    if command == "notebook_to_latex":
        result = notebook_to_latex(sys.argv[2])
        print(json.dumps(result, indent=2))
    
    elif command == "compile_latex":
        result = compile_latex(sys.argv[2])
        print(json.dumps(result, indent=2))
    
    elif command == "notebook_to_pdf":
        result = notebook_to_pdf(sys.argv[2])
        print(json.dumps(result, indent=2))
    
    elif command == "pdf_metadata":
        result = pdf_metadata(sys.argv[2])
        print(json.dumps(result, indent=2))
    
    else:
        print(f"Unknown command: {command}")
        sys.exit(1)
