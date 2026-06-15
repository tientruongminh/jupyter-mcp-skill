# LaTeX Design Guide - Professional Typography & Styling

> Integrated design principles from `beamer-slide`, `latex-writer`, and `latex-studio` skills

---

## Design Philosophy

LaTeX documents should be:
- **Readable** - Clear hierarchy, proper contrast, appropriate font sizes
- **Professional** - Industry-standard templates, consistent styling
- **Accessible** - WCAG AA compliant, colorblind-safe palettes
- **Purposeful** - Every element earns its place

---

## 1. Typography Rules

### Font Sizes (from beamer-slide)

```latex
% Strict hierarchy
\title{20-24pt}           % Document/section titles
\textbf{normal}           % Key findings, theorems
normal size               % Body text
\small                    % Labels, captions (minimum)
% NEVER use \tiny for user-facing content
```

**Rules:**
- **10pt base** for presentations (not 11pt/12pt - causes sparse layouts)
- **12pt base** for papers (IEEE/ACM standard)
- Minimum readable: `\small` (10pt at 12pt base, 8pt at 10pt base)
- Use font weight (`\textbf`) before shrinking size

### Font Families

```latex
% Professional combinations
\usepackage{mathptmx}      % Times-like (classic academic)
\usepackage{helvet}        % Helvetica (clean modern)
\usepackage{palatino}      % Palatino (elegant)

% Math fonts
\usepackage{amsmath,amssymb,amsthm}
\usepackage{mathtools}     % Extended math tools
\usepackage{stmaryrd}      % Double brackets \llbracket
```

---

## 2. Color System

### Semantic Colors (beamer-slide standard)

```latex
% Base palette - colorblind safe
\definecolor{positive}{HTML}{0173B2}    % Blue - correct, advantage
\definecolor{negative}{HTML}{DE8F05}    % Orange - limitation, caution
\definecolor{emphasis}{HTML}{029E73}    % Green - highlight, key finding
\definecolor{neutral}{gray}{0.55}       % Gray - de-emphasized context
\definecolor{cbPurple}{HTML}{CC78BC}    % Purple - additional accent

% Convenience macros
\newcommand{\pos}[1]{\textcolor{positive}{#1}}
\newcommand{\con}[1]{\textcolor{negative}{#1}}
\newcommand{\HL}[1]{\textcolor{emphasis}{#1}}
```

### Professional Color Schemes (latex-studio)

```latex
% Academic blue (default)
\definecolor{primary}{RGB}{30, 60, 114}      % Deep blue
\definecolor{secondary}{RGB}{100, 100, 100}  % Neutral gray

% Corporate (alternative)
\definecolor{primary}{RGB}{0, 115, 207}      % Bright blue
\definecolor{secondary}{RGB}{77, 77, 77}     % Dark gray

% Technical (alternative)
\definecolor{primary}{RGB}{51, 51, 51}       % Charcoal
\definecolor{secondary}{RGB}{0, 162, 162}    % Teal
```

### Contrast Standards

**WCAG AA Compliance:**
- Text-background contrast ratio ≥ 4.5:1
- Large text (≥18pt bold or ≥24pt) ≥ 3:1
- Test: https://webaim.org/resources/contrastchecker/

**Colorblind Safety:**
- ❌ Never use red+green for binary contrasts (8% of men affected)
- ✅ Use blue+orange (beamer-slide palette)
- ✅ Add texture/pattern for critical distinctions

---

## 3. Layout Principles

### Page Geometry

```latex
% Paper documents (latex-studio)
\usepackage[
    margin=2.5cm,
    headheight=14pt
]{geometry}

% Presentations (beamer-slide)
\documentclass[aspectratio=169,10pt]{beamer}  % Always 16:9
```

### Columns Layout (beamer-slide rules)

