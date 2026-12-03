#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 1 - layout-aware text extraction with multi-column reading order.

What this stage does
--------------------
* Extracts every text block verbatim (no re-wrapping, no guessing) with
  PyMuPDF span-level detail (font, size, flags).
* Detects repeated header / footer lines and page numbers and labels them
  instead of mixing them into the body.
* Detects column gutters from the word-coverage profile of each page and
  re-orders blocks so that two/three-column pages read column-by-column,
  while full-width elements (title, abstract, display equations, figures)
  break the column flow at the right vertical position.
* Emits per-block provenance: page, bounding box, column index and a
  global reading-order index, so every later claim can point back to
  (page, block_id, bbox).

Outputs (in --outdir)
---------------------
blocks.jsonl   one JSON object per block (body + headers + footers + images)
fulltext.md    body blocks in reading order, each preceded by a provenance
               HTML comment  <!-- block_id=... page=... column=... bbox=... -->
columns.json   per-page gutter positions, column counts and warnings

Usage:
    python pdf_extract.py <file.pdf> --outdir <dir>

Falls back to `pdftotext -layout` (one block per page, approximate order)
when PyMuPDF is unavailable; the fallback is flagged in columns.json.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, norm_line, write_json, write_text

MARGIN_TOP_FRAC = 0.10      # page-height fraction for header candidates
MARGIN_BOTTOM_FRAC = 0.92   # footer candidates start below this
REPEAT_MIN = 2              # a margin line must repeat on >= this many pages
REPEAT_FRAC = 0.30          # ... or on this fraction of pages
GUTTER_PAD = 6.0            # pt half-width of the "empty" band around a gutter
SPAN_PAD = 4.0              # pt tolerance for a block "crossing" a gutter

_PAGENO_RE = re.compile(r"^\s*(\d{1,4}|[ivxlcdmIVXLCDM]{1,6})\s*$")


# ---------------------------------------------------------------- gutters --

