---
name: jupyter-mcp
description: Read, edit, run, analyse, validate and export Jupyter notebooks through two MCP servers. Use the upstream jupyter-mcp-server for basic cell work and jupyter-mcp-extras for history, dependencies, batch runs, kernel inspection, reproducibility and LaTeX/PDF.
---

# Jupyter MCP Skill

Control Jupyter notebooks through the Model Context Protocol (MCP) with two servers:

- **`jupyter-mcp-server`** (datalayer, 19 tools): basic notebook and cell operations.
- **`jupyter-mcp-extras`** (this repo, 61 tools): everything listed under "Extended tools" and "LaTeX & PDF" below.

Tools marked *(extras)* come from jupyter-mcp-extras. The other tools come from jupyter-mcp-server. Both servers share the notebook's kernel.

## When to Use

Use this skill when:
- Agents (Codex, Claude Code, etc.) need to work with Jupyter notebooks
- You want to read/edit/execute notebook cells programmatically
- You need real-time notebook manipulation without manual conversion
- Working with data science workflows requiring notebook interaction
- **Converting notebooks to LaTeX/PDF** (NEW)
- **Creating academic papers and presentations from notebooks** (NEW)

**NOT for:**
- Simple notebook → script conversion (use jupytext/nbconvert directly)
- One-off notebook execution (use `jupyter nbconvert --execute`)
- Manual notebook editing (use Jupyter UI)

## Prerequisites

1. **Running Jupyter Server** (JupyterLab 4.4.1+ recommended)
2. **uv** installed (`~/.local/bin/uv` or `~/.local/bin/uvx`)
3. **Jupyter token** for authentication

## Architecture

```
Agent (Claude Code / Cursor / Codex)
    ├── jupyter-mcp-server  ──┐
    └── jupyter-mcp-extras  ──┴─→ Jupyter Server (Contents API, RTC, /api/sessions kernels)
                                      ↓
                                  Notebook (.ipynb) + one shared kernel per notebook
```

jupyter-mcp-extras can also run without a Jupyter server. With `JUPYTER_URL` unset it edits `.ipynb` files under `JUPYTER_MCP_EXTRAS_ROOT` and starts a local kernel for each notebook.

## Setup Jupyter Server

### Quick Start (Local)

```bash
# Install JupyterLab with real-time collaboration
pip install jupyterlab==4.4.1 jupyter-collaboration==4.0.2 jupyter-mcp-tools>=0.1.4 ipykernel pycrdt

# Start server
jupyter lab --port 8888 --IdentityProvider.token MY_TOKEN --ip 0.0.0.0
```

### Verify Setup

Open a notebook and type content in a cell. You should see:
- Tab shows "×" (unsaved)
- After ~2 seconds, "×" changes to "●" (auto-saved)

This confirms real-time collaboration is working.

## MCP Server Configuration

Run both servers. Give them the same `JUPYTER_URL` and `JUPYTER_TOKEN`:

```json
{
  "mcpServers": {
    "jupyter": {
      "command": "uvx",
      "args": ["jupyter-mcp-server@latest"],
      "env": {"JUPYTER_URL": "http://localhost:8888", "JUPYTER_TOKEN": "MY_TOKEN", "ALLOW_IMG_OUTPUT": "true"}
    },
    "jupyter-extras": {
      "command": "uvx",
      "args": ["--from", "jupyter-mcp-extras[remote] @ git+https://github.com/tientruongminh/jupyter-mcp-skill", "jupyter-mcp-extras"],
      "env": {"JUPYTER_URL": "http://localhost:8888", "JUPYTER_TOKEN": "MY_TOKEN"}
    }
  }
}
```

jupyter-mcp-extras also reads `JUPYTER_MCP_EXTRAS_ROOT`, `_RTC` (auto/on/off), `_KERNEL`, `_STATE_DIR` and `_MAX_OUTPUT_CHARS`. See README.md for details.

jupyter-mcp-server uses these environment variables:

### Required Environment Variables