```latex
% Two-column comparison
\begin{columns}[T]  % Always top-align
    \column{0.48\textwidth}
        Left content
    \column{0.48\textwidth}
        Right content
\end{columns}
% Leave 0.04 gap between columns

% Figure + text
\begin{columns}[T]
    \column{0.50\textwidth}
        \includegraphics[width=\textwidth]{fig.pdf}
    \column{0.45\textwidth}
        Explanation text
\end{columns}
% 0.05 gap

% Three columns (rare, only for short items)
\begin{columns}[T]
    \column{0.30\textwidth}
        Item 1
    \column{0.30\textwidth}
        Item 2
    \column{0.30\textwidth}
        Item 3
\end{columns}

% NEVER nest columns inside columns
```

### Headers & Footers (latex-studio)

```latex
\usepackage{fancyhdr}
\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small\color{secondary}Document Title}
\fancyhead[R]{\small\color{secondary}\today}
\fancyfoot[C]{\thepage}
\renewcommand{\headrulewidth}{0.4pt}
\renewcommand{\footrulewidth}{0pt}
```

---

## 4. Content Density Rules

### Maximum Content per Slide/Section (beamer-slide)

**Hard limits:**
- Max 2 colored boxes per slide
- Max 1 display equation OR 3 bullet items per box
- Max 10 lines of code per slide
- Every slide needs ≥1 substantive element (formula/diagram/table/theorem)

**Telegraphic style:**
- Keyword phrases, not full sentences
- Slides are speaker prompts, not manuscripts
- Exception: Framing sentences for definitions/transitions

### Box Overflow Prevention (beamer-slide)

```latex
% Boxes reduce effective width by ~15%, height by 12-16pt
% WRONG - will overflow:
\begin{alertblock}{Title}
    \[
        \text{Long equation here} \qquad \text{Another long part}
    \]
    Explanation text below
\end{alertblock}

% RIGHT - minimal content:
\begin{alertblock}{Title}
    \[
        \text{Equation only}
    \]
\end{alertblock}
Explanation text outside box (plain text)

% Or split into two boxes/slides
```

**Beamer suppresses overflow warnings inside blocks** → Always visually verify PDF!

---

## 5. Professional Templates

### Academic Paper (IEEE/ACM style - latex-writer)

```latex
\documentclass[conference]{IEEEtran}
\usepackage{cite}
\usepackage{amsmath,amssymb,amsfonts}
\usepackage{algorithmic}
\usepackage{graphicx}
\usepackage{textcomp}
\usepackage{xcolor}

\begin{document}

\title{Paper Title}
\author{
    \IEEEauthorblockN{Author Name}
    \IEEEauthorblockA{University Name\\
    Email: author@university.edu}
}
\maketitle

\begin{abstract}
Abstract text (150-250 words)
\end{abstract}

\begin{IEEEkeywords}
keyword1, keyword2, keyword3
\end{IEEEkeywords}

\section{Introduction}
...
\end{document}
```

### Technical Report (latex-studio)

```latex
\documentclass[12pt, a4paper]{article}
\usepackage[margin=2.5cm, headheight=14pt]{geometry}
\usepackage{amsmath, amssymb}
\usepackage{graphicx}
\usepackage{hyperref}
\usepackage{booktabs}
\usepackage{xcolor}
\usepackage{colortbl}
\usepackage{fancyhdr}

\definecolor{primary}{RGB}{30, 60, 114}
\definecolor{secondary}{RGB}{100, 100, 100}

\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\small\color{secondary}Document Title}
\fancyfoot[C]{\thepage}

\title{\color{primary}\textbf{Report Title}}
\author{Author Name}
\date{\today}

\begin{document}
\maketitle
\begin{abstract}
Abstract
\end{abstract}
\tableofcontents
\newpage

\section{Introduction}
...
\end{document}
```

### Beamer Presentation (beamer-slide reference)

