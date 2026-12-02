#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 3 - table extraction with row/column/cell provenance.

Strategy ladder (best available wins, every table records which method
produced it):

1. pdfplumber (`lines` then `text` strategies) - best for ruled and
   lightly ruled tables;
2. PyMuPDF word-grid fallback - words below a detected table caption are
   clustered into rows (y overlap) and columns (x-start clustering);
   works without ruling lines but cannot see merged cells, so merged
   cells are reported as a limitation, not invented.

Cross-page continuation: a table whose first row is not a header and
whose column count matches the previous table is appended to it, with
the page range recorded.

Outputs: tables.json (cells with page+bbox), tables.md (Markdown grids).
Usage:
    python pdf_tables.py <file.pdf> --blocks blocks.jsonl \
        [--structure structure.json] --outdir <dir>
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, write_json, write_text

try:
    import fitz  # PyMuPDF, for cross-engine cell validation
except ImportError:
    fitz = None

CAPTION_RE = re.compile(
    r"^\s*(table|tab\.?|表)\s*([0-9IVXLCDM]+[\.\-]?[0-9]*)[\.:：]?\s*(.*)$",
    re.I)


def _md(rows):
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    rows = [list(r) + [""] * (ncols - len(r)) for r in rows]
    esc = lambda s: str(s).replace("|", "\\|").replace("\n", " ").strip()
    out = ["| " + " | ".join(esc(c) for c in rows[0]) + " |",
           "|" + "---|" * ncols]
    for r in rows[1:]:
        out.append("| " + " | ".join(esc(c) for c in r) + " |")
    return "\n".join(out)


def _find_captions(blocks):
    caps = []
    for b in blocks:
        if b.get("kind") not in ("body", "footnote"):
            continue
        first = b["text"].strip().split("\n")[0]
        m = CAPTION_RE.match(first)
        if m:
            caps.append({"label": m.group(2), "caption": first.strip(),
                         "page": b["page"], "block_id": b["block_id"],
                         "bbox": b["bbox"]})
    return caps


# ------------------------------------------------------- pdfplumber path --

def _plausible(rows, bbox, page_h):
    """Reject pseudo-tables that are really running text: real tables are
    dense, reasonably compact and have consistent column counts."""
    if len(rows) < 2:
        return False
    ncols = max(len(r) for r in rows)
    if ncols < 2 or ncols > 15:
        return False  # >15 columns: a figure/axis or text noise, not a table
    nonempty = sum(1 for r in rows for c in r if str(c).strip())
    if nonempty < 0.5 * len(rows) * ncols:
        return False
    full = sum(1 for r in rows if len(r) == ncols)
    if full < 0.7 * len(rows):
        return False
    if bbox and page_h and (bbox[3] - bbox[1]) > 0.75 * page_h:
        return False
    return True


def _cell_words(rows):
    words = []
    for r in rows:
        for c in r:
            for w in re.split(r"\s+", str(c)):
                w = w.strip()
                if len(w) >= 3 and re.search(r"[A-Za-z]", w):
                    words.append(w)
    return words


_PUNCT = "\"'()[]{}.,;:"


def _segment_word(word, ref):
    """Split a glued word into reference words by greedy longest match.
    Returns the space-joined segmentation, or None when the word cannot
    be fully covered (then it is genuinely unknown, not repaired)."""
    pre = len(word) - len(word.lstrip(_PUNCT))
    post = len(word.rstrip(_PUNCT))
    core = word[pre:post] if post > pre else ""
    if not core:
        return None
    out, i = [], 0
    while i < len(core):
        hit = None
        for L in range(min(24, len(core) - i), 0, -1):
            seg = core[i:i + L]
            if seg in ref:
                hit = seg
                break
        if hit is None:
            return None
        out.append(hit)
        i += len(hit)
    if len(out) < 2:
        return None
    return word[:pre] + " ".join(out) + word[post:]


