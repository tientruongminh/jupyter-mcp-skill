# CHANGELOG.md

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] - 2026-12-20

### Added — `jupyter-mcp-extras`, a real MCP server

Before 2.0, this repo only documented the extended and LaTeX tools; no server provided them. 2.0 implements them as the `jupyter-mcp-extras` MCP server (`src/jupyter_mcp_extras`). It runs next to the upstream jupyter-mcp-server.

- **61 tools:** 48 notebook tools (the 41 from `advanced-features.md` plus `set_active_notebook`, `get_notebook_overview`, `get_variable_flow`, `remove_annotation`, `list_annotations`, `unflag_cell` and `list_runs`) and 13 LaTeX/PDF tools.
- **Remote mode** (`JUPYTER_URL`): edits go through real-time collaboration when the server has it (open JupyterLab tabs update live), otherwise through the Contents API. Kernels are the server sessions bound to the notebook path, so jupyter-mcp-server and the extras share variables.
- **Local mode** (no `JUPYTER_URL`): edits `.ipynb` files under `JUPYTER_MCP_EXTRAS_ROOT` and starts one local kernel per notebook.
- **Kernel inspection, timing, memory, timeit, cProfile and snapshot debugging** run as helpers inside the kernel through `user_expressions`. They leave the user namespace and execution count unchanged.
- **Persistent state:** cell edit history by cell id, recorded runs and named output baselines. `check_reproducibility` runs the notebook in a new, separate kernel.
- **Transports:** stdio, sse and streamable-http. Works with mcp 1.x (FastMCP) and mcp 2.x (MCPServer).
- **Tests:** unit tests on real kernels; integration tests that start JupyterLab and cover both the RTC and the Contents API path (`pytest -m integration`).

### Changed
- README, SKILL.md and the references now describe the two-server setup with accurate tool counts: 19 upstream + 61 extras.
- `get_design_templates` is now `list_design_templates`.
- `debug_cell` is documented as what it is: a snapshot of local variables at a breakpoint or at the failing line, not an interactive pdb session.

## [1.2.0] - 2026-06-15

### Added - Professional Design Templates 🎨

#### New Tools (2 tools)
- **`apply_design_template`** - Apply professional design templates to LaTeX documents
- **`get_design_templates`** - List available design templates

#### Design Templates (5 templates integrated)
- **beamer-semantic** - Beamer presentation with semantic color system
  - WCAG AA compliant colors (contrast ratio ≥ 4.5:1)
  - Colorblind-safe palette (blue+orange, not red+green)
  - 15 hard rules: 16:9 aspect ratio, 10pt font, max 2 colored boxes per slide
  - Telegraphic style guidelines
- **ieee-paper** - IEEE conference paper template
  - IEEEtran document class
  - Standard packages for academic papers
- **acm-paper** - ACM conference paper template
  - acmart document class
  - Booktabs for professional tables
- **technical-report** - Technical report with fancy headers (latex-studio)
  - Custom color scheme (deep blue + neutral gray)
  - Fancy headers with fancyhdr
  - Colored table support
- **moderncv** - Modern CV/Resume template (latex-writer)
  - 4 styles: banking, casual, classic, oldstyle
  - 7 color schemes: blue, orange, green, red, purple, grey, black

#### Documentation
- Added `latex-design-guide.md` (16.8KB) - Comprehensive design guide
  - Typography rules (font sizes, families, hierarchy)
  - Color systems (semantic colors, professional schemes, WCAG compliance)
  - Layout principles (geometry, columns, headers/footers)
  - Content density rules (box overflow prevention, telegraphic style)
  - Professional templates (IEEE/ACM, technical reports, beamer, moderncv)
  - Tables & figures best practices
  - Math typesetting guidelines
  - Code & algorithms formatting
  - References & citations
  - Compilation workflow
  - Design review checklist
  - Template selection matrix
  - Common pitfalls & fixes

#### Design Principles Integrated
From **beamer-slide** skill:
- 15 hard rules for presentation design
- Semantic color system (positive/negative/emphasis/neutral)
- Typography hierarchy enforcement
- Box overflow prevention guidelines
- Visual hierarchy standards
- WCAG AA compliance requirements

From **latex-writer** skill:
- Professional templates (IEEE, ACM, Springer, Elsevier)
- CV/Resume templates (moderncv, altacv)
- Chinese support (CTeX)
- Custom .cls import capability

From **latex-studio** skill:
- Professional color schemes
- Fancy headers & footers
- Styled tables with colored headers
- Complete document structure

#### Python Utilities Enhanced
- `latex-utils.py` updated with:
  - `DESIGN_TEMPLATES` dictionary (5 templates)
  - `apply_design_template()` function
  - `get_design_templates()` function
  - Enhanced CLI with `apply_design` and `list_templates` commands

### Changed
- Updated total tool count: 71+ → 73+
- Updated README with design template features
- Updated SKILL.md with new tools
- Version bump: 1.1.0 → 1.2.0
- Enhanced `pdf_metadata()` to support setting metadata (not just reading)

---

## [1.1.0] - 2026-06-15

### Added - LaTeX & PDF Export Extension 📄

