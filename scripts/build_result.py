#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble /app/output/result.json and copy every artifact it cites.

The result keeps the runtime contract: case_id, every original
output_contract field (unknown fields become null AND an explicit
uncertainty — never silently dropped), honest status, sources,
per-slide evidence map, uncertainties, tool provenance and a change
record with artifact hashes.

Usage:
    python build_result.py --case /input/case.json --work /app/work \
        --outdir /app/output --deck /app/output/deck.pptx \
        [--render /app/work/render/render_report.json]
"""
import hashlib
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import read_json, write_json, write_text, now_iso  # noqa: E402


def _ghost_deck(plan, ev_map):
    """Title + claim chain with per-page evidence locators: reading only
    this file should retell the paper's argument (ghost-deck test)."""
    slides = (plan or {}).get("slides") or []
    if not slides:
        return ""
    lines = ["# Ghost deck — 标题主张链", "",
             "只按顺序读下面的主张行，应当讲完整个论证；"
             "讲不通就先修 slide_plan.json 的标题与 claim。", ""]
    ev_pages = {str(p.get("slide")): p for p in
                ((ev_map or {}).get("pages") or [])}
    for s in slides:
        n = s.get("n")
        title = (s.get("title") or "").strip()
        claim = (s.get("claim") or "").strip()
        lines.append("%s. **%s**" % (n, title or "(untitled)"))
        if claim and claim != title:
            lines.append("   主张：%s" % claim)
        ev = (ev_pages.get(str(n)) or {}).get("evidence") or []
        locs = []
        for e in (ev if isinstance(ev, list) else [])[:3]:
            if isinstance(e, dict) and (e.get("source") or e.get("page")):
                locs.append("%s p%s" % (e.get("source") or "paper",
                                        e.get("page", "?")))
        if locs:
            lines.append("   证据：%s" % "; ".join(locs))
    return "\n".join(lines) + "\n"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy(src, outdir, sub=""):
    if not src or not os.path.isfile(src):
        return None
    d = os.path.join(outdir, sub) if sub else outdir
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, os.path.basename(src))
    if os.path.abspath(src) != os.path.abspath(dst):
        shutil.copy2(src, dst)
    return dst


def _evidence_map(build_log, figure_map):
    pages = []
    fig_src = {f["fig_id"]: f for f in (figure_map or {}).get("figures", [])}
    for s in (build_log or {}).get("slides", []):
        evs = []
        for e in s.get("evidence") or []:
            item = dict(e)
            fid = item.get("figure") or item.get("fig_id")
            if fid and fid in fig_src:
                f = fig_src[fid]
                item.setdefault("page", f.get("page"))
                item.setdefault("source", os.path.basename(
                    (figure_map or {}).get("pdf", "")) or f.get("source"))
                item.setdefault("caption", f.get("caption"))
            evs.append(item)
        pages.append({"slide": s.get("n"), "page_type": s.get("page_type"),
                      "layout": s.get("layout"), "claim": s.get("claim"),
                      "evidence": evs,
                      "moved_to_notes":
                          (s.get("report") or {}).get("moved_to_notes"),
                      "warnings": (s.get("report") or {}).get("warnings")})
    return {"mapping_rule": "every slide lists the source locations "
            "(pdf page / block_id / figure id) its claims and figures "
            "come from; empty evidence means a structural page (cover, "
            "outline) with no factual claim",
            "pages": pages}