```latex
\documentclass[aspectratio=169,10pt]{beamer}

\usetheme{Madrid}
\usecolortheme{default}
\setbeamertemplate{navigation symbols}{}
\setbeamertemplate{footline}[frame number]

\usepackage{amsmath,amssymb,amsthm,booktabs,mathtools}
\usepackage{stmaryrd}
\usepackage{graphicx}
\usepackage{hyperref}
\usepackage{tikz}
\usetikzlibrary{arrows.meta,positioning,decorations.pathreplacing}

% Semantic colors
\definecolor{positive}{HTML}{0173B2}
\definecolor{negative}{HTML}{DE8F05}
\definecolor{emphasis}{HTML}{029E73}
\definecolor{neutral}{gray}{0.55}
\definecolor{cbPurple}{HTML}{CC78BC}

\newcommand{\pos}[1]{\textcolor{positive}{#1}}
\newcommand{\con}[1]{\textcolor{negative}{#1}}
\newcommand{\HL}[1]{\textcolor{emphasis}{#1}}

\title{Presentation Title}
\author{Presenter: [Name]}
\institute{[University]}
\date{\today}

\begin{document}

\frame{\titlepage}

\begin{frame}{Outline}
    \tableofcontents
\end{frame}

\section{Introduction}
\begin{frame}{Motivation}
    \begin{itemize}
        \item Why this problem matters
        \item Current limitations
        \item Our approach
    \end{itemize}
\end{frame}

...

\end{document}
```

### CV/Resume (latex-writer moderncv)

```latex
\documentclass[11pt,a4paper,sans]{moderncv}
\moderncvstyle{banking}  % or 'casual', 'classic', 'oldstyle'
\moderncvcolor{blue}     % or 'orange', 'green', 'red', 'purple', 'grey', 'black'

\usepackage[scale=0.75]{geometry}

\name{First Name}{Last Name}
\title{Software Engineer}
\address{Street}{City, Country}
\phone[mobile]{+1~(234)~567~890}
\email{name@email.com}
\social[linkedin]{linkedin-profile}
\social[github]{github-username}

\begin{document}
\makecvtitle

\section{Education}
\cventry{2020--2024}{PhD in Computer Science}{University Name}{City}{}{}

\section{Experience}
\cventry{2024--Present}{Senior Engineer}{Company Name}{City}{}{
    \begin{itemize}
        \item Achievement 1
        \item Achievement 2
    \end{itemize}
}

\section{Skills}
\cvitem{Languages}{Python, C++, Java}
\cvitem{Frameworks}{TensorFlow, PyTorch}

\end{document}
```

---

## 6. Tables & Figures

### Professional Tables (latex-studio + booktabs)

```latex
\usepackage{booktabs}
\usepackage{colortbl}

% Colored header table
\begin{table}[h]
\centering
\renewcommand{\arraystretch}{1.3}
\begin{tabular}{lcc}
\toprule
\rowcolor{primary}
\textcolor{white}{\textbf{Method}} & 
\textcolor{white}{\textbf{Accuracy}} & 
\textcolor{white}{\textbf{Time (ms)}} \\
\midrule
Baseline & 85.2\% & 120 \\
Proposed & \textbf{92.5\%} & 95 \\
\bottomrule
\end{tabular}
\caption{Performance comparison}
\label{tab:results}
\end{table}

% Clean booktabs style (no vertical lines)
\begin{table}[h]
\centering
\begin{tabular}{@{}lrrr@{}}
\toprule
Model & Param (M) & FLOPs (G) & Acc (\%) \\
\midrule
ResNet-50 & 25.6 & 4.1 & 76.2 \\
EfficientNet & 5.3 & 0.4 & 77.1 \\
\bottomrule
\end{tabular}
\caption{Model efficiency}
\end{table}
```

### Figure Best Practices

```latex
% Single figure
\begin{figure}[htbp]
\centering
\includegraphics[width=0.8\textwidth]{figure.pdf}
\caption{Caption describing the figure}
\label{fig:example}
\end{figure}

% Multiple subfigures
\usepackage{subcaption}
\begin{figure}[htbp]
\centering
\begin{subfigure}{0.48\textwidth}
    \includegraphics[width=\textwidth]{fig1.pdf}
    \caption{First subfigure}
\end{subfigure}
\hfill
\begin{subfigure}{0.48\textwidth}
    \includegraphics[width=\textwidth]{fig2.pdf}
    \caption{Second subfigure}
\end{subfigure}
\caption{Overall caption}
\label{fig:multi}
\end{figure}

% Figure formats priority:
% 1. PDF (vector - best for diagrams/plots)
% 2. SVG (convert to PDF via pdf2svg)
% 3. PNG (raster - only for photos)
% Never use JPEG for technical content (compression artifacts)
```

