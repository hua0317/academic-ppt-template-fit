#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 0 - probe a PDF before parsing.

Reports, per file: readability, encryption, page count, metadata,
per-page text-layer statistics, image content, and a guess at which
pages are scanned (image-only) so later stages can route them to OCR.

Usage:
    python pdf_probe.py <file.pdf> [--out probe.json]

Exit code 0 even when the PDF is problematic; the JSON status field
carries the diagnosis. Exit code 2 only when the file itself is missing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, write_json


def probe_with_fitz(path):
    import fitz  # PyMuPDF
    doc = fitz.open(path)
    info = {
        "engine": "pymupdf",
        "file": os.path.abspath(path),
        "encrypted": bool(doc.needs_pass),
        "pages": doc.page_count,
        "metadata": {k: v for k, v in (doc.metadata or {}).items() if v},
    }
    if doc.needs_pass:
        info["status"] = "failed"
        info["problem"] = "encrypted_pdf_password_required"
        return info
    stats = []
    for pno in range(doc.page_count):
        page = doc[pno]
        text = page.get_text("text") or ""
        n_img = len(page.get_images(full=True))
        words = page.get_text("words")
        try:
            n_draw = len(page.get_drawings())
        except Exception:
            n_draw = 0
        stats.append({
            "page": pno + 1,
            "width": round(page.rect.width, 1),
            "height": round(page.rect.height, 1),
            "chars": len(text.strip()),
            "words": len(words),
            "images": n_img,
            "drawings": n_draw,
        })
    info["page_stats"] = stats
    text_pages = [p["page"] for p in stats if p["chars"] > 50]
    info["text_pages"] = text_pages
    info["scanned_pages"] = [p["page"] for p in stats
                             if p["chars"] <= 50 and p["images"] > 0]
    # rich vector ink but little extractable text: glyphs are drawn as
    # curves (subset fonts without ToUnicode / outlined text). The page
    # is NOT blank and its missing text must not be read as "empty".
    def _garbled(p):
        return (p["images"] == 0 and p["drawings"] > 50
                and p["chars"] <= max(50, p["drawings"]))
    info["garbled_pages"] = [p["page"] for p in stats if _garbled(p)]
    info["blank_pages"] = [p["page"] for p in stats
                           if p["chars"] <= 50 and p["images"] == 0
                           and not _garbled(p)]
    info["has_text_layer"] = len(text_pages) > 0
    info["warnings"] = []
    n_garbled = len(info["garbled_pages"])
    garbled_major = n_garbled >= max(1, info["pages"] // 2)
    if not info["has_text_layer"] and info["pages"] > 0:
        info["status"] = "partial"
        info["problem"] = ("garbled_or_missing_text_layer"
                           if info["garbled_pages"]
                           else "no_text_layer_scanned_pdf_needs_ocr")
    elif info["scanned_pages"]:
        info["status"] = "partial"
        info["problem"] = "mixed_text_and_scanned_pages"
    elif garbled_major:
        info["status"] = "partial"
        info["problem"] = ("pages_with_garbled_text_layer: %s"
                           % info["garbled_pages"])
    else:
        info["status"] = "ok"
        if n_garbled:
            # informational only: a few outlined/figure pages must not
            # mark a whole otherwise-clean paper as degraded
            info["warnings"].append(
                "pages %s carry outlined/vector text that is not "
                "extractable verbatim; treat their content via page "
                "images" % info["garbled_pages"])
    return info


def probe_with_pdftotext(path):
    """Minimal fallback when PyMuPDF is unavailable."""
    import subprocess
    from common import which
    info = {"engine": "pdftotext", "file": os.path.abspath(path)}
    exe = which("pdftotext")
    if not exe:
        info["status"] = "failed"
        info["problem"] = "no_pdf_backend_available"
        return info
    try:
        proc = subprocess.run([exe, path, "-"], capture_output=True,
                              timeout=120)
        text = proc.stdout.decode("utf-8", "replace")
        info["chars_total"] = len(text.strip())
        info["pages"] = text.count("\f") or 1
        info["has_text_layer"] = len(text.strip()) > 50
        info["status"] = "ok" if info["has_text_layer"] else "partial"
        if not info["has_text_layer"]:
            info["problem"] = "no_text_layer_scanned_pdf_needs_ocr"
    except Exception as exc:  # noqa: BLE001
        info["status"] = "failed"
        info["problem"] = "pdftotext_error: %s" % exc
    return info


def probe(path):
    try:
        return probe_with_fitz(path)
    except ImportError:
        eprint("[probe] PyMuPDF missing, falling back to pdftotext")
        return probe_with_pdftotext(path)
    except Exception as exc:  # noqa: BLE001
        return {"engine": "pymupdf", "file": os.path.abspath(path),
                "status": "failed", "problem": "open_error: %s" % exc}


def main(argv):
    if len(argv) < 2:
        eprint("usage: python pdf_probe.py <file.pdf> [--out probe.json]")
        return 2
    path = argv[1]
    if not os.path.isfile(path):
        eprint("[probe] file not found: %s" % path)
        return 2
    out = None
    if "--out" in argv:
        i = argv.index("--out")
        if i + 1 < len(argv):
            out = argv[i + 1]
    info = probe(path)
    text = __import__("json").dumps(info, ensure_ascii=False, indent=2)
    if out:
        write_json(out, info)
        eprint("[probe] wrote %s (status=%s)" % (out, info.get("status")))
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