def _best_gutter(lines, lo, hi):
    """Return the x of the least-crossed vertical band inside (lo, hi).

    A true gutter is crossed only by rare full-width lines (title,
    abstract, display equations); a column interior is crossed by most
    lines. We require the minimum to be low both absolutely (vs. the
    line count) and relatively (vs. the median coverage), so ragged
    single-column pages are not split by accident.
    """
    span = hi - lo
    if span < 150.0:
        return None
    a, b = lo + 0.18 * span, lo + 0.82 * span
    step = max(2.0, (b - a) / 120.0)
    cover = []
    x = a
    while x <= b:
        c = sum(1 for ln in lines if ln[0] - 2.0 <= x <= ln[2] + 2.0)
        cover.append((c, x))
        x += step
    if not cover:
        return None
    best_c = min(c for c, _x in cover)
    meds = sorted(c for c, _x in cover)
    med = meds[len(meds) // 2]
    if not (best_c <= max(1, int(0.30 * len(lines)))
            and best_c <= 0.6 * max(1, med)):
        return None
    # among equally-empty candidates prefer the centre of the WIDEST empty
    # band: a ragged column edge is shallow, a real gutter is wide
    def halfwidth(x):
        left = max((ln[2] for ln in lines if ln[2] <= x), default=lo)
        right = min((ln[0] for ln in lines if ln[0] >= x), default=hi)
        return min(x - left, right - x)
    best_x = max((x for c, x in cover if c == best_c), key=halfwidth)
    if halfwidth(best_x) < 2.0:
        return None
    # a gutter separates two populations of lines; a ragged column edge
    # has content on only one side
    n_left = sum(1 for ln in lines if ln[2] <= best_x + 1.0)
    n_right = sum(1 for ln in lines if ln[0] >= best_x - 1.0)
    if min(n_left, n_right) < max(3, int(0.15 * len(lines))):
        return None
    # and it is empty through the whole column height, not just in one
    # patch (indented pseudocode fails this): check both page halves
    ys = sorted((ln[1] + ln[3]) / 2.0 for ln in lines)
    y_mid = ys[len(ys) // 2]
    for half in ([ln for ln in lines if (ln[1] + ln[3]) / 2.0 <= y_mid],
                 [ln for ln in lines if (ln[1] + ln[3]) / 2.0 > y_mid]):
        if len(half) < 6:
            continue
        c_half = sum(1 for ln in half
                     if ln[0] - 2.0 <= best_x <= ln[2] + 2.0)
        if c_half > max(1, int(0.30 * len(half))):
            return None
    return best_x


def find_gutters(words, max_gutters=2):
    """Recursively locate up to *max_gutters* column gutters.

    *words* are raw get_text("words") tuples; they are grouped into
    lines first because spanning elements (title, equations) cross the
    gutter as words but remain a small minority of *lines*.
    """
    if len(words) < 40:
        return []
    line_map = {}
    for w in words:
        key = (w[5], w[6])  # block_no, line_no
        if key in line_map:
            ln = line_map[key]
            ln[0] = min(ln[0], w[0]); ln[1] = min(ln[1], w[1])
            ln[2] = max(ln[2], w[2]); ln[3] = max(ln[3], w[3])
        else:
            line_map[key] = [w[0], w[1], w[2], w[3]]
    all_lines = [tuple(v) for v in line_map.values()]
    if len(all_lines) < 8:
        return []
    gutters = []
    regions = [all_lines]
    while regions and len(gutters) < max_gutters:
        regions.sort(key=lambda ls: max(l[2] for l in ls) - min(l[0] for l in ls),
                     reverse=True)
        ls = regions.pop(0)
        lo = min(l[0] for l in ls)
        hi = max(l[2] for l in ls)
        g = _best_gutter(ls, lo, hi)
        if g is None:
            continue
        gutters.append(g)
        left = [l for l in ls if l[2] <= g + 1.0]
        right = [l for l in ls if l[0] >= g - 1.0]
        if left:
            regions.append(left)
        if right:
            regions.append(right)
    return sorted(gutters)


# ------------------------------------------------------------ block model --

class Block(object):
    __slots__ = ("page", "bbox", "text", "n_lines", "fonts", "size_max",
                 "size_med", "bold_frac", "kind", "column", "order",
                 "block_id", "image")

    def __init__(self, page, bbox):
        self.page = page
        self.bbox = [round(v, 1) for v in bbox]
        self.text = ""
        self.n_lines = 0
        self.fonts = []
        self.size_max = 0.0
        self.size_med = 0.0
        self.bold_frac = 0.0
        self.kind = "body"
        self.column = 0
        self.order = -1
        self.block_id = ""
        self.image = False

    def to_dict(self):
        return {
            "block_id": self.block_id,
            "page": self.page,
            "bbox": self.bbox,
            "kind": self.kind,
            "column": self.column,
            "order": self.order,
            "n_lines": self.n_lines,
            "fonts": self.fonts,
            "size_max": round(self.size_max, 1),
            "size_med": round(self.size_med, 1),
            "bold_frac": round(self.bold_frac, 2),
            "text": self.text,
        }


def _spans_of(fitz_block):
    for line in fitz_block.get("lines", []):
        for span in line.get("spans", []):
            yield line, span


# fragments that are almost always soft-hyphenation syllables/prefixes
# rather than complete words before a compound-word line break
SOFT_HYPH_PREFIXES = {
    "re", "pre", "non", "de", "sub", "inter", "trans", "over", "under",
    "post", "anti", "co", "un", "dis", "mis", "ex", "pro", "im", "in",
    "super", "multi", "semi", "micro", "hyper", "pseudo", "counter", "be",
}


def _word_freq(texts):
    """Lowercased word-frequency over the whole document, used as a
    self-referential dictionary for dehyphenation."""
    freq = {}
    for t in texts:
        for w in re.findall(r"[A-Za-z][A-Za-z\-]*", t or ""):
            wl = w.lower().strip("-")
            if len(wl) >= 2:
                freq[wl] = freq.get(wl, 0) + 1
    return freq


def _dehyph_text(text, freq):
    """Repair PDF line-break hyphenation.

    "aug-\\nmented" -> "augmented" when the merged word occurs elsewhere
    in the document and the hyphenated form does not (self-referential
    dictionary — no external lexicon needed); fragments that are known
    syllable prefixes ("re-\\nsolved" -> "resolved") merge even without
    corpus support; everything else keeps its hyphen:
    "publicly-\\navailable" -> "publicly-available" (a compound broken at
    its own hyphen, not a soft hyphen).
    """
    def _rep(m):
        frag, cont = m.group(1), m.group(2)
        merged = (frag + cont).lower()
        hyphenated = (frag + "-" + cont).lower()
        if freq.get(merged, 0) > freq.get(hyphenated, 0) \
                and freq.get(merged, 0) >= 1:
            return frag + cont
        if len(frag) <= 2 or frag.lower() in SOFT_HYPH_PREFIXES:
            return frag + cont
        return frag + "-" + cont
    return re.sub(r"([A-Za-z]{2,})-\n([a-z]+)", _rep, text)


def _median(values):
    vals = sorted(values)
    if not vals:
        return 0.0
    mid = len(vals) // 2
    if len(vals) % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2.0


def collect_blocks(doc):
    """Return (pages_blocks, all_size_weights).

    pages_blocks[pno] is a list of Block; header/footer labelling happens
    here using repetition across pages.
    """
    # pass 1: raw blocks + per-line text for repetition counting
    raw_pages = []
    line_pages = []  # parallel: list per page of (normtext, y0, y1, block_idx)
    for pno in range(doc.page_count):
        page = doc[pno]
        h = page.rect.height
        d = page.get_text("dict")
        blocks = []
        line_meta = []
        for fb in d.get("blocks", []):
            if fb.get("type") == 1:  # image block
                blk = Block(pno + 1, fb["bbox"])
                blk.image = True
                blk.kind = "image"
                blocks.append(blk)
                continue
            if fb.get("type") != 0:
                continue
            blk = Block(pno + 1, fb["bbox"])
            lines_txt = []
            sizes, fonts, bold_chars, total_chars = [], [], 0, 0
            for line, span in _spans_of(fb):
                t = span.get("text", "")
                if not t:
                    continue
                sizes.extend([span.get("size", 0.0)] * max(1, len(t)))
                fname = span.get("font", "")
                if fname and fname not in fonts:
                    fonts.append(fname)
                total_chars += len(t)
                if int(span.get("flags", 0)) & 16 or "bold" in fname.lower():
                    bold_chars += len(t)
            for line in fb.get("lines", []):
                lt = "".join(sp.get("text", "") for sp in line.get("spans", []))
                lines_txt.append(lt)
                line_meta.append((norm_line(lt), line["bbox"][1],
                                  line["bbox"][3], len(blocks)))
            blk.text = "\n".join(lines_txt).rstrip("\n")
            blk.n_lines = len(lines_txt)
            blk.fonts = fonts
            blk.size_max = max(sizes) if sizes else 0.0
            blk.size_med = _median(sizes)
            blk.bold_frac = (bold_chars / total_chars) if total_chars else 0.0
            blocks.append(blk)
        raw_pages.append((h, blocks))
        line_pages.append(line_meta)

    # pass 2: repeated margin lines -> header / footer
    from collections import Counter
    counts = Counter()
    for line_meta in line_pages:
        seen = set()
        for ntext, _y0, _y1, _bi in line_meta:
            if len(ntext) >= 3 and ntext not in seen:
                seen.add(ntext)
                counts[ntext] += 1
    npages = max(1, doc.page_count)
    threshold = max(REPEAT_MIN, int(REPEAT_FRAC * npages))
    repeated = {t for t, c in counts.items() if c >= threshold}

    pages_blocks = []
    for pno, (h, blocks) in enumerate(raw_pages):
        line_meta = line_pages[pno]
        hf_blocks = set()
        for ntext, y0, y1, bi in line_meta:
            in_top = y1 < MARGIN_TOP_FRAC * h
            in_bottom = y0 > MARGIN_BOTTOM_FRAC * h
            if not (in_top or in_bottom):
                continue
            raw_txt = blocks[bi].text
            is_pageno = bool(_PAGENO_RE.match(raw_txt.strip()))
            if ntext in repeated or is_pageno:
                hf_blocks.add((bi, "header" if in_top else "footer"))
        for bi, kind in hf_blocks:
            if not blocks[bi].image:
                blocks[bi].kind = kind
        pages_blocks.append(blocks)
    return pages_blocks


def body_font_size(pages_blocks):
    from collections import Counter
    c = Counter()
    for blocks in pages_blocks:
        for b in blocks:
            if b.kind == "body" and b.size_med > 0 and b.text.strip():
                c[round(b.size_med, 1)] += len(b.text)
    if not c:
        return 0.0
    return c.most_common(1)[0][0]


# ------------------------------------------------------------ read order --

def assign_columns_and_order(blocks, gutters):
    """Order body blocks: vertical bands broken by full-width blocks,
    columns left-to-right inside each band. Mutates and returns list."""
    body = [b for b in blocks if b.kind in ("body", "footnote")
            and (b.text.strip() or b.image)]
    images = [b for b in blocks if b.kind == "image"]
    body.extend(images)
    if not gutters:
        ordered = sorted(body, key=lambda b: (b.bbox[1], b.bbox[0]))
        for i, b in enumerate(ordered):
            b.column = 0
            b.order = i
        return ordered

    def col_of(b):
        x0, _y0, x1, _y1 = b.bbox
        spans_any = any(x0 < g - SPAN_PAD and x1 > g + SPAN_PAD
                        for g in gutters)
        if spans_any:
            return -1
        cx = (x0 + x1) / 2.0
        col = 0
        for g in gutters:
            if cx > g:
                col += 1
        return col

    ordered = []
    band = []

    def flush():
        if not band:
            return
        ncols = len(gutters) + 1
        for c in range(ncols):
            ordered.extend(sorted((b for b in band if col_of(b) == c),
                                  key=lambda b: (b.bbox[1], b.bbox[0])))
        # spanning blocks trapped inside a band keep their y position last
        ordered.extend(sorted((b for b in band if col_of(b) == -1),
                              key=lambda b: (b.bbox[1], b.bbox[0])))
        del band[:]

    for b in sorted(body, key=lambda b: (b.bbox[1], b.bbox[0])):
        if col_of(b) == -1:
            flush()
            b.column = -1
            ordered.append(b)
        else:
            band.append(b)
    flush()
    for i, b in enumerate(ordered):
        b.order = i
        if b.column != -1:
            b.column = col_of(b)
    return ordered


# ------------------------------------------------------------- main flow --

def extract_with_fitz(pdf_path, outdir):
    import fitz
    doc = fitz.open(pdf_path)
    pages_blocks = collect_blocks(doc)
    # dehyphenate with a document-wide self-referential dictionary:
    # "aug-\nmented" -> "augmented" iff the merged form occurs elsewhere
    freq = _word_freq(b.text for blocks in pages_blocks for b in blocks)
    for blocks in pages_blocks:
        for b in blocks:
            if b.text:
                b.text = _dehyph_text(b.text, freq)
    base_size = body_font_size(pages_blocks)

    # footnote candidates: small font, low on the page, not already footer
    for pno, blocks in enumerate(pages_blocks):
        h = doc[pno].rect.height
        for b in blocks:
            if (b.kind == "body" and base_size
                    and 0 < b.size_med < 0.85 * base_size
                    and b.bbox[1] > 0.70 * h):
                b.kind = "footnote"

    columns_info = []
    warnings = []
    all_records = []
    md_parts = []
    for pno, blocks in enumerate(pages_blocks):
        page = doc[pno]
        hf_blocks = [b for b in blocks if b.kind in ("header", "footer")]
        words = []
        hf_bboxes = [b.bbox for b in hf_blocks]
        for w in page.get_text("words"):
            cx, cy = (w[0] + w[2]) / 2.0, (w[1] + w[3]) / 2.0
            if any(bb[0] - 2 <= cx <= bb[2] + 2 and bb[1] - 2 <= cy <= bb[3] + 2
                   for bb in hf_bboxes):
                continue
            words.append(w)
        gutters = find_gutters(words)
        ordered = assign_columns_and_order(blocks, gutters)
        ncols = len(gutters) + 1
        if len(gutters) >= 2:
            warnings.append("page %d: %d gutters detected (3-column layout?); "
                            "verify reading order visually" % (pno + 1, len(gutters)))
        columns_info.append({
            "page": pno + 1,
            "gutters": [round(g, 1) for g in gutters],
            "n_columns": ncols,
            "n_body_blocks": len([b for b in ordered if b.kind == "body"]),
            "n_header_footer": len(hf_blocks),
        })
        for i, b in enumerate(ordered):
            b.block_id = "p%d-b%03d" % (pno + 1, i)
        # headers/footers keep provenance but stay out of reading order
        for j, b in enumerate(hf_blocks):
            b.block_id = "p%d-hf%02d" % (pno + 1, j)
            b.order = -1
        md_parts.append("\n\n<!-- ===== page %d ===== -->\n" % (pno + 1))
        for b in ordered:
            prov = ("<!-- block_id=%s page=%d kind=%s column=%s bbox=%s -->" %
                    (b.block_id, b.page, b.kind, b.column,
                     json.dumps(b.bbox)))
            if b.image:
                md_parts.append("%s\n[IMAGE block on page %d, bbox=%s]\n"
                                % (prov, b.page, json.dumps(b.bbox)))
            else:
                md_parts.append("%s\n%s\n" % (prov, b.text))
        all_records.extend([b.to_dict() for b in ordered])
        all_records.extend([b.to_dict() for b in hf_blocks])

    with open(os.path.join(outdir, "blocks.jsonl"), "w", encoding="utf-8") as fh:
        for rec in all_records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    write_text(os.path.join(outdir, "fulltext.md"),
               "\n".join(md_parts).strip() + "\n")
    meta = {
        "engine": "pymupdf",
        "file": os.path.abspath(pdf_path),
        "pages": doc.page_count,
        "body_font_size": base_size,
        "pages_info": columns_info,
        "warnings": warnings,
        "status": "ok",
    }
    write_json(os.path.join(outdir, "columns.json"), meta)
    return meta


def extract_with_pdftotext(pdf_path, outdir):
    """Last-resort fallback: one block per page, layout order approximate."""
    import subprocess
    from common import which
    exe = which("pdftotext")
    if not exe:
        raise RuntimeError("no_pdf_backend_available")
    proc = subprocess.run([exe, "-layout", pdf_path, "-"],
                          capture_output=True, timeout=300)
    text = proc.stdout.decode("utf-8", "replace")
    pages = text.split("\f")
    freq = _word_freq(pages)
    records = []
    md = []
    for i, ptext in enumerate(pages):
        ptext = _dehyph_text(ptext.strip("\n"), freq)
        if not ptext.strip():
            continue
        bid = "p%d-b000" % (i + 1)
        records.append({
            "block_id": bid, "page": i + 1, "bbox": None, "kind": "body",
            "column": 0, "order": 0, "n_lines": ptext.count("\n") + 1,
            "fonts": [], "size_max": 0.0, "size_med": 0.0, "bold_frac": 0.0,
            "text": ptext,
        })
        md.append("<!-- ===== page %d ===== -->\n"
                  "<!-- block_id=%s page=%d kind=body column=? bbox=null "
                  "(pdftotext fallback, order approximate) -->\n%s\n"
                  % (i + 1, bid, i + 1, ptext))
    with open(os.path.join(outdir, "blocks.jsonl"), "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    write_text(os.path.join(outdir, "fulltext.md"), "\n".join(md))
    meta = {
        "engine": "pdftotext-layout-fallback",
        "file": os.path.abspath(pdf_path),
        "pages": len(records),
        "body_font_size": 0.0,
        "pages_info": [],
        "warnings": ["PyMuPDF unavailable: fell back to `pdftotext -layout`; "
                     "column detection, provenance bboxes and header/footer "
                     "labelling are NOT reliable in this mode."],
        "status": "partial",
    }
    write_json(os.path.join(outdir, "columns.json"), meta)
    return meta


def extract(pdf_path, outdir):
    os.makedirs(outdir, exist_ok=True)
    try:
        return extract_with_fitz(pdf_path, outdir)
    except ImportError:
        eprint("[extract] PyMuPDF missing; using pdftotext fallback")
        return extract_with_pdftotext(pdf_path, outdir)


def main(argv):
    if len(argv) < 2:
        eprint("usage: python pdf_extract.py <file.pdf> --outdir <dir>")
        return 2
    pdf = argv[1]
    outdir = "."
    if "--outdir" in argv:
        i = argv.index("--outdir")
        if i + 1 < len(argv):
            outdir = argv[i + 1]
    if not os.path.isfile(pdf):
        eprint("[extract] file not found: %s" % pdf)
        return 2
    meta = extract(pdf, outdir)
    eprint("[extract] engine=%s pages=%s status=%s blocks->%s"
           % (meta["engine"], meta["pages"], meta["status"],
              os.path.join(outdir, "blocks.jsonl")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
