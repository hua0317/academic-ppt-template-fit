#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-command pipeline: probe -> extract -> structure -> tables ->
formulas -> (optional) OCR, writing all artifacts into one directory.

Usage:
    python parse_pdf.py <file.pdf> --outdir /app/work/parsed [--ocr auto|on|off]

The pipeline never raises on a bad stage: each stage records its status
in summary.json and later stages use whatever earlier stages produced.
Exit code is 0 unless the PDF file itself is missing/unopenable, so the
agent can always proceed to answer with honest partial artifacts.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from common import eprint, write_json  # noqa: E402
import pdf_probe  # noqa: E402
import pdf_extract  # noqa: E402
import pdf_structure  # noqa: E402
import pdf_tables  # noqa: E402
import pdf_formulas  # noqa: E402
import pdf_ocr  # noqa: E402


def _stage(summary, name, fn):
    t0 = time.time()
    try:
        out = fn()
        summary["stages"][name] = {
            "status": (out or {}).get("status", "ok") if isinstance(out, dict)
                      else "ok",
            "seconds": round(time.time() - t0, 2),
        }
        return out
    except Exception as exc:  # noqa: BLE001
        summary["stages"][name] = {
            "status": "failed", "error": str(exc)[:300],
            "seconds": round(time.time() - t0, 2)}
        summary["warnings"].append("stage %s failed: %s" % (name, exc))
        return None


def run(pdf_path, outdir, ocr_mode="auto"):
    os.makedirs(outdir, exist_ok=True)
    summary = {"file": os.path.abspath(pdf_path), "outdir": outdir,
               "stages": {}, "warnings": [], "artifacts": []}

    probe = _stage(summary, "probe", lambda: pdf_probe.probe(pdf_path))
    if not probe or probe.get("status") == "failed":
        summary["status"] = "failed"
        write_json(os.path.join(outdir, "summary.json"), summary)
        return summary
    write_json(os.path.join(outdir, "probe.json"), probe)
    summary["artifacts"].append("probe.json")

    meta = _stage(summary, "extract",
                  lambda: pdf_extract.extract(pdf_path, outdir))
    summary["artifacts"] += ["blocks.jsonl", "fulltext.md", "columns.json"]
    if not meta:
        summary["status"] = "failed"
        write_json(os.path.join(outdir, "summary.json"), summary)
        return summary

    blocks_path = os.path.join(outdir, "blocks.jsonl")
    st = _stage(summary, "structure",
                lambda: pdf_structure.build_structure(blocks_path))
    if st:
        write_json(os.path.join(outdir, "structure.json"), st)
        summary["artifacts"].append("structure.json")

    tb = _stage(summary, "tables",
                lambda: pdf_tables.run(pdf_path, blocks_path, outdir))
    if tb:
        summary["artifacts"] += ["tables.json", "tables.md"]

    def _formulas_stage():
        r = _formulas(blocks_path)
        write_json(os.path.join(outdir, "formulas.json"), r)
        return r

    fo = _stage(summary, "formulas", _formulas_stage)
    if fo:
        summary["artifacts"].append("formulas.json")

    scanned = probe.get("scanned_pages") or []
    need_ocr = (ocr_mode == "on") or (ocr_mode == "auto" and scanned)
    if need_ocr:
        pages = scanned if ocr_mode == "auto" else (
            scanned or list(range(1, (probe.get("pages") or 0) + 1)))
        ocr_dir = os.path.join(outdir, "ocr")
        oc = _stage(summary, "ocr",
                    lambda: pdf_ocr.run(pdf_path, pages, ocr_dir))
        if oc:
            summary["artifacts"].append("ocr/ocr.json")

    bad = [n for n, s in summary["stages"].items()
           if s["status"] not in ("ok",)]
    summary["status"] = "partial" if bad else "ok"
    write_json(os.path.join(outdir, "summary.json"), summary)
    return summary


def _formulas(blocks_path):
    blocks = []
    with open(blocks_path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                blocks.append(json.loads(line))
    import pdf_formulas as pf
    formulas = pf.detect(blocks)
    return {
        "n_formula_candidates": len(formulas),
        "formulas": formulas,
        "special_characters": pf.inventory_chars(blocks),
        "status": "ok",
        "notes": ["candidates are heuristic; verify against the page image "
                  "before quoting a formula in an answer"],
    }


def main(argv):
    pdf, outdir, ocr_mode = None, None, "auto"
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]
            i += 1
        elif a == "--ocr" and i + 1 < len(argv):
            ocr_mode = argv[i + 1]
            i += 1
        elif not a.startswith("-") and pdf is None:
            pdf = a
        i += 1
    if not pdf or not os.path.isfile(pdf):
        eprint("usage: python parse_pdf.py <file.pdf> --outdir <dir> "
               "[--ocr auto|on|off]")
        return 2
    outdir = outdir or os.path.join(".", "parsed")
    summary = run(pdf, outdir, ocr_mode)
    print(json.dumps({"status": summary["status"],
                      "stages": summary["stages"],
                      "warnings": summary["warnings"],
                      "outdir": outdir}, ensure_ascii=False, indent=2))
    return 0 if summary["status"] != "failed" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
