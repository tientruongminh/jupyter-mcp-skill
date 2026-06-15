#!/bin/bash
# Setup LaTeX environment for Jupyter MCP skill

set -e

echo "🔧 Setting up LaTeX environment..."

# Check if LaTeX is installed
if ! command -v pdflatex &> /dev/null; then
    echo "❌ LaTeX not found. Installing..."
    
    if [[ "$OSTYPE" == "linux-gnu"* ]]; then
        # Ubuntu/Debian
        sudo apt-get update
        sudo apt-get install -y texlive-latex-base texlive-latex-extra texlive-fonts-recommended
    elif [[ "$OSTYPE" == "darwin"* ]]; then
        # macOS
        brew install --cask mactex
    else
        echo "⚠️ Unsupported OS. Please install LaTeX manually."
        exit 1
    fi
else
    echo "✅ LaTeX found: $(pdflatex --version | head -1)"
fi

# Check Python packages
echo ""
echo "📦 Checking Python dependencies..."

PACKAGES=("nbconvert" "pypdf2" "pylatex")
MISSING=()

for pkg in "${PACKAGES[@]}"; do
    if ! python3 -c "import ${pkg//-/_}" 2>/dev/null; then
        MISSING+=("$pkg")
    fi
done

if [ ${#MISSING[@]} -gt 0 ]; then
    echo "📥 Installing missing packages: ${MISSING[*]}"
    pip install "${MISSING[@]}"
else
    echo "✅ All Python packages installed"
fi

# Create template directory
TEMPLATE_DIR="$HOME/.jupyter/templates/latex"
mkdir -p "$TEMPLATE_DIR"
echo "✅ Created template directory: $TEMPLATE_DIR"

# Create basic templates
cat > "$TEMPLATE_DIR/article.tplx" << 'EOF'
\documentclass[11pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage{graphicx}
\usepackage{amsmath}
\usepackage{hyperref}
\usepackage{listings}
\usepackage{xcolor}

\definecolor{codegreen}{rgb}{0,0.6,0}
\definecolor{codegray}{rgb}{0.5,0.5,0.5}
\definecolor{codepurple}{rgb}{0.58,0,0.82}
\definecolor{backcolour}{rgb}{0.95,0.95,0.92}

\lstdefinestyle{mystyle}{
    backgroundcolor=\color{backcolour},
    commentstyle=\color{codegreen},
    keywordstyle=\color{magenta},
    numberstyle=\tiny\color{codegray},
    stringstyle=\color{codepurple},
    basicstyle=\ttfamily\footnotesize,
    breakatwhitespace=false,
    breaklines=true,
    captionpos=b,
    keepspaces=true,
    numbers=left,
    numbersep=5pt,
    showspaces=false,
    showstringspaces=false,
    showtabs=false,
    tabsize=2
}
\lstset{style=mystyle}

\title{{{TITLE}}}
\author{{{AUTHOR}}}
\date{\today}

\begin{document}
\maketitle
\tableofcontents
\newpage

{{CONTENT}}

\end{document}
EOF

cat > "$TEMPLATE_DIR/beamer.tplx" << 'EOF'
\documentclass{beamer}
\usetheme{Madrid}
\usecolortheme{default}
\usepackage[utf8]{inputenc}
\usepackage{graphicx}
\usepackage{listings}

\title{{{TITLE}}}
\author{{{AUTHOR}}}
\date{\today}

\begin{document}

\frame{\titlepage}

{{CONTENT}}

\end{document}
EOF

echo "✅ Created LaTeX templates"

# Test LaTeX installation
echo ""
echo "🧪 Testing LaTeX installation..."
cat > /tmp/test.tex << 'EOF'
\documentclass{article}
\begin{document}
Hello, LaTeX!
\end{document}
EOF

if pdflatex -interaction=nonstopmode -output-directory=/tmp /tmp/test.tex > /dev/null 2>&1; then
    echo "✅ LaTeX compilation test passed"
    rm -f /tmp/test.*
else
    echo "❌ LaTeX compilation test failed"
    exit 1
fi

echo ""
echo "🎉 LaTeX environment setup complete!"
echo ""
echo "Available engines:"
pdflatex --version | head -1
xelatex --version 2>/dev/null | head -1 || echo "  xelatex: not installed (optional)"
lualatex --version 2>/dev/null | head -1 || echo "  lualatex: not installed (optional)"