```bash
JUPYTER_URL=http://localhost:8888       # Jupyter server URL
JUPYTER_TOKEN=MY_TOKEN                  # Authentication token
```

### Optional Environment Variables

```bash
DOCUMENT_ID=notebooks/analysis.ipynb    # Default notebook to open
ALLOW_IMG_OUTPUT=true                   # Enable image/plot outputs (default: true)
DOCUMENT_URL=http://localhost:8888      # Separate document server (if different)
RUNTIME_URL=http://localhost:8888       # Separate runtime server (if different)
DOCUMENT_TOKEN=token1                   # Separate document token (if different)
RUNTIME_TOKEN=token2                    # Separate runtime token (if different)
```

## Available Tools

### File & Kernel Management
- `list_files` — List files/directories in Jupyter filesystem
- `list_kernels` — List available and running kernels
- `connect_to_jupyter` — Connect to Jupyter server dynamically

### Notebook Lifecycle
- `use_notebook` — Connect to notebook, create new, or switch between notebooks
- `list_notebooks` — List all notebooks and their status
- `restart_notebook` — Restart kernel for a notebook
- `unuse_notebook` — Disconnect from notebook and release resources
- `read_notebook` — Read all cells (brief or detailed format)

### Cell Operations (Basic)
- `read_cell` — Read full content (metadata, source, outputs) of one cell
- `insert_cell` — Insert new code/markdown cell at position
- `delete_cell` — Delete cell at index
- `move_cell` — Move cell from one position to another
- `overwrite_cell_source` — Replace cell source entirely
- `edit_cell_source` — Surgical find-and-replace edits
- `execute_cell` — Execute cell with timeout, returns multimodal output
- `insert_execute_code_cell` — Insert + execute in one step
- `execute_code` — Execute code directly in kernel (supports magic commands)
- `clear_cell_output` — Clear one cell's outputs
- `use_notebook_by_name` — Switch the active notebook by name

### Notebook context *(extras)*
- `set_active_notebook` — Default notebook for extras tools that get no `path`
- `get_notebook_overview` — Every cell with its type, first line, defined/used variables, error and timing

### Extended tools *(extras)*

Every extended tool takes an optional `path`. Cell indices are 0-based, as in jupyter-mcp-server.

**Cell History & Tracking**
- `diff_cell` — Compare cell versions and show edit history
- `rollback_cell` — Restore cell to previous version

**Smart Search & Analysis**
- `find_cells` — Search cells by pattern, type, errors, or outputs
- `get_cell_dependencies` — Analyze variable dependencies between cells
- `get_affected_cells` — Find cells affected by changes
- `get_variable_flow` — Every cell that defines, mutates, uses or deletes a variable

**Batch Operations**
- `execute_cells` — Execute multiple cells in sequence
- `batch_edit_cells` — Edit multiple cells at once

**Output Filtering**
- `get_cell_output` — Get specific output types (images, HTML, etc.)
- `get_dataframe_output` — Extract pandas DataFrames from outputs

**Annotations & Flags**
- `annotate_cell` — Add notes/TODOs to cells
- `get_cell_annotations` — Get cell annotations
- `remove_annotation` — Delete one annotation
- `list_annotations` — All annotations in the notebook, filterable by type
- `flag_cell` — Mark cells for review
- `unflag_cell` — Clear a flag
- `list_flagged_cells` — List all flagged cells, highest priority first

**Execution Analytics**
- `get_cell_execution_time` — Get cell execution duration
- `get_slowest_cells` — Find performance bottlenecks
- `get_cell_memory_usage` — Get memory usage per cell

**Smart Insertion**
- `insert_cell_after_imports` — Insert after import statements
- `insert_cell_before_plots` — Insert before visualizations
- `insert_cleanup_cell` — Add cleanup code for temp variables

**Cell Templates**
- `insert_dataframe_inspect_cell` — Add DataFrame inspection code
- `insert_plot_cell` — Add plotting code (line/bar/scatter)
- `insert_error_handling_cell` — Wrap cell in try/except

