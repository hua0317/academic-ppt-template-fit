#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 2 - section hierarchy, captions, footnotes and references.

Reads blocks.jsonl produced by pdf_extract.py and recovers the document
skeleton without inventing content:

* title / authors / affiliations zone (first page, largest fonts, before
  the abstract);
* abstract and keywords;
* numbered and unnumbered section headings with hierarchy levels
  (1, 1.1, 1.1.1 ... or font-size ranked), each linked to its block_id;
* figure / table captions (Figure 3:, Table II., 图 2, 表 1, ...);
* display-equation numbers ((1), (2.3), ...);
* footnote blocks;
* the references section with individual entries split by [n] / n. markers.

Usage:
    python pdf_structure.py --blocks <blocks.jsonl> --out <structure.json>

Every reported element carries page + block_id so it can be checked
against the PDF. Elements that cannot be identified are reported as
empty lists, never guessed.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, write_json

HEAD_NUM_RE = re.compile(
    r"^\s*((?:\d+|[IVXLCDM]+)(?:\.\d+){0,3})[.\)]?\s+(\S.{0,120})$")
HEAD_WORD_RE = re.compile(
    r"^\s*(abstract|摘要|keywords?|key\s*words|index\s*terms|关键词|introduction"
    r"|结论|conclusion[s]?|acknowledg\w*|致谢|references|参考文献|bibliography"
    r"|appendix|附录)\b", re.I)
CAPTION_RE = re.compile(
    r"^\s*(figure|fig\.?|table|tab\.?|algorithm|listing|图|表)\s*"
    r"([0-9IVXLCDM]+[\.\-]?[0-9]*)[\.:：]?", re.I)
EQNUM_RE = re.compile(r"\(\s*(\d+(?:[.\-]\d+)*)\s*\)\s*$")
REF_START_RE = re.compile(r"^\s*(\[\d+\]|\d+[.\)]\s)\s*\S")
REF_HEAD_RE = re.compile(r"^\s*(references|参考文献|bibliography)\s*$", re.I)


def load_blocks(path):
    blocks = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                blocks.append(json.loads(line))
    return blocks


def body_blocks(blocks):
    return sorted((b for b in blocks
                   if b["kind"] in ("body", "footnote") and b["order"] >= 0),
                  key=lambda b: (b["page"], b["order"]))


NUM_ONLY_RE = re.compile(r"^\s*(\d+(?:\.\d+){0,3})[.]?\s*$")
TITLE_OK_RE = re.compile(r"^[A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff]"
                         r"|[A-Za-z\u4e00-\u9fff].*[A-Za-z\u4e00-\u9fff]")


def _title_ok(title):
    """A heading title starts with a letter/CJK char and is not a bare
    operator or formula fragment ('C = ...' is math, not a heading)."""
    t = (title or "").strip()
    if len(t) < 2:
        return False
    return bool(TITLE_OK_RE.search(t))


def detect_headings(blocks, body_size):
    headings = []
    for b in blocks:
        if b["kind"] != "body":
            continue
        lines = [ln for ln in b["text"].split("\n") if ln.strip()]
        if not lines:
            continue
        first = lines[0].strip()
        level = None
        number = None
        title = None
        emph = (b["bold_frac"] >= 0.5
                or (body_size and b["size_max"] >= 1.15 * body_size))
        # publisher PDFs often split "1" and "Introduction" onto two
        # lines of one block; rejoin them before matching
        cand = first
        if len(lines) >= 2 and NUM_ONLY_RE.match(first):
            cand = first + " " + lines[1].strip()
        m = HEAD_NUM_RE.match(cand)
        # a numbered heading is short and usually its own block (or set in
        # a larger/bold font); a long paragraph merely *starting* with a
        # number is body text, not a heading
        if m and len(cand) <= 90 and (b["n_lines"] <= 3 or emph):
            number = m.group(1)
            title = m.group(2).strip()
            level = number.count(".") + 1
        elif HEAD_WORD_RE.match(first) and len(first) <= 40:
            # unnumbered keyword headings: an exact short line, or an
            # emphasised one; 'References to earlier work...' is body
            exactish = bool(re.match(r"^\s*(abstract|摘要|keywords?|"
                                     r"key\s*words|index\s*terms|关键词|"
                                     r"acknowledg\w*|致谢|references|参考文献|"
                                     r"bibliography|appendix|附录)\s*[.:]?\s*$",
                                     first, re.I))
            if exactish or emph:
                number = None
                title = first
                level = 1
        elif (body_size and b["size_max"] >= 1.18 * body_size
              and len(first) <= 90 and len(lines) <= 2
              and b["bold_frac"] >= 0.5):
            number = None
            title = first
            level = 1
        if level is not None and _title_ok(title):
            headings.append({
                "level": level,
                "number": number,
                "title": title,
                "page": b["page"],
                "block_id": b["block_id"],
                "text_verbatim": cand if number else first,
            })
    return headings


def detect_captions(blocks):
    caps = []
    for b in blocks:
        if b["kind"] not in ("body", "footnote"):
            continue
        for ln in b["text"].split("\n"):
            m = CAPTION_RE.match(ln.strip())
            if m:
                caps.append({
                    "kind": m.group(1).lower().rstrip("."),
                    "label": m.group(2),
                    "page": b["page"],
                    "block_id": b["block_id"],
                    "text_verbatim": ln.strip(),
                })
                break
    return caps