---

## 7. Math Typesetting

### Display Math

```latex
% Single equation
\[
    E = mc^2
\]

% Numbered equation
\begin{equation}
    \nabla \times \mathbf{B} = \mu_0 \mathbf{J}
    \label{eq:maxwell}
\end{equation}

% Multi-line alignment
\begin{align}
    f(x) &= x^2 + 2x + 1 \\
         &= (x+1)^2
\end{align}

% Cases
\[
    f(x) = \begin{cases}
        x^2 & \text{if } x \geq 0 \\
        -x^2 & \text{if } x < 0
    \end{cases}
\]
```

### Theorem Environments

```latex
% Beamer provides these out-of-the-box
\begin{theorem}[Fundamental Theorem]
    Statement of the theorem.
\end{theorem}

\begin{proof}
    Proof steps here.
\end{proof}

\begin{definition}
    Definition content.
\end{definition}

\begin{lemma}
    Lemma statement.
\end{lemma}

\begin{example}
    Worked example (required within 2 slides of definition).
\end{example}
```

---

## 8. Code & Algorithms

### Listings (beamer-slide rules)

```latex
\usepackage{listings}

\lstset{
    basicstyle=\ttfamily\small,
    keywordstyle=\bfseries\color{positive},
    commentstyle=\color{neutral},
    stringstyle=\color{emphasis},
    showstringspaces=false,
    numbers=left,
    numberstyle=\tiny\color{neutral},
    breaklines=true,
    frame=single,
    escapeinside={(*@}{@*)}  % For highlights
}

\begin{lstlisting}[language=Python]
def train_model(data, epochs=10):
    """Train the neural network"""
    for epoch in range(epochs):
        loss = compute_loss(data)  (*@\colorbox{emphasis!20}{key line}@*)
        optimizer.step()
\end{lstlisting}

% Max 10 lines per slide
% Highlight key lines with escapeinside + \colorbox
```

### Algorithms (algorithm2e)

```latex
\usepackage[ruled,lined]{algorithm2e}
\SetAlgoLined
\DontPrintSemicolon

\begin{algorithm}[H]
\caption{Gradient Descent}
\KwIn{Learning rate $\alpha$, initial weights $\mathbf{w}_0$}
\KwOut{Optimized weights $\mathbf{w}^*$}
Initialize $\mathbf{w} \gets \mathbf{w}_0$\;
\While{not converged}{
    Compute gradient $\nabla L(\mathbf{w})$\;
    Update $\mathbf{w} \gets \mathbf{w} - \alpha \nabla L(\mathbf{w})$\;
}
\Return $\mathbf{w}$
\end{algorithm}
```

---

## 9. References & Citations

### Bibliography (beamer-slide requirement)

```latex
% Second-to-last slide must be References
\begin{frame}[allowframebreaks]{References}
\small
\begin{thebibliography}{9}
\bibitem{paper1}
    Author A, Author B.
    \textit{Paper Title}.
    Conference/Journal, Year.
    
\bibitem{paper2}
    Author C.
    \textit{Book Title}.
    Publisher, Year.
\end{thebibliography}
\end{frame}

\begin{frame}
\centering
\Huge Thank You!
\end{frame}

% Backup slides after Thank You
\appendix
\begin{frame}{Backup Slides}
\end{frame}

\begin{frame}{Detailed Proof}
...
\end{frame}
```

### BibTeX (papers)

```latex
\bibliographystyle{IEEEtran}
\bibliography{references}

% references.bib:
@article{smith2020,
    author = {Smith, John and Doe, Jane},
    title = {Paper Title},
    journal = {Journal Name},
    year = {2020},
    volume = {10},
    pages = {1--10}
}
```

