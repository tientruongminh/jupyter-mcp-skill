# Jupyter MCP Skill

**Version:** 2.0.0
**Status:** 80 working tools across two MCP servers, covered by tests

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![GitHub](https://img.shields.io/badge/GitHub-jupyter--mcp--skill-blue)](https://github.com/tientruongminh/jupyter-mcp-skill)

## Overview

This skill lets an AI agent read, edit, run, analyse and export Jupyter notebooks through the Model Context Protocol (MCP). It uses two servers together:

| Server | Tools | What it gives the agent |
|--------|------:|-------------------------|
| [`jupyter-mcp-server`](https://github.com/datalayer/jupyter-mcp-server) (Datalayer, upstream) | 19 | Open notebooks; read, insert, edit, move, delete and run cells; run code in the kernel |
| **`jupyter-mcp-extras`** (this repo, `src/jupyter_mcp_extras`) | 61 | Edit history and rollback, search, variable dependencies, batch runs and edits, output and DataFrame extraction, annotations and flags, timing and memory, kernel variable inspection, validation, reproducibility checks, run comparison and baselines, timeit/profile/debug, refactoring, sections, LaTeX/PDF export |

Both servers connect to the same Jupyter server and share the notebook's kernel. That kernel is the session `/api/sessions` binds to the notebook path. A variable defined by one server's `execute_cell` is visible to the other server's `get_variable_info`.

`jupyter-mcp-extras` also runs **without a Jupyter server**. In that mode it works on `.ipynb` files on disk and starts its own local kernel for each notebook.

## Quick Start

```bash
# 1. Jupyter with real-time collaboration (live edits show up in open browser tabs)
pip install jupyterlab jupyter-collaboration ipykernel
jupyter lab --port 8888 --IdentityProvider.token MY_TOKEN

# 2. Check the connection
JUPYTER_URL=http://localhost:8888 JUPYTER_TOKEN=MY_TOKEN bash scripts/test-connection.sh
```

Register both servers in the MCP client (Claude Code, Claude Desktop, Cursor, Codex, Windsurf):

```json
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
    },
    "jupyter-extras": {
      "command": "uvx",
      "args": [
        "--from", "jupyter-mcp-extras[remote] @ git+https://github.com/tientruongminh/jupyter-mcp-skill",
        "jupyter-mcp-extras"
      ],
      "env": {
        "JUPYTER_URL": "http://localhost:8888",
        "JUPYTER_TOKEN": "MY_TOKEN"
      }
    }
  }
}
```

For Claude Code:

```bash
claude mcp add jupyter-extras -e JUPYTER_URL=http://localhost:8888 -e JUPYTER_TOKEN=MY_TOKEN -- \
  uvx --from "jupyter-mcp-extras[remote] @ git+https://github.com/tientruongminh/jupyter-mcp-skill" jupyter-mcp-extras
```

To use files only, with no Jupyter server, leave `JUPYTER_URL` unset and set `JUPYTER_MCP_EXTRAS_ROOT` to the folder that holds the notebooks.

## jupyter-mcp-extras configuration

| Variable | Default | Meaning |
|----------|---------|---------|
| `JUPYTER_URL`, `JUPYTER_TOKEN` | unset (= local file mode) | Jupyter server for both documents and kernels |
| `DOCUMENT_URL` / `DOCUMENT_TOKEN`, `RUNTIME_URL` / `RUNTIME_TOKEN` | `JUPYTER_URL` / `JUPYTER_TOKEN` | Separate document and kernel servers, the same as in jupyter-mcp-server |
| `DOCUMENT_ID` | unset | Default notebook path |
| `JUPYTER_MCP_EXTRAS_ROOT` | current directory | Notebook folder in local file mode |
| `JUPYTER_MCP_EXTRAS_RTC` | `auto` | `auto`: edit through real-time collaboration when the server has it, otherwise use the Contents API; `on`: require RTC; `off`: always use the Contents API |
| `JUPYTER_MCP_EXTRAS_KERNEL` | `python3` | Kernel used when a notebook has no kernelspec |
| `JUPYTER_MCP_EXTRAS_STATE_DIR` | `~/.local/state/jupyter-mcp-extras` | Edit history, recorded runs and output baselines |
| `JUPYTER_MCP_EXTRAS_MAX_OUTPUT_CHARS` | `20000` | Size limit for text returned by a tool |

Command-line options: `--transport stdio|sse|streamable-http`, `--host`, `--port` (4041), `--list-tools`, `--version`.

## Tool reference

- [tools.md](./references/tools.md) — the 19 upstream jupyter-mcp-server tools
- [advanced-features.md](./references/advanced-features.md) — the 48 notebook tools in jupyter-mcp-extras
- [latex-pdf-extension.md](./references/latex-pdf-extension.md) — the 13 LaTeX/PDF tools in jupyter-mcp-extras
- [latex-design-guide.md](./references/latex-design-guide.md), [latex-examples.md](./references/latex-examples.md) — design templates and examples
- [examples.md](./references/examples.md) — agent workflows
- [SKILL.md](./SKILL.md) — the skill file agents load

## How the extras work

- **Edits** go through the Jupyter real-time collaboration model when it is available, so open JupyterLab tabs update live. Otherwise they go through the Contents API. In local mode they write the `.ipynb` file directly.
- **Cell history:** each tool call records the source of every cell, keyed by cell id. Edits made by jupyter-mcp-server or by a person in JupyterLab are picked up on the next extras call. `diff_cell` and `rollback_cell` work on that history.
- **Dependencies** (`get_cell_dependencies`, `get_affected_cells`, `validate_notebook`, …) come from static analysis of each cell's Python code. That analysis understands `%`/`%%` magics, comprehensions and function scopes.
- **Kernel inspection** (`list_kernel_variables`, `get_variable_info`, `get_cell_memory_usage`, `timeit_cell`, `profile_cell`, `debug_cell`) runs helper code inside the kernel through `user_expressions`. It adds no names to the user's namespace and no entries to the execution count or history.
- **`debug_cell` takes a snapshot; it is not an interactive debugger.** It runs the cell once and returns the local variables at a breakpoint line, or at the line that raised.
- **Runs** from `execute_cells`, `execute_section` and `check_reproducibility` are recorded with a `run_id`. `compare_cell_outputs` and `compare_with_baseline` compare outputs between runs, the current notebook and saved baselines.
- **`check_reproducibility`** runs the notebook top to bottom in a new, separate kernel and compares every cell's outputs with the saved ones. It does not touch the notebook unless `update_notebook=true`.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[remote,test]" jupyterlab jupyter-collaboration pandas matplotlib
.venv/bin/pytest                    # unit tests: real local kernels, no server needed
.venv/bin/pytest -m integration     # starts JupyterLab and tests both the RTC and the Contents API path
```

## Security

- **Arbitrary code runs in the kernel.** Agents can run any Python code with your user's permissions.
- Review agent actions before you let them run.
- Never put `JUPYTER_TOKEN` in logs or commits.

## Troubleshooting

- **Connection fails:** `curl -H "Authorization: token MY_TOKEN" http://localhost:8888/api`
- **Edits do not appear live in JupyterLab:** check `pip show jupyter-collaboration`, then restart JupyterLab.
- **"No running kernel":** open the notebook first with jupyter-mcp-server's `use_notebook`, or let an extras tool that runs code start one.
- **Images are not shown:** use a client and model that support images. `get_cell_output` returns the PNG as MCP image content.

## Resources

- [jupyter-mcp-server](https://github.com/datalayer/jupyter-mcp-server) · [documentation](https://jupyter-mcp-server.datalayer.tech/)
- [MCP specification](https://modelcontextprotocol.io/)