def detect_equation_numbers(blocks):
    eqs = []
    for b in blocks:
        if b["kind"] != "body":
            continue
        for ln in b["text"].split("\n"):
            m = EQNUM_RE.search(ln.strip())
            if m:
                eqs.append({
                    "number": m.group(1),
                    "page": b["page"],
                    "block_id": b["block_id"],
                    "line_verbatim": ln.strip(),
                })
    return eqs


def split_references(blocks, ref_head):
    """Split the reference list into entries after the references heading."""
    entries = []
    started = ref_head is None
    buf, buf_page, buf_bid = [], None, None

    def flush():
        if buf:
            entries.append({
                "text": " ".join(x.strip() for x in buf if x.strip()),
                "page": buf_page,
                "block_id": buf_bid,
            })
            buf.clear()

    after = []
    for b in blocks:
        if b["kind"] != "body":
            continue
        if not started:
            if REF_HEAD_RE.match(b["text"].strip()):
                started = True
            continue
        after.append(b)
        for ln in b["text"].split("\n"):
            if REF_START_RE.match(ln):
                flush()
                buf_page, buf_bid = b["page"], b["block_id"]
            if buf or REF_START_RE.match(ln):
                buf.append(ln)
    flush()
    if len(entries) <= 1 and len(after) > 1:
        # author-year bibliographies have no [n] / n. markers; fall back
        # to one entry per block instead of one giant blob
        entries = [{"text": " ".join(x.strip()
                                     for x in b["text"].split("\n")
                                     if x.strip()),
                    "page": b["page"], "block_id": b["block_id"],
                    "note": "unnumbered-entry-fallback"}
                   for b in after if b["text"].strip()]
    return entries


def front_matter(blocks, body_size):
    """Title / author zone: first-page body blocks above the abstract or the
    first heading, ranked by font size."""
    page1 = [b for b in body_blocks(blocks) if b["page"] == 1]
    if not page1:
        return {"title_candidates": [], "note": "no body text on page 1"}
    cut = len(page1)
    for i, b in enumerate(page1):
        t = b["text"].strip()
        if HEAD_WORD_RE.match(t[:60]) or HEAD_NUM_RE.match(t[:90]):
            cut = i
            break
        if re.match(r"^\s*(abstract|摘要)\b", t, re.I):
            cut = i
            break
    zone = page1[:cut]
    if body_size:
        zone = [b for b in zone if b["size_max"] >= 0.95 * body_size] or zone
    zone = sorted(zone, key=lambda b: -b["size_max"])
    titles = zone[:3]
    # authors / affiliations: the blocks between the title and the
    # abstract, smaller than the title and typically centred short lines
    rest = [b for b in page1[:cut] if b not in titles]
    authors = sorted(rest, key=lambda b: b["bbox"][1])[:6]
    return {
        "title_candidates": [{
            "text_verbatim": b["text"].split("\n")[0].strip()[:200],
            "page": b["page"], "block_id": b["block_id"],
            "size_max": b["size_max"],
        } for b in titles],
        "author_affiliation_candidates": [{
            "text_verbatim": b["text"].split("\n")[0].strip()[:200],
            "page": b["page"], "block_id": b["block_id"],
            "size_max": b["size_max"],
        } for b in authors],
        "note": "titles ranked by font size, authors/affiliations in "
                "reading order; confirm visually on page 1",
    }


def build_structure(blocks_path):
    blocks = load_blocks(blocks_path)
    sizes = [b["size_med"] for b in blocks
             if b["kind"] == "body" and b["size_med"] > 0]
    body_size = 0.0
    if sizes:
        from collections import Counter
        body_size = Counter(round(s, 1) for s in sizes).most_common(1)[0][0]
    ordered = body_blocks(blocks)
    headings = detect_headings(blocks, body_size)
    ref_head = None
    for h in headings:
        if h["title"] and REF_HEAD_RE.match(h["title"].strip()):
            ref_head = h
            break
    structure = {
        "body_font_size": body_size,
        "front_matter": front_matter(blocks, body_size),
        "headings": headings,
        "captions": detect_captions(blocks),
        "equation_numbers": detect_equation_numbers(blocks),
        "footnotes": [{
            "page": b["page"], "block_id": b["block_id"],
            "text_verbatim": b["text"][:300],
        } for b in blocks if b["kind"] == "footnote"],
        "references_head": ref_head,
        "references": split_references(ordered, ref_head) if ref_head else [],
        "n_blocks_total": len(blocks),
        "status": "ok",
        "notes": [] if ref_head else [
            "references section heading not detected; reference entries "
            "were not split"],
    }
    return structure


def main(argv):
    blocks = out = None
    for i, a in enumerate(argv):
        if a == "--blocks" and i + 1 < len(argv):
            blocks = argv[i + 1]
        if a == "--out" and i + 1 < len(argv):
            out = argv[i + 1]
    if not blocks:
        eprint("usage: python pdf_structure.py --blocks blocks.jsonl "
               "--out structure.json")
        return 2
    st = build_structure(blocks)
    if out:
        write_json(out, st)
        eprint("[structure] %d headings, %d captions, %d references -> %s"
               % (len(st["headings"]), len(st["captions"]),
                  len(st["references"]), out))
    print(json.dumps({k: (len(v) if isinstance(v, list) else v)
                      for k, v in st.items()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