---

## 10. Compilation Workflow

### Recommended Engines

```bash
# Presentations & Unicode support (beamer-slide standard)
xelatex document.tex

# Papers with BibTeX
pdflatex document.tex
bibtex document
pdflatex document.tex
pdflatex document.tex  # Run twice for references

# Modern Unicode + BibTeX
lualatex document.tex
```

### Quality Checks

```bash
# Check for warnings
xelatex document.tex | grep -i "warning\|overfull\|underfull"

# Visual verification (required for box overflow)
open document.pdf  # macOS
xdg-open document.pdf  # Linux

# Get PDF info
pdfinfo document.pdf
```

---

## 11. Design Review Checklist

### Before Finalizing

- [ ] **Typography**
  - [ ] Font sizes follow hierarchy (no `\tiny`)
  - [ ] Contrast ratio ≥ 4.5:1
  - [ ] Math symbols render correctly
  
- [ ] **Color**
  - [ ] Uses semantic color palette
  - [ ] Colorblind-safe (no red+green)
  - [ ] Max 3-5 colors total
  
- [ ] **Layout**
  - [ ] No box overflow (visually verified)
  - [ ] Max 2 colored boxes per slide
  - [ ] Column widths sum to < 1.0
  
- [ ] **Content**
  - [ ] Every slide has ≥1 substantive element
  - [ ] Worked examples within 2 slides of definitions
  - [ ] References slide included
  - [ ] Backup slides for Q&A
  
- [ ] **Code Quality**
  - [ ] Compiles without errors
  - [ ] Zero overfull/underfull warnings (except intentional)
  - [ ] PDF renders correctly on target device

---

## 12. Template Selection Matrix

| Document Type | Template | Skill Source | When to Use |
|---------------|----------|--------------|-------------|
| Conference Paper | IEEEtran | latex-writer | IEEE/ACM submissions |
| Journal Article | elsarticle | latex-writer | Elsevier journals |
| Technical Report | article + fancyhdr | latex-studio | Internal documentation |
| Thesis | book + CTeX | latex-writer | Chinese university thesis |
| CV/Resume | moderncv | latex-writer | Job applications |
| Presentation | beamer + semantic colors | beamer-slide | Academic talks |
| Poster | beamerposter | - | Conference posters |

---

## 13. Common Pitfalls & Fixes

### Problem: Blurry figures
**Cause:** Using PNG for diagrams/plots  
**Fix:** Use PDF (vector) format. Convert: `matplotlib.savefig('fig.pdf')`

### Problem: Math symbols don't render
**Cause:** Missing packages  
**Fix:** Add `\usepackage{amsmath,amssymb,stmaryrd}`

### Problem: Chinese characters show as boxes
**Cause:** Missing CJK support  
**Fix:** Use XeLaTeX + `\usepackage{xeCJK}` + `\setCJKmainfont{SimSun}`

### Problem: Code overflows slide width
**Cause:** Long lines in `\lstlisting`  
**Fix:** Enable `breaklines=true` in `\lstset{}`, or manually break at 60-70 chars

### Problem: Table too wide
**Cause:** Too many columns or long content  
**Fix:** Rotate table (`\usepackage{rotating}`, `\begin{sidewaystable}`) or use `\small`/abbreviations

### Problem: Equations overflow inside alertblock
**Cause:** Box padding reduces width by ~15%  
**Fix:** Move equation outside box, or break into multiple lines with `align`

---

## Resources

- **beamer-slide**: `/root/.openclaw/workspace/skills/beamer-slide/SKILL.md`
- **latex-writer**: `/root/.openclaw/workspace/skills/latex-writer/SKILL.md`
- **latex-studio**: `/root/.openclaw/workspace/skills/latex-studio/SKILL.md`
- **WCAG Contrast Checker**: https://webaim.org/resources/contrastchecker/
- **LaTeX Font Catalogue**: https://tug.org/FontCatalogue/
- **Comprehensive LaTeX Symbol List**: https://www.ctan.org/tex-archive/info/symbols/comprehensive/
