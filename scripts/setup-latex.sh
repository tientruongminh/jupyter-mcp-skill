#!/bin/bash
# Prepare the LaTeX/PDF tools of jupyter-mcp-extras.
# The tools pick an engine in this order: tectonic, xelatex, lualatex, pdflatex.
# Tectonic is the smallest option: one binary that downloads only the packages a document needs.

set -euo pipefail

found=""
for engine in tectonic xelatex lualatex pdflatex; do
    if command -v "$engine" >/dev/null 2>&1; then
        found="$engine"
        break
    fi
done

if [[ -n "$found" ]]; then
    echo "LaTeX engine found: $found ($(command -v "$found"))"
else
    echo "No LaTeX engine found. Installing tectonic..."
    if [[ "$OSTYPE" == "darwin"* ]] && command -v brew >/dev/null 2>&1; then
        brew install tectonic
    elif [[ "$OSTYPE" == "linux-gnu"* ]]; then
        mkdir -p "$HOME/.local/bin"
        (cd "$HOME/.local/bin" && curl --proto '=https' --tlsv1.2 -fsSL https://drop-sh.fullyjustified.net | sh)
        echo "Installed $HOME/.local/bin/tectonic"
        case ":$PATH:" in
            *":$HOME/.local/bin:"*) ;;
            *) echo "Add $HOME/.local/bin to PATH, and to the env of the MCP server entry, so the tools can find tectonic." ;;
        esac
    else
        echo "Unsupported OS. Install tectonic (https://tectonic-typesetting.github.io) or a TeX distribution manually."
        exit 1
    fi
fi

echo
echo "Checking Python packages..."
missing=()
for pkg in mistune pypdf nbconvert nbformat; do
    python3 -c "import $pkg" 2>/dev/null || missing+=("$pkg")
done
if [[ ${#missing[@]} -gt 0 ]]; then
    echo "Installing: ${missing[*]}"
    python3 -m pip install "${missing[@]}"
else
    echo "All Python packages present."
fi

echo
echo "Done. Test with: python3 scripts/latex-utils.py templates"
