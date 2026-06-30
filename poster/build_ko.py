# -*- coding: utf-8 -*-
"""Build the Korean companion PDF from main_ko.md.

Usage:  python3 build_ko.py && tectonic main_ko.tex
Minimal Markdown -> XeLaTeX; math unicode -> LaTeX math; Hangul/Latin via
NanumBarunGothic (font path below; adjust for your machine if needed)."""
import re

HERE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
SRC = HERE + "/main_ko.md"
OUT = HERE + "/main_ko.tex"

UNI = {
    "𝓡": r"$\mathcal{R}$", "≥": r"$\geq$", "≤": r"$\leq$", "≠": r"$\neq$",
    "⊆": r"$\subseteq$", "⊇": r"$\supseteq$", "∩": r"$\cap$", "∪": r"$\cup$",
    "∖": r"$\setminus$", "⇔": r"$\Leftrightarrow$", "⇒": r"$\Rightarrow$",
    "∎": r"$\blacksquare$", "∀": r"$\forall$", "∃": r"$\exists$", "∈": r"$\in$",
    "∉": r"$\notin$", "∧": r"$\wedge$", "∨": r"$\vee$", "→": r"$\rightarrow$",
    "↦": r"$\mapsto$", "×": r"$\times$", "±": r"$\pm$", "≈": r"$\approx$",
    "μ": r"$\mu$", "ε": r"$\epsilon$", "τ": r"$\tau$", "−": r"$-$",
    "≡": r"$\equiv$", "∝": r"$\propto$", "∞": r"$\infty$",
}

def code_escape(s):
    s = s.replace("\\", r"\textbackslash{}")
    for a, b in [("&", r"\&"), ("%", r"\%"), ("#", r"\#"), ("_", r"\_"),
                 ("$", r"\$"), ("{", r"\{"), ("}", r"\}"), ("~", r"\textasciitilde{}"),
                 ("^", r"\textasciicircum{}"), (">", r"\textgreater{}"),
                 ("<", r"\textless{}")]:
        s = s.replace(a, b)
    for u, t in UNI.items():
        s = s.replace(u, t)
    return s

def esc(s):
    # escape LaTeX specials in plain text (no markup remains)
    s = s.replace("\\", r"\textbackslash{}")
    for a, b in [("&", r"\&"), ("%", r"\%"), ("#", r"\#"), ("_", r"\_"),
                 ("$", r"\$"), ("{", r"\{"), ("}", r"\}"), ("~", r"\textasciitilde{}"),
                 ("^", r"\textasciicircum{}")]:
        s = s.replace(a, b)
    return s

def plain(s):
    """escape + unicode map (for bold/italic inner content, no nested markup)."""
    s = esc(s)
    for u, t in UNI.items():
        s = s.replace(u, t)
    return s

def inline(text):
    codes, bolds, ital = [], [], []
    # links [t](u) -> t  (do before code so code text inside link survives)
    text = re.sub(r"\[(.+?)\]\((.+?)\)", lambda m: m.group(1), text)
    # code spans
    text = re.sub(r"`(.+?)`", lambda m: codes.append(m.group(1)) or ("@@C%d@@" % (len(codes)-1)), text)
    # bold
    text = re.sub(r"\*\*(.+?)\*\*", lambda m: bolds.append(m.group(1)) or ("@@B%d@@" % (len(bolds)-1)), text)
    # italic *...*
    text = re.sub(r"\*(.+?)\*", lambda m: ital.append(m.group(1)) or ("@@I%d@@" % (len(ital)-1)), text)
    # italic _..._ (word-bounded)
    text = re.sub(r"(?<!\w)_(.+?)_(?!\w)", lambda m: ital.append(m.group(1)) or ("@@I%d@@" % (len(ital)-1)), text)
    # escape remaining plain text, then unicode map
    text = esc(text)
    for u, t in UNI.items():
        text = text.replace(u, t)
    # reinsert, resolving nested placeholders (e.g. bold inside italic) to a fixpoint
    def rep(m):
        tok = m.group(0); kind = tok[2]; idx = int(tok[3:-2])
        if kind == "C":
            return r"\texttt{%s}" % code_escape(codes[idx])
        if kind == "B":
            return r"\textbf{%s}" % plain(bolds[idx])
        return r"\emph{%s}" % plain(ital[idx])
    pat = re.compile(r"@@[CBI]\d+@@")
    while pat.search(text):
        text = pat.sub(rep, text)
    return text

PREAMBLE = r"""\documentclass[10pt]{article}
\usepackage[a4paper,margin=2cm]{geometry}
\usepackage{fontspec}
\usepackage{amsmath,amssymb}
\usepackage{enumitem}
\setmainfont{NanumBarunGothic.ttf}[Path=/Users/jun/Library/Fonts/,
  BoldFont=NanumBarunGothicBold.ttf, AutoFakeSlant=0.15]
\setlist{leftmargin=1.4em,itemsep=2pt,topsep=2pt}
\setlength{\parindent}{0pt}\setlength{\parskip}{0.5em}\linespread{1.12}
\setcounter{secnumdepth}{0}
\begin{document}
"""

def main():
    lines = open(SRC, encoding="utf-8").read().split("\n")
    out = [PREAMBLE]
    in_list = False
    quote = []
    def flush_list():
        nonlocal in_list
        if in_list:
            out.append(r"\end{itemize}")
            in_list = False
    def flush_quote():
        if quote:
            out.append(r"\begin{quote}\small\itshape")
            for q in quote:
                out.append(inline(q) + r"\\")
            out.append(r"\end{quote}")
            quote.clear()
    for ln in lines:
        if ln.startswith("> "):
            flush_list()
            quote.append(ln[2:])
            continue
        else:
            flush_quote()
        if ln.startswith("# "):
            flush_list()
            out.append(r"\begin{center}{\Large\bfseries %s}\end{center}\vspace{0.5em}" % inline(ln[2:]))
        elif ln.startswith("## "):
            flush_list()
            out.append(r"\section*{%s}" % inline(ln[3:]))
        elif ln.startswith("- "):
            if not in_list:
                out.append(r"\begin{itemize}")
                in_list = True
            out.append(r"\item %s" % inline(ln[2:]))
        elif ln.strip() == "":
            flush_list()
            out.append("")
        else:
            flush_list()
            out.append(inline(ln))
    flush_quote(); flush_list()
    out.append(r"\end{document}")
    open(OUT, "w", encoding="utf-8").write("\n".join(out))
    print("wrote", OUT, "(%d lines)" % len(out))

main()