#### New Tools (11 tools)
- **`notebook_to_latex`** - Convert Jupyter notebooks to LaTeX source files
- **`notebook_to_pdf`** - Direct notebook to PDF conversion (one-step)
- **`compile_latex`** - Compile .tex files to PDF with multiple engines (pdflatex, xelatex, lualatex)
- **`latex_validate`** - Validate LaTeX syntax before compilation
- **`latex_edit`** - Edit LaTeX source files (find/replace, insert at line)
- **`latex_create`** - Create new LaTeX documents from templates (article, report, book, beamer)
- **`latex_insert_figure`** - Insert figures into LaTeX documents
- **`latex_insert_table`** - Insert tables into LaTeX documents
- **`pdf_merge`** - Merge multiple PDFs with optional bookmarks
- **`pdf_extract_pages`** - Extract specific pages from PDFs
- **`pdf_metadata`** - Get/set PDF metadata (title, author, subject, keywords)

#### Documentation
- Added `latex-pdf-extension.md` - Complete LaTeX/PDF tool reference
- Added `latex-examples.md` - 7 practical usage examples
- Updated SKILL.md with LaTeX tools section
- Updated README.md with v1.1.0 features

#### Scripts & Utilities
- Added `setup-latex.sh` - Automated LaTeX environment setup script
- Added `latex-utils.py` - Python utilities for LaTeX/PDF operations
- LaTeX templates for article and beamer presentations

#### Features
- Support for multiple LaTeX engines (pdflatex, xelatex, lualatex)
- Customizable document templates
- Syntax highlighting in code cells
- Automatic auxiliary file cleanup
- Multi-run compilation for references and citations
- PDF manipulation (merge, extract, metadata)
- Template customization support

#### Dependencies
- `nbconvert` - Notebook conversion
- `pypdf2` - PDF manipulation
- `pylatex` - LaTeX generation
- `texlive` or `mactex` - LaTeX distribution (system requirement)

### Changed
- Updated total tool count: 60+ → 71+
- Updated README badges and feature list
- Updated SKILL.md with LaTeX section
- Version bump: 1.0.0 → 1.1.0

---

## [1.0.0] - 2026-06-12

### Added

#### Core Features (20 tools)
- File & kernel management (`list_files`, `list_kernels`, `connect_to_jupyter`)
- Notebook lifecycle (`use_notebook`, `list_notebooks`, `restart_notebook`, `unuse_notebook`, `read_notebook`)
- Cell operations (`read_cell`, `insert_cell`, `delete_cell`, `move_cell`, `overwrite_cell_source`, `edit_cell_source`)
- Cell execution (`execute_cell`, `insert_execute_code_cell`, `execute_code`)
- JupyterLab integration (`notebook_run-all-cells`, `notebook_get-selected-cell`)
- Prompts (`jupyter-cite`)

#### Advanced Features (40+ tools)
- **Cell History & Tracking**: `diff_cell`, `rollback_cell`
- **Smart Search**: `find_cells`, `get_cell_dependencies`, `get_affected_cells`
- **Batch Operations**: `execute_cells`, `batch_edit_cells`
- **Output Filtering**: `get_cell_output`, `get_dataframe_output`
- **Annotations**: `annotate_cell`, `get_cell_annotations`, `flag_cell`, `list_flagged_cells`
- **Execution Analytics**: `get_cell_execution_time`, `get_slowest_cells`, `get_cell_memory_usage`
- **Smart Insertion**: `insert_cell_after_imports`, `insert_cell_before_plots`, `insert_cleanup_cell`
- **Cell Templates**: `insert_dataframe_inspect_cell`, `insert_plot_cell`, `insert_error_handling_cell`
- **Kernel Inspection**: `list_kernel_variables`, `get_variable_info`, `get_variable_value`, `check_cell_variables`
- **Validation**: `validate_notebook`, `check_reproducibility`, `compare_cell_outputs`, `save_cell_output_baseline`, `compare_with_baseline`
- **Magic Commands**: `timeit_cell`, `profile_cell`, `debug_cell`
- **Refactoring**: `extract_to_function`, `merge_cells`, `split_cell`
- **Section Management**: `list_sections`, `get_section_cells`, `execute_section`, `insert_section_header`

#### Documentation
- Complete SKILL.md with setup, usage, and best practices
- Tools reference (tools.md) with all 20 basic tools
- Advanced features reference (advanced-features.md) with 40+ extended tools
- 10 usage examples (examples.md) covering Cursor, Codex, Claude Desktop
- Quick start README
- Connection test script

#### Infrastructure
- MIT License
- .gitignore for Python/Jupyter
- Git repository initialization
- GitHub repository created
- CHANGELOG.md
- CONTRIBUTING.md

### Security
- Token protection guidelines
- Arbitrary code execution warnings
- User consent requirements documented

### Developer Experience
- Connection test script (`scripts/test-connection.sh`)
- Auto-detection of uv installation
- Environment variable validation
- Clear error messages

---

## [Unreleased]

### Planned for v1.3.0
- Interactive notebook widgets support
- Real-time collaboration features
- Notebook diffing and merging
- Version control integration
- Custom nbconvert exporters
- Additional design templates (Springer, Elsevier, Nature)

---

[1.2.0]: https://github.com/tientruongminh/jupyter-mcp-skill/releases/tag/v1.2.0
[1.1.0]: https://github.com/tientruongminh/jupyter-mcp-skill/releases/tag/v1.1.0
[1.0.0]: https://github.com/tientruongminh/jupyter-mcp-skill/releases/tag/v1.0.0
