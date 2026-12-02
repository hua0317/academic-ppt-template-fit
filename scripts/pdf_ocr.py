#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 5 - OCR fallback for scanned (image-only) pages.

Route: pages flagged by pdf_probe.py (little/no text but images present)
are rendered at 300 dpi and sent to tesseract, if a tesseract binary is
available. Output is per-page plain text plus, when TSV output works,
mean confidence so low-quality OCR is labelled instead of trusted.

If tesseract is missing this stage does NOT fabricate text: it writes a
status file explaining exactly which pages could not be read, so the
final result can honestly mark those pages "unreadable - no OCR engine".

Usage:
    python pdf_ocr.py <file.pdf> --pages 3,7,9 --outdir <dir>
    python pdf_ocr.py <file.pdf> --all --outdir <dir>
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import eprint, which, write_json, write_text


def render_pages_fitz(pdf_path, pages, outdir, dpi=300):
    import fitz
    doc = fitz.open(pdf_path)
    paths = {}
    os.makedirs(outdir, exist_ok=True)
    for p in pages:
        page = doc[p - 1]
        pix = page.get_pixmap(dpi=dpi)
        img = os.path.join(outdir, "page-%03d.png" % p)
        pix.save(img)
        paths[p] = img
    return paths


def render_pages_pdftoppm(pdf_path, pages, outdir, dpi=300):
    exe = which("pdftoppm")
    if not exe:
        raise RuntimeError("no renderer (PyMuPDF and pdftoppm both missing)")
    paths = {}
    os.makedirs(outdir, exist_ok=True)
    for p in pages:
        prefix = os.path.join(outdir, "page-%03d" % p)
        subprocess.run([exe, "-f", str(p), "-l", str(p), "-r", str(dpi),
                        "-png", pdf_path, prefix],
                       check=True, capture_output=True, timeout=180)
        candidate = None
        for name in sorted(os.listdir(outdir)):
            if name.startswith("page-%03d" % p) and name.endswith(".png"):
                candidate = os.path.join(outdir, name)
        if candidate:
            paths[p] = candidate
    return paths


def tesseract_langs(exe):
    try:
        out = subprocess.run([exe, "--list-langs"], capture_output=True,
                             timeout=30)
        text = (out.stdout or out.stderr).decode("utf-8", "replace")
        return [ln.strip() for ln in text.splitlines()
                if ln.strip() and not ln.lower().startswith("list of")]
    except Exception:
        return []


def ocr_image(exe, img, lang):
    base = os.path.splitext(img)[0]
    try:
        subprocess.run([exe, img, base, "-l", lang, "--dpi", "300", "tsv"],
                       check=True, capture_output=True, timeout=300)
    except Exception:
        pass
    try:
        subprocess.run([exe, img, base, "-l", lang, "--dpi", "300"],
                       check=True, capture_output=True, timeout=300)
    except Exception as exc:  # noqa: BLE001
        return None, None, "tesseract_error: %s" % exc
    txt_path = base + ".txt"
    text = ""
    if os.path.isfile(txt_path):
        with open(txt_path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    conf = None
    tsv_path = base + ".tsv"
    if os.path.isfile(tsv_path):
        vals = []
        with open(tsv_path, encoding="utf-8", errors="replace") as fh:
            for i, ln in enumerate(fh):
                if i == 0:
                    continue
                parts = ln.rstrip("\n").split("\t")
                if len(parts) >= 12 and parts[11].strip():
                    try:
                        c = float(parts[10])
                        if c >= 0:
                            vals.append(c)
                    except ValueError:
                        pass
        if vals:
            conf = round(sum(vals) / len(vals), 1)
    return text, conf, None


def run(pdf_path, pages, outdir):
    os.makedirs(outdir, exist_ok=True)
    result = {"file": os.path.abspath(pdf_path), "pages_requested": pages,
              "pages": [], "status": "ok", "notes": []}
    if not pages:
        result["notes"].append("no pages requested for OCR")
        write_json(os.path.join(outdir, "ocr.json"), result)
        return result
    exe = which("tesseract")
    if not exe:
        result["status"] = "partial"
        result["notes"].append(
            "tesseract not installed: pages %s could not be OCR'd; "
            "mark these pages as unreadable in the final result instead "
            "of guessing their content" % pages)
        write_json(os.path.join(outdir, "ocr.json"), result)
        eprint("[ocr] tesseract missing; status recorded")
        return result
    langs = tesseract_langs(exe)
    lang = "+".join(l for l in ("eng", "chi_sim") if l in langs) \
        or (langs[0] if langs else "eng")
    result["tesseract"] = {"path": exe, "langs": langs, "used": lang}
    try:
        imgs = render_pages_fitz(pdf_path, pages,
                                 os.path.join(outdir, "render"))
        renderer = "pymupdf"
    except ImportError:
        imgs = render_pages_pdftoppm(pdf_path, pages,
                                     os.path.join(outdir, "render"))
        renderer = "pdftoppm"
    result["renderer"] = renderer
    for p in pages:
        img = imgs.get(p)
        if not img:
            result["pages"].append({"page": p, "status": "failed",
                                    "reason": "render_failed"})
            continue
        text, conf, err = ocr_image(exe, img, lang)
        if err:
            result["pages"].append({"page": p, "status": "failed",
                                    "reason": err})
            continue
        write_text(os.path.join(outdir, "page-%03d.txt" % p), text)
        entry = {"page": p, "status": "ok", "chars": len(text.strip()),
                 "mean_confidence": conf,
                 "text_file": "page-%03d.txt" % p}
        if conf is not None and conf < 60:
            entry["status"] = "partial"
            entry["warning"] = ("low OCR confidence (%.1f); treat this "
                                "page's text as unreliable" % conf)
        result["pages"].append(entry)
    if any(pg["status"] != "ok" for pg in result["pages"]):
        result["status"] = "partial"
    write_json(os.path.join(outdir, "ocr.json"), result)
    return result


def main(argv):
    pdf, outdir, pages = None, ".", []
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--pages" and i + 1 < len(argv):
            pages = [int(x) for x in argv[i + 1].split(",") if x.strip()]
            i += 1
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
            i += 1
        elif a == "--all":
            pages = ["ALL"]
        elif not a.startswith("-") and pdf is None:
            pdf = a
        i += 1
    if not pdf:
        eprint("usage: python pdf_ocr.py <file.pdf> --pages 3,7 --outdir d")
        return 2
    if pages == ["ALL"]:
        try:
            import fitz
            pages = list(range(1, fitz.open(pdf).page_count + 1))
        except Exception:
            eprint("[ocr] cannot enumerate pages without PyMuPDF; "
                   "pass --pages explicitly")
            return 2
    res = run(pdf, pages, outdir)
    eprint("[ocr] status=%s pages=%d" % (res["status"], len(res["pages"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