def _validate_cells_fitz(pdf_doc, page_no, bbox, rows, thresh=0.5):
    """Cross-engine validation and repair: pdfminer (pdfplumber) and
    MuPDF use different text extractors; a broken font encoding makes
    one of them emit garbled (reversed) or glued (spaces lost) words.
    Cell words missing from MuPDF's words for the same region are first
    repaired by reference-guided segmentation; the table is rejected
    when most words still cannot be accounted for. Returns
    (ok, rows, n_repaired)."""
    if fitz is None or not bbox:
        return True, rows, 0  # cannot cross-validate; warnings already set
    try:
        page = pdf_doc[page_no - 1]
        clip = fitz.Rect(bbox[0] - 5, bbox[1] - 5,
                         bbox[2] + 5, bbox[3] + 5)
        ref = set(w[4] for w in page.get_text("words", clip=clip))
    except Exception:
        return True, rows, 0
    words = _cell_words(rows)
    if len(words) < 4:
        return True, rows, 0
    hits = 0
    n_repaired = 0
    for ri, row in enumerate(rows):
        for ci, cell in enumerate(row):
            parts = re.split(r"(\s+)", str(cell))
            changed = False
            for pi, tok in enumerate(parts):
                w = tok.strip()
                if len(w) < 3 or not re.search(r"[A-Za-z]", w):
                    continue
                if w in ref:
                    hits += 1
                    continue
                seg = _segment_word(w, ref)
                if seg:
                    hits += 1
                    n_repaired += 1
                    parts[pi] = tok.replace(w, seg, 1)
                    changed = True
            if changed:
                rows[ri][ci] = "".join(parts)
    return (hits / len(words)) >= thresh, rows, n_repaired


def _caption_near(caps, page_no, bbox, page_h, frac=0.35):
    """A borderless (text-strategy) table is only trustworthy when a real
    table caption sits close to its bbox; two-column body text otherwise
    mimics a table. Returns the matched caption dict or None."""
    if not bbox:
        return None
    for c in caps:
        if c["page"] != page_no or not c.get("bbox"):
            continue
        gap_above = bbox[1] - c["bbox"][3]   # caption above table
        gap_below = c["bbox"][1] - bbox[3]   # caption below table
        if -0.05 * page_h <= gap_above <= frac * page_h:
            return c
        if -0.05 * page_h <= gap_below <= frac * page_h:
            return c
    return None


def tables_with_pdfplumber(pdf_path, blocks):
    import pdfplumber
    caps = _find_captions(blocks)
    found = []
    n_garbled = 0
    fitz_doc = fitz.open(pdf_path) if fitz is not None else None
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for pno, page in enumerate(pdf.pages):
                page_done = False
                for settings, tag in (
                    ({"vertical_strategy": "lines",
                      "horizontal_strategy": "lines"}, "pdfplumber-lines"),
                    ({"vertical_strategy": "text",
                      "horizontal_strategy": "lines",
                      "snap_tolerance": 3,
                      "intersection_tolerance": 5},
                     "pdfplumber-booktabs"),
                    ({"vertical_strategy": "text",
                      "horizontal_strategy": "text",
                      "snap_tolerance": 3}, "pdfplumber-text"),
                ):
                    if page_done:
                        break
                    try:
                        table_objs = page.find_tables(settings)
                        pairs = [(t.bbox, t.extract()) for t in table_objs]
                    except Exception:
                        continue
                    for bbox, tb in pairs:
                        rows = [[("" if c is None else str(c)) for c in r]
                                for r in tb if r and any(c for c in r)]
                        if not _plausible(rows, bbox, page.height):
                            continue
                        ok, rows, n_rep = _validate_cells_fitz(
                            fitz_doc, pno + 1, bbox, rows)
                        if not ok:
                            n_garbled += 1
                            continue
                        rec = {"page": pno + 1,
                               "bbox": list(bbox) if bbox else None,
                               "rows": rows, "method": tag}
                        if n_rep:
                            rec.setdefault("warnings", []).append(
                                "%d glued word(s) repaired by cross-engine "
                                "segmentation against MuPDF text" % n_rep)
                        # scientific tables carry captions; a captionless
                        # "table" from a text-involving strategy is usually
                        # running text or a references list
                        cap = _caption_near(caps, pno + 1, bbox, page.height)
                        if cap is None and tag != "pdfplumber-lines":
                            continue
                        if cap is not None:
                            rec["caption"] = cap["caption"]
                            rec["caption_block_id"] = cap["block_id"]
                        found.append(rec)
                        page_done = True
    finally:
        if fitz_doc is not None:
            fitz_doc.close()
    if n_garbled:
        eprint("[tables] %d table candidate(s) dropped: cell text failed "
               "cross-engine validation (font encoding)" % n_garbled)
    return found, n_garbled


# ------------------------------------------------- pymupdf grid fallback --

def _cluster_rows(words, y_tol=3.0):
    rows = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2.0, w[0])):
        cy = (w[1] + w[3]) / 2.0
        for row in rows:
            if abs(row["cy"] - cy) <= y_tol:
                row["words"].append(w)
                n = len(row["words"])
                row["cy"] = (row["cy"] * (n - 1) + cy) / n
                break
        else:
            rows.append({"cy": cy, "words": [w]})
    return rows