def main(argv):
    case_p = work = outdir = deck = render_p = plan_p = None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--case" and i + 1 < len(argv):
            case_p = argv[i + 1]; i += 1
        elif a == "--work" and i + 1 < len(argv):
            work = argv[i + 1]; i += 1
        elif a == "--outdir" and i + 1 < len(argv):
            outdir = argv[i + 1]; i += 1
        elif a == "--deck" and i + 1 < len(argv):
            deck = argv[i + 1]; i += 1
        elif a == "--plan" and i + 1 < len(argv):
            plan_p = argv[i + 1]; i += 1
        elif a == "--render" and i + 1 < len(argv):
            render_p = argv[i + 1]; i += 1
        i += 1
    work = work or "/app/work"
    outdir = outdir or "/app/output"
    os.makedirs(outdir, exist_ok=True)

    case = read_json(case_p) if case_p else None
    profile = read_json(os.path.join(work, "case_profile.json"))
    build_log = read_json(os.path.join(work, "build_log.json"))
    verify = read_json(os.path.join(work, "verify_report.json"))
    fmap = read_json(os.path.join(work, "figures", "figure_map.json")) or \
        read_json(os.path.join(work, "figure_map.json"))
    render = read_json(render_p) if render_p else read_json(
        os.path.join(work, "render", "render_report.json"))

    uncertainties, changes = [], []

    # --- main artifact
    deck_out = _copy(deck, outdir)
    artifacts = []
    if deck_out:
        artifacts.append({"path": deck_out, "kind": "editable-pptx",
                          "sha256": _sha256(deck_out)})
    else:
        uncertainties.append("deck.pptx was not produced (build stage "
                             "failed or not run)")
    # --- render artifacts (contract paths must point at the DELIVERED
    # copies under /app/output, not at the intermediate work directory)
    pdf_out = None
    png_out = None
    if render:
        pdf_out = _copy(render.get("pdf"), outdir, "render")
        if pdf_out:
            artifacts.append({"path": pdf_out, "kind": "rendered-pdf",
                              "sha256": _sha256(pdf_out)})
        png_dir = render.get("png_dir")
        if png_dir and os.path.isdir(png_dir):
            dst_dir = os.path.join(outdir, "render", "png")
            os.makedirs(dst_dir, exist_ok=True)
            n = 0
            for f in sorted(os.listdir(png_dir)):
                if f.endswith(".png"):
                    shutil.copy2(os.path.join(png_dir, f), dst_dir)
                    n += 1
            png_out = dst_dir
            artifacts.append({"path": dst_dir, "kind": "rendered-png-pages",
                              "pages": n})
        if render.get("error"):
            uncertainties.append("export: " + render["error"])
        for fs in render.get("font_substitutions", []):
            uncertainties.append("font: %s — %s" % (
                fs.get("theme_font"), fs.get("status")))
    else:
        uncertainties.append("no render report; pptx<->PDF consistency "
                             "not checked in this run")

    # --- supporting records
    ev_map = _evidence_map(build_log, fmap)
    write_json(os.path.join(outdir, "evidence_map.json"), ev_map)
    artifacts.append({"path": os.path.join(outdir, "evidence_map.json"),
                      "kind": "evidence-mapping"})
    # --- ghost deck: the argument spine, readable in one minute
    plan_full = read_json(plan_p) if plan_p else read_json(
        os.path.join(work, "slide_plan.json"))
    if not plan_full and build_log:
        # fall back to the build log, which carries n/title/claim/type
        plan_full = {"slides": [
            {"n": s.get("n"), "title": s.get("title"),
             "claim": s.get("claim"),
             "page_type": s.get("page_type")}
            for s in build_log.get("slides", [])]}
    ghost = _ghost_deck(plan_full, ev_map)
    if ghost:
        write_text(os.path.join(outdir, "ghost_deck.md"), ghost)
        artifacts.append({"path": os.path.join(outdir, "ghost_deck.md"),
                          "kind": "argument-spine"})
    for src, sub, kind in [
            (os.path.join(work, "build_log.json"), "", "build-log"),
            (os.path.join(work, "verify_report.json"), "", "verify-report"),
            (os.path.join(work, "verify_report.md"), "", "verify-report-md"),
            (os.path.join(work, "template_map.json"), "", "template-map"),
            (os.path.join(work, "template_map.md"), "", "template-map-md"),
            (os.path.join(work, "case_profile.json"), "", "case-profile"),
            (os.path.join(work, "figures", "figure_map.json"),
             "", "figure-map")]:
        dst = _copy(src, outdir, sub)
        if dst:
            artifacts.append({"path": dst, "kind": kind})

    # --- status
    if not deck_out:
        status = "failed"
    else:
        issues = []
        if verify:
            issues = [n for n, c in verify.get("checks", {}).items()
                      if not c.get("pass")]
            # a verify report older than the deck describes a DIFFERENT
            # artifact; never deliver on stale evidence
            vp = os.path.join(work, "verify_report.json")
            try:
                if os.path.getmtime(vp) < os.path.getmtime(deck_out) - 2:
                    issues.append("stale_verify_report")
                    uncertainties.append(
                        "verify_report.json predates the delivered deck; "
                        "re-run verify_deck.py after the last build")
            except OSError:
                pass
        else:
            uncertainties.append("no verify_report found; the deck was "
                                 "not re-checked after building")
        if issues or (render and render.get("error")) or not render \
                or not verify:
            status = "partial"
            if issues:
                uncertainties.append(
                    "verify_deck reported open checks: %s; see "
                    "verify_report.json" % ", ".join(issues))
        else:
            status = "complete"

    changes.append({
        "at": now_iso(),
        "actor": "academic-ppt-template-fit skill",
        "what": "built deck from template + slide plan; exported and "
                "verified; assembled result.json",
        "engine": (build_log or {}).get("engine"),
        "verify_overall": (verify or {}).get("overall")})
    # efficiency/reproducibility evidence: per-stage exit codes and
    # seconds from the orchestrator, plus what the auto-fix pass changed
    stages = read_json(os.path.join(work, "stage_status.json"))
    if stages:
        sts = stages.get("stages", [])
        changes.append({
            "at": now_iso(), "actor": "run_case.py",
            "what": "pipeline: %d/%d stages exit 0, %.1f s total"
                    % (sum(1 for s in sts if s.get("exit_code") == 0),
                       len(sts),
                       sum(s.get("seconds") or 0 for s in sts)),
            "stages": [{"stage": s.get("stage"),
                        "exit_code": s.get("exit_code"),
                        "seconds": s.get("seconds")} for s in sts]})

    sources = []
    if profile:
        for p in profile.get("papers", []):
            sources.append({"path": p["rel"], "kind": "paper",
                            "bytes": p["bytes"]})
        if profile.get("template"):
            sources.append({"path": profile["template"]["rel"],
                            "kind": "template"})
        else:
            uncertainties.append(
                "no template was supplied in the input; the deck was "
                "built on a generated default template (declared "
                "fallback, not the organiser's design)")
        if profile.get("starting_deck"):
            sources.append({"path": profile["starting_deck"]["rel"],
                            "kind": "starting-deck"})
    tools = {}
    if profile:
        t = profile.get("tools", {})
        tools = {"python": t.get("python"),
                 "python_pptx": t.get("python_pptx"),
                 "pymupdf": t.get("pymupdf"),
                 "soffice": (t.get("soffice") or {}).get("path")
                 if isinstance(t.get("soffice"), dict) else None,
                 "build_engine": (build_log or {}).get("engine")}

    case_id = (case or {}).get("case_id") or (case or {}).get("id")
    if case_id is None and isinstance(case, dict):
        for v in case.values():
            if isinstance(v, dict) and (v.get("case_id") or v.get("id")):
                case_id = v.get("case_id") or v.get("id")
                break

    result = {
        "case_id": case_id,
        "status": status,
        "deck": deck_out,
        "slide_count": len((build_log or {}).get("slides", [])),
        "evidence_map": os.path.join(outdir, "evidence_map.json"),
        "render": {"pdf": pdf_out,
                   "pdf_pages": (render or {}).get("pdf_pages"),
                   "png_dir": png_out,
                   "png_pages": (render or {}).get("png_pages"),
                   "font_substitutions":
                       (render or {}).get("font_substitutions")},
        "verification": (verify or {}).get("overall"),
        "sources": sources,
        "tools": tools,
        "uncertainties": uncertainties,
        "change_log": changes,
        "artifacts": artifacts,
    }

    # --- echo the original output_contract fields (may sit one level deep),
    # mapping field names onto the artifacts this run actually produced
    oc = (case or {}).get("output_contract")
    if oc is None and isinstance(case, dict):
        for v in case.values():
            if isinstance(v, dict) and "output_contract" in v:
                oc = v["output_contract"]
                break

    def _contract_value(field):
        f = field.lower()
        # specific semantic fields first; generic nouns last. Order
        # matters: "change_records" must not be swallowed by "record",
        # and "render_pdf" must not be swallowed by "deck".
        if re.search(r"uncertaint|不确定", f):
            return uncertainties
        if re.search(r"change|修改记录|变更", f):
            return changes
        if re.search(r"^sources?$|来源|source_files|输入", f):
            return sources
        if re.search(r"slide_?count|page_?count|页数", f):
            return result["slide_count"]
        if re.search(r"ghost|spine|主线|argument", f):
            return os.path.join(outdir, "ghost_deck.md") if ghost else None
        if re.search(r"evidence|map|溯源|证据|映射", f):
            return result["evidence_map"]
        if re.search(r"pdf|render|preview|导出|渲染|png", f):
            return pdf_out or (render or {}).get("pdf")
        if re.search(r"pptx|deck|presentation|演示|幻灯", f):
            return deck_out
        if re.search(r"note|讲稿|备注|讲者", f):
            return "speaker notes embedded in deck.pptx (per slide)"
        if re.search(r"status|状态", f):
            return status
        if re.search(r"verif|check|校验|核对|qa", f):
            return os.path.join(outdir, "verify_report.json") \
                if verify else None
        if re.search(r"log|record|版本|记录", f):
            return os.path.join(outdir, "build_log.json") \
                if build_log else None
        if re.search(r"artifact|产物|deliverable", f):
            return artifacts
        return None

    if isinstance(oc, dict):
        for field in oc:
            if field in result:
                continue
            val = _contract_value(field)
            result[field] = val
            if val is None:
                uncertainties.append(
                    "output_contract field %r has no dedicated producer in "
                    "this skill run; set to null" % field)
    elif isinstance(oc, list):
        result["output_contract_fields"] = oc

    result["uncertainties"] = uncertainties
    write_json(os.path.join(outdir, "result.json"), result)
    print(json.dumps({"status": status, "case_id": result["case_id"],
                      "deck": deck_out,
                      "uncertainties": len(uncertainties),
                      "result": os.path.join(outdir, "result.json")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