**Kernel Inspection**
- `list_kernel_variables` — List all kernel variables
- `get_variable_info` — Get variable type, size, shape
- `get_variable_value` — Get variable value
- `check_cell_variables` — Check for undefined variables

**Validation & Testing**
- `validate_notebook` — Check for errors, undefined vars, execution issues
- `check_reproducibility` — Test if notebook runs cleanly from top to bottom
- `compare_cell_outputs` — Compare outputs between runs (`run_id`, `"latest"`, `"current"`, `"baseline:<name>"`)
- `list_runs` — Recorded runs and saved baselines
- `save_cell_output_baseline` — Save output for regression testing
- `compare_with_baseline` — Compare current output with baseline

**Magic Commands**
- `timeit_cell` — Execute cell with %%timeit
- `profile_cell` — Execute cell with %%prun profiler
- `debug_cell` — Run the cell once and return a snapshot of local variables at a breakpoint line or at the line that raised (not an interactive debugger)

**Refactoring**
- `extract_to_function` — Extract cell code into reusable function
- `merge_cells` — Merge multiple cells into one
- `split_cell` — Split cell at specific line

**Section Management**
- `list_sections` — List all markdown section headers
- `get_section_cells` — Get cells belonging to a section
- `execute_section` — Execute all cells in a section
- `insert_section_header` — Insert markdown section header

## LaTeX & PDF *(extras)*
- `notebook_to_latex` — Convert notebook to LaTeX source
- `notebook_to_pdf` — Direct notebook to PDF export
- `compile_latex` — Compile .tex file to PDF
- `latex_validate` — Validate LaTeX syntax
- `latex_edit` — Edit LaTeX source files
- `latex_create` — Create new LaTeX document from template
- `latex_insert_figure` — Insert figures into LaTeX
- `latex_insert_table` — Insert tables into LaTeX
- `pdf_merge` — Merge multiple PDFs
- `pdf_extract_pages` — Extract pages from PDF
- `pdf_metadata` — Get/set PDF metadata
- `list_design_templates` — List the professional design templates
- `apply_design_template` — Apply a design template (beamer-semantic, ieee-paper, technical-report, …)

### JupyterLab integration (jupyter-mcp-server, only when it runs as a JupyterLab extension with jupyter-mcp-tools)
- `notebook_run-all-cells`, `notebook_get-selected-cell`

## Prompts

- `jupyter-cite` — Cite specific cells from notebook (like @ in IDEs)

## Tool Documentation

- **Basic Tools:** See [tools.md](./references/tools.md) for complete API reference
- **Extended tools:** See [advanced-features.md](./references/advanced-features.md) for the 48 extras notebook tools
- **LaTeX & PDF Export:** See [latex-pdf-extension.md](./references/latex-pdf-extension.md) for the 13 LaTeX/PDF tools
- **LaTeX Design Guide:** See [latex-design-guide.md](./references/latex-design-guide.md) for typography and styling

## Usage Pattern

### 1. Start Jupyter Server

```bash
jupyter lab --port 8888 --IdentityProvider.token MY_TOKEN
```

### 2. Spawn ACP Agent with MCP

Use `sessions_spawn` with `runtime="acp"` and configure MCP in the agent's config.

Example for Cursor/Codex:

```bash
# In agent config (e.g., ~/.codex/config.json or cursor settings)
{
  "mcpServers": {
    "jupyter": {
      "command": "uvx",
      "args": ["jupyter-mcp-server@latest"],
      "env": {
        "JUPYTER_URL": "http://localhost:8888",
        "JUPYTER_TOKEN": "MY_TOKEN",
        "ALLOW_IMG_OUTPUT": "true"
      }
    }
  }
}
```

### 3. Agent Instructions

Provide clear context to the agent:

```
You have access to a Jupyter notebook server via MCP.

Current notebook: notebooks/analysis.ipynb

Tasks:
1. Read all cells to understand current state
2. Fix the bug in cell 5 (NameError on variable 'df')
3. Execute cells 5-8 to verify the fix
4. Add a new cell at the end with a summary plot

Use these tools:
- read_notebook() to see all cells
- edit_cell_source() for surgical edits
- execute_cell() to run and check outputs
- insert_execute_code_cell() to add new code
```