def _cluster_cols(rows, x_tol=10.0):
    starts = sorted(w[0] for r in rows for w in r["words"])
    centers = []
    for x in starts:
        if centers and x - centers[-1]["x"] <= x_tol:
            centers[-1]["x"] = (centers[-1]["x"] * centers[-1]["n"] + x) \
                / (centers[-1]["n"] + 1)
            centers[-1]["n"] += 1
        else:
            centers.append({"x": x, "n": 1})
    return [c["x"] for c in centers]


def grid_from_region(words):
    """Cluster words into a grid; returns list of row lists of cell text."""
    rows = _cluster_rows(words)
    if len(rows) < 2:
        return []
    # cut the region at the first unusually large vertical gap: the table
    # is a dense band of rows, following body text sits below a clear gap
    cys = [r["cy"] for r in rows]
    gaps = [cys[i + 1] - cys[i] for i in range(len(cys) - 1)]
    med_gap = sorted(gaps)[len(gaps) // 2] if gaps else 0.0
    if med_gap > 0:
        for i, g in enumerate(gaps):
            if g > 2.5 * med_gap and i + 1 >= 2:
                rows = rows[:i + 1]
                break
    if len(rows) < 2:
        return []
    colx = _cluster_cols(rows)
    if len(colx) < 2:
        return []
    grid = []
    for r in rows:
        cells = [[] for _ in colx]
        for w in sorted(r["words"], key=lambda w: w[0]):
            # assign word to the nearest column start not to its right
            idx = 0
            for i, x0 in enumerate(colx):
                if w[0] >= x0 - 6.0:
                    idx = i
            cells[idx].append(w[4])
        grid.append([" ".join(c) for c in cells])
    return grid


def tables_with_fitz(pdf_path, blocks):
    import fitz
    caps = _find_captions(blocks)
    doc = fitz.open(pdf_path)
    found = []
    for cap in caps:
        page = doc[cap["page"] - 1]
        words = page.get_text("words")
        if not cap["bbox"]:
            continue
        cap_bottom = cap["bbox"][3]
        cap_w = cap["bbox"][2] - cap["bbox"][0]
        # small tolerance: caption descenders (y, g, p) push the caption
        # bbox down over the first table row's top edge
        region = [w for w in words if w[1] >= cap_bottom - 3.0]
        # column captions only govern their own column: a narrow caption
        # must not pull the neighbouring column's text into the grid
        if cap_w < 0.6 * page.rect.width:
            x_min = cap["bbox"][0] - 30.0
            region = [w for w in region if w[0] >= x_min]
        # bound the region to the 45% of page height below the caption
        region = [w for w in region
                  if w[1] < cap_bottom + 0.45 * page.rect.height]
        grid = grid_from_region(region)
        # drop rows that are clearly running text (very long single cell)
        grid = [r for r in grid if not (len([c for c in r if c]) == 1
                                        and len(r[0]) > 120)]
        if len(grid) >= 2:
            ncols = max(len(r) for r in grid)
            if ncols > 16 or (len(grid) > 25 and ncols > 10):
                # two-column body text clusters into pseudo-grids with
                # absurd column counts; report honestly instead
                found.append({"page": cap["page"], "bbox": None,
                              "rows": [], "method": "pymupdf-word-grid",
                              "caption": cap["caption"],
                              "caption_block_id": cap["block_id"],
                              "rejected": True,
                              "warning": "word-grid produced %d rows x %d "
                                         "cols; rejected as probable "
                                         "non-tabular text. Install "
                                         "pdfplumber or check the page "
                                         "image for this table"
                                         % (len(grid), ncols)})
                continue
            found.append({"page": cap["page"], "bbox": None, "rows": grid,
                          "method": "pymupdf-word-grid",
                          "caption": cap["caption"],
                          "caption_block_id": cap["block_id"],
                          "warning": "word-grid fallback: merged cells and "
                                     "multi-line cells are approximated"})
    return found


# ------------------------------------------------------------- assembly --

def merge_continuations(tables):
    merged = []
    for t in tables:
        rows = t["rows"]
        if not rows:  # rejected / empty tables pass through untouched
            t2 = dict(t)
            t2["pages"] = [t["page"]]
            merged.append(t2)
            continue
        if (merged and merged[-1]["rows"] and not t.get("caption")
                and len(rows[0]) == len(merged[-1]["rows"][0])
                and t["page"] == merged[-1]["pages"][-1] + 1):
            prev = merged[-1]
            prev["rows"].extend(rows)
            prev["pages"].append(t["page"])
            prev.setdefault("warnings", []).append(
                "cross-page continuation merged from page %d" % t["page"])
        else:
            t2 = dict(t)
            t2["pages"] = [t["page"]]
            merged.append(t2)
    return merged


def run(pdf_path, blocks_path, outdir):
    blocks = []
    if blocks_path and os.path.isfile(blocks_path):
        with open(blocks_path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    blocks.append(json.loads(line))
    tables, engine, n_garbled = [], None, 0
    try:
        tables, n_garbled = tables_with_pdfplumber(pdf_path, blocks)
        engine = "pdfplumber"
        if not tables:
            eprint("[tables] pdfplumber found no plausible tables; "
                   "trying PyMuPDF word-grid fallback")
            try:
                tables = tables_with_fitz(pdf_path, blocks)
                engine = "pymupdf-word-grid"
            except ImportError:
                pass
    except ImportError:
        eprint("[tables] pdfplumber missing; using PyMuPDF word-grid fallback")
        try:
            tables = tables_with_fitz(pdf_path, blocks)
            engine = "pymupdf-word-grid"
        except ImportError:
            engine = "none"
    except Exception as exc:  # noqa: BLE001
        eprint("[tables] pdfplumber failed (%s); trying fallback" % exc)
        try:
            tables = tables_with_fitz(pdf_path, blocks)
            engine = "pymupdf-word-grid"
        except Exception:
            engine = "none"

    caps = _find_captions(blocks)
    merged = merge_continuations(tables)
    out_tables = []
    md_parts = []
    for i, t in enumerate(merged):
        cap = t.get("caption")
        if not cap:
            for c in caps:
                if c["page"] in t["pages"] and c["bbox"] and t.get("bbox") \
                        and c["bbox"][3] <= t["bbox"][1] + 5:
                    cap = c["caption"]
                    break
        rec = {
            "table_id": "table-%02d" % (i + 1),
            "caption": cap,
            "pages": t["pages"],
            "bbox": t.get("bbox"),
            "n_rows": len(t["rows"]),
            "n_cols": max((len(r) for r in t["rows"]), default=0),
            "rows": t["rows"],
            "method": t["method"],
            "warnings": t.get("warnings", []) + (
                [t["warning"]] if t.get("warning") else []),
        }
        if t.get("rejected"):
            rec["rejected"] = True
        out_tables.append(rec)
        if t["rows"]:
            md_parts.append("### %s  (pages %s, method=%s%s)\n\n%s\n" % (
                rec["table_id"], ",".join(map(str, rec["pages"])),
                rec["method"],
                (" caption: " + cap) if cap else "", _md(t["rows"])))
        else:
            md_parts.append("### %s  (pages %s, method=%s, REJECTED)\n\n"
                            "%s\n" % (
                                rec["table_id"],
                                ",".join(map(str, rec["pages"])),
                                rec["method"], rec["warnings"][-1]
                                if rec["warnings"] else "rejected"))
    result = {
        "engine": engine,
        "n_tables": len(out_tables),
        "tables": out_tables,
        "status": "ok" if out_tables else
                  ("partial" if engine == "none" else "ok"),
        "notes": ([] if engine != "none" else [
            "no table backend available (install pdfplumber or PyMuPDF)"]),
    }
    if n_garbled:
        result["notes"].append(
            "%d table candidate(s) dropped: pdfminer cell text failed "
            "cross-engine validation against MuPDF (font encoding issue); "
            "verify these tables against page images" % n_garbled)
    write_json(os.path.join(outdir, "tables.json"), result)
    write_text(os.path.join(outdir, "tables.md"),
               "\n".join(md_parts) if md_parts else "(no tables detected)\n")
    return result


def main(argv):
    pdf = blocks = outdir = None
    for i, a in enumerate(argv):
        if a == "--blocks" and i + 1 < len(argv):
            blocks = argv[i + 1]
        if a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
        elif not a.startswith("-") and pdf is None:
            pdf = a
    if not pdf:
        eprint("usage: python pdf_tables.py <file.pdf> --blocks blocks.jsonl "
               "--outdir <dir>")
        return 2
    outdir = outdir or "."
    os.makedirs(outdir, exist_ok=True)
    res = run(pdf, blocks, outdir)
    eprint("[tables] engine=%s n_tables=%d" % (res["engine"], res["n_tables"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
