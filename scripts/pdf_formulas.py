#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 4 - formula and special-character inventory.

The goal is fidelity, not semantics: every display-equation candidate is
kept verbatim (Unicode preserved: Greek letters, sub/superscripts, math
symbols), linked to its page/block, and paired with its printed equation
number when one exists.

Detection signals (from blocks.jsonl produced by pdf_extract.py):
* math-capable fonts (CM*, *Math*, Symbol, MT Extra, Cambria Math, STIX);
* high density of mathematical Unicode characters;
* a trailing "(n)" / "(n.m)" equation number on the same or an adjacent
  line;
* short, horizontally centered lines inside their column.

Usage:
    python pdf_formulas.py --blocks blocks.jsonl --out formulas.json
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, write_json

MATH_FONT_RE = re.compile(r"(cmmi|cmsy|cmex|cmr|math|symbol|mtextra|stix|"
                          r"cambria|eufm|msam|msbm|wasy)", re.I)
MATH_CHARS = set("∑∏∫∮√∂∇∞±∓×÷⋅≤≥≈≠≡∈∉⊂⊃⊆⊇∪∩∧∨¬∀∃→←↔⇒⇔αβγδεζηθικλμνξ"
                 "οπρστυφχψωΓΔΘΛΞΠΣΥΦΧΨΩ°′″†‡§ℓℏ⊙⊗⊕∝∼≅⌈⌉⌊⌋⟨⟩"
                 "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")
EQNUM_RE = re.compile(r"\(\s*(\d+(?:[.\-]\d+)*)\s*\)\s*$")


def math_density(text):
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if c in MATH_CHARS) / len(chars)


def detect(blocks):
    formulas = []
    for b in blocks:
        if b.get("kind") != "body":
            continue
        fonts = b.get("fonts") or []
        math_font = any(MATH_FONT_RE.search(f or "") for f in fonts)
        lines = [ln for ln in b["text"].split("\n") if ln.strip()]
        for i, ln in enumerate(lines):
            s = ln.strip()
            dens = math_density(s)
            eqm = EQNUM_RE.search(s)
            centered = False
            if b.get("bbox") and len(s) <= 60 and len(lines) <= 3:
                centered = True  # short line in a small block: display-math-like
            if eqm or dens >= 0.15 or (math_font and dens >= 0.05) \
                    or (math_font and centered):
                formulas.append({
                    "page": b["page"],
                    "block_id": b["block_id"],
                    "line_index": i,
                    "equation_number": eqm.group(1) if eqm else None,
                    "text_verbatim": s,
                    "signals": {
                        "math_font": math_font,
                        "math_char_density": round(dens, 3),
                        "has_equation_number": bool(eqm),
                    },
                })
    return formulas


def inventory_chars(blocks):
    """Special-character inventory: which non-ASCII symbols appear where,
    so the agent can verify fidelity instead of assuming."""
    from collections import defaultdict
    seen = defaultdict(list)
    for b in blocks:
        if b.get("kind") not in ("body", "footnote"):
            continue
        for c in b["text"]:
            if ord(c) > 127 and not c.isspace():
                if len(seen[c]) < 3:
                    seen[c].append("p%d/%s" % (b["page"], b["block_id"]))
    return {c: locs for c, locs in sorted(seen.items())}


def main(argv):
    blocks_path = out = None
    for i, a in enumerate(argv):
        if a == "--blocks" and i + 1 < len(argv):
            blocks_path = argv[i + 1]
        if a == "--out" and i + 1 < len(argv):
            out = argv[i + 1]
    if not blocks_path:
        eprint("usage: python pdf_formulas.py --blocks blocks.jsonl "
               "--out formulas.json")
        return 2
    blocks = []
    with open(blocks_path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                blocks.append(json.loads(line))
    formulas = detect(blocks)
    result = {
        "n_formula_candidates": len(formulas),
        "formulas": formulas,
        "special_characters": inventory_chars(blocks),
        "status": "ok",
        "notes": ["candidates are heuristic; verify against the page image "
                  "before quoting a formula in an answer"],
    }
    if out:
        write_json(out, result)
        eprint("[formulas] %d candidates, %d distinct special chars -> %s"
               % (len(formulas), len(result["special_characters"]), out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