## Best Practices

### For Agents

1. **Read before writing** — Always `read_notebook()` or `read_cell()` first
2. **Surgical edits** — Use `edit_cell_source()` for small fixes, not `overwrite_cell_source()`
3. **Execute to verify** — Run `execute_cell()` after changes to catch errors
4. **Context awareness** — Read surrounding cells to understand data flow
5. **Multimodal outputs** — Check for images/plots in cell outputs
6. **Use advanced features** — Leverage `find_cells()`, `validate_notebook()`, `check_cell_variables()` for smart workflows
7. **Track dependencies** — Use `get_cell_dependencies()` before refactoring
8. **Profile performance** — Use `get_slowest_cells()` and `timeit_cell()` to optimize
9. **Validate before commit** — Run `check_reproducibility()` to ensure clean execution
10. **Annotate complex logic** — Use `annotate_cell()` for future reference

### For Prompts

1. **Break down tasks** — Split complex workflows into steps
2. **Provide context** — Mention installed packages, dataset fields, current directory
3. **Set expectations** — Clarify what "done" looks like
4. **Iterate** — Let agent read → edit → execute → verify in loops
5. **Use sections** — Reference notebook sections for large notebooks
6. **Request validation** — Ask agent to run `validate_notebook()` at the end

### For Error Handling

- Always set `timeout` on `execute_cell()` (default 30s)
- Check `success` field in execution results
- Parse `error.ename`, `error.evalue`, `error.traceback` for debugging
- Use `check_cell_variables()` to catch undefined variable errors early
- Flag problematic cells with `flag_cell()` for review

## Security Notes

1. **Arbitrary code execution** — Agents can run any Python code in your kernel
2. **User consent required** — Review agent actions before execution
3. **Token protection** — Never expose `JUPYTER_TOKEN` in logs/commits
4. **Filesystem access** — MCP server inherits Jupyter's filesystem permissions

## Troubleshooting

### Connection Issues

```bash
# Test Jupyter API manually
curl -H "Authorization: token MY_TOKEN" http://localhost:8888/api

# Check if jupyter-mcp-server can connect
uvx jupyter-mcp-server@latest --help
```

### Auto-save Not Working

- Verify `jupyter-collaboration` is installed: `pip show jupyter-collaboration`
- Check JupyterLab version: `jupyter lab --version` (should be 4.4.1+)
- Restart JupyterLab server

### Image Outputs Not Showing

- Set `ALLOW_IMG_OUTPUT=true`
- Ensure agent/client supports multimodal (e.g., Gemini 2.5 Pro, Claude with vision)
- Check MCP client can parse base64 image data

## References

- [jupyter-mcp-server GitHub](https://github.com/datalayer/jupyter-mcp-server)
- [Official Documentation](https://jupyter-mcp-server.datalayer.tech/)
- [MCP Specification](https://modelcontextprotocol.io/)
- [Tools Reference](https://jupyter-mcp-server.datalayer.tech/tools)

## Example: Spawn Codex with Jupyter MCP

```python
# In OpenClaw session
sessions_spawn(
    runtime="acp",
    task="Fix the data cleaning bug in notebooks/analysis.ipynb cell 5",
    mode="run",
    # Agent will use MCP config from its own settings
    # Make sure Codex/Cursor has jupyter MCP server configured
)
```

## Example: Manual Test (without agent)

```bash
# Start Jupyter
jupyter lab --port 8888 --IdentityProvider.token test123

# In another terminal, test MCP server
export JUPYTER_URL=http://localhost:8888
export JUPYTER_TOKEN=test123
export ALLOW_IMG_OUTPUT=true

uvx jupyter-mcp-server@latest
# Server will start and wait for MCP client connections
```

---

**Version:** 2.0.0 — 19 jupyter-mcp-server tools + 61 jupyter-mcp-extras tools
**Last Updated:** 2026-12-20
