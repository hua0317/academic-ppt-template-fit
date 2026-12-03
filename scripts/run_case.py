#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-command orchestrator: probe -> parse -> inspect -> figures ->
draft -> build -> export -> verify -> (auto-fix once) -> result.

The harness agent's scarcest resources are model turns and wall-clock
seconds; chaining the whole pipeline into a single command removes the
orchestration failure mode (missed steps, wrong paths, budget exhausted
before any deliverable exists). Every stage runs as a subprocess of the
script next to this one, its stdout/status/seconds are captured into
<work>/stage_status.json, and the pipeline degrades honestly: a failed
stage is recorded and later stages run on what exists.

Usage:
    python run_case.py --input /input --work /app/work \
        --output /app/output [--max-slides N] [--no-autofix]
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import read_json, write_json, now_iso  # noqa: E402


def run_stage(status, name, cmd, timeout=600, cwd=None):
    """Run one stage; never raise — record and return (ok, payload)."""
    rec = {"stage": name, "cmd": " ".join(os.path.basename(c)
                                          for c in cmd),
           "started_at": now_iso()}
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable] + cmd,
                           capture_output=True, text=True,
                           timeout=timeout, cwd=cwd)
        rec["seconds"] = round(time.time() - t0, 2)
        rec["exit_code"] = p.returncode
        tail = (p.stdout or "").strip()
        rec["stdout_tail"] = tail[-600:]
        if p.returncode == 0:
            try:
                rec["summary"] = json.loads(tail)
            except Exception:
                rec["summary"] = None
        else:
            rec["stderr_tail"] = (p.stderr or "").strip()[-600:]
        ok = p.returncode == 0
    except subprocess.TimeoutExpired:
        rec["seconds"] = round(time.time() - t0, 2)
        rec["exit_code"] = None
        rec["error"] = "timeout after %ds" % timeout
        ok = False
    except Exception as exc:
        rec["seconds"] = round(time.time() - t0, 2)
        rec["exit_code"] = None
        rec["error"] = str(exc)
        ok = False
    status["stages"].append(rec)
    write_json(status["_path"], {k: v for k, v in status.items()
                                 if k != "_path"})
    return ok, rec


def script(name):
    return os.path.join(HERE, name)


def fixable_plan_patch(plan_path, verify):
    """Patch the plan for check failures that have a mechanical fix.

    Returns a list of applied fixes (empty = nothing fixable).
    """
    plan = read_json(plan_path)
    checks = (verify or {}).get("checks", {})
    fixes = []
    # dangling figure references: remove "见...Figure N" bullets whose
    # label was never inserted (verify lists them), or insert the figure
    fr = (checks.get("figure_references") or {}).get("detail") or {}
    missing = set(fr.get("referenced_but_not_inserted") or [])
    if missing:
        for s in plan.get("slides", []):
            keep = []
            for b in s.get("bullets", []):
                t = b.get("text", "")
                if any(("Figure %s" % m in t or "图 %s" % m in t or
                        "图%s" % m in t) for m in missing):
                    continue
                keep.append(b)
            if len(keep) != len(s.get("bullets", [])):
                s["bullets"] = keep
                fixes.append("removed bullets referencing un-inserted "
                             "figures %s" % sorted(missing))
    # missing speaker notes: fill mechanically from claim/bullets
    nn = (checks.get("speaker_notes") or {}).get("detail") or {}
    no_notes = set(nn.get("slides_without_notes") or [])
    if no_notes:
        for s in plan.get("slides", []):
            if s.get("n") in no_notes and not s.get("notes"):
                parts = ["本页主线：%s" % (s.get("claim") or s.get("title")
                                          or "")]
                if s.get("bullets"):
                    parts.append("按要点顺序讲解：%s。"
                                 % s["bullets"][0]["text"][:60])
                s["notes"] = "\n".join(parts)
                fixes.append("slide %s: notes filled mechanically"
                             % s.get("n"))
    if fixes:
        write_json(plan_path, plan)
    return fixes


def main(argv):
    input_dir, work, output = "/input", "/app/work", "/app/output"
    max_slides, no_autofix = None, False
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--input" and i + 1 < len(argv):
            input_dir = argv[i + 1]; i += 1
        elif a == "--work" and i + 1 < len(argv):
            work = argv[i + 1]; i += 1
        elif a == "--output" and i + 1 < len(argv):
            output = argv[i + 1]; i += 1
        elif a == "--max-slides" and i + 1 < len(argv):
            max_slides = argv[i + 1]; i += 1
        elif a == "--no-autofix":
            no_autofix = True
        i += 1
    os.makedirs(work, exist_ok=True)
    os.makedirs(output, exist_ok=True)
    status_path = os.path.join(work, "stage_status.json")
    status = {"started_at": now_iso(), "input": os.path.abspath(input_dir),
              "work": os.path.abspath(work), "output":
              os.path.abspath(output), "stages": [], "_path": status_path}

    # --- 1. probe
    ok, _ = run_stage(status, "probe_case",
                      [script("probe_case.py"), "--input", input_dir,
                       "--work", work])
    profile = read_json(os.path.join(work, "case_profile.json")) or {}
    papers = profile.get("papers") or []
    template = (profile.get("template") or {}).get("path")
    start_deck = (profile.get("starting_deck") or {}).get("path")
    hints = profile.get("constraints_hints") or {}

    # --- 2. parse EVERY supplied paper (multi-paper cases must not
    # silently drop sources); the first paper drives the cover/title
    parsed_dirs = []
    if papers:
        for pi, paper in enumerate(papers):
            pdir = os.path.join(work, "parsed" if pi == 0
                                else "parsed_%d" % (pi + 1))
            run_stage(status, "parse_pdf" if pi == 0
                      else "parse_pdf[%d]" % (pi + 1),
                      [script("parse_pdf.py"), paper["path"],
                       "--outdir", pdir, "--ocr", "auto"], timeout=600)
            parsed_dirs.append(pdir)
    parsed = parsed_dirs[0] if parsed_dirs else os.path.join(work, "parsed")
    # numeric verification must see ALL sources, not just paper 1
    if len(parsed_dirs) > 1:
        all_dir = os.path.join(work, "parsed_all")
        os.makedirs(all_dir, exist_ok=True)
        parts = []
        for pdir in parsed_dirs:
            ft = os.path.join(pdir, "fulltext.md")
            if os.path.isfile(ft):
                with open(ft, encoding="utf-8") as fh:
                    parts.append(fh.read())
        with open(os.path.join(all_dir, "fulltext.md"), "w",
                  encoding="utf-8") as fh:
            fh.write("\n\n".join(parts))

    # --- 3. inspect template (+ starting deck). No template is NOT a
    # reason to ship nothing: fall back to a real default template and
    # record the limitation, exactly as SKILL.md promises.
    tmap = os.path.join(work, "template_map.json")
    if not template:
        try:
            from pptx import Presentation
            template = os.path.join(work, "default_template.pptx")
            Presentation().save(template)
            status["stages"].append({
                "stage": "default_template", "exit_code": 0,
                "note": "no template in /input; python-pptx default "
                        "template created as a declared fallback"})
        except Exception as exc:
            status["stages"].append({
                "stage": "default_template", "exit_code": 1,
                "error": "no template and no python-pptx: %s" % exc})
            template = None
    if template:
        run_stage(status, "inspect_template",
                  [script("inspect_template.py"), template,
                   "--out", tmap])
    deck_map = None
    if start_deck:
        deck_map = os.path.join(work, "deck_map.json")
        run_stage(status, "inspect_deck",
                  [script("inspect_template.py"), start_deck,
                   "--out", deck_map])

    # --- 4. figures (one extraction per paper; fig_ids are namespaced
    # per paper so two papers never both claim "fig1")
    figdir = os.path.join(work, "figures")
    fmap_path = os.path.join(figdir, "figure_map.json")
    fig_maps = []
    for pi, paper in enumerate(papers):
        pdir = parsed_dirs[pi] if pi < len(parsed_dirs) else parsed
        outdir = figdir if pi == 0 else os.path.join(
            work, "figures_%d" % (pi + 1))
        run_stage(status, "extract_figures" if pi == 0
                  else "extract_figures[%d]" % (pi + 1),
                  [script("extract_figures.py"), paper["path"],
                   "--parsed", pdir, "--outdir", outdir], timeout=600)
        fm = read_json(os.path.join(outdir, "figure_map.json"))
        if fm:
            if pi > 0:
                for f in fm.get("figures", []):
                    f["fig_id"] = "p%d_%s" % (pi + 1, f.get("fig_id"))
                    f["source"] = paper["rel"]
            fig_maps.append(fm)
    if len(fig_maps) > 1:
        merged = {"pdf": papers[0]["rel"],
                  "figures": [f for fm in fig_maps
                              for f in fm.get("figures", [])],
                  "multi_paper": True}
        write_json(fmap_path, merged)

    # --- 5. draft plan. Content source is decided by the TASK, not by
    # which files happen to exist: deck-first when the task is an
    # edit/adapt job on the starting deck (even if a paper is present);
    # paper-first otherwise. With both, the other source is still parsed
    # and dumped for evidence/verification.
    plan_path = os.path.join(work, "slide_plan.json")
    dtxt = os.path.splitext(deck_map)[0] + "_deck_text.md" \
        if deck_map else None
    edit_intent = hints.get("mode_hint") == "edit-adapt"
    use_deck = bool(start_deck and dtxt and os.path.isfile(dtxt)
                    and (not papers or edit_intent))
    cmd = [script("draft_plan.py"), "--map", tmap, "--out", plan_path,
           "--profile", os.path.join(work, "case_profile.json")]
    if use_deck:
        cmd += ["--from-deck", dtxt]
    else:
        for pdir in parsed_dirs or [parsed]:
            cmd += ["--parsed", pdir]
    if os.path.isfile(fmap_path):
        cmd += ["--figures", fmap_path]
    if max_slides:
        cmd += ["--max-slides", max_slides]
    ok_plan, _ = run_stage(status, "draft_plan", cmd)

    # --- 6. build
    deck_out = os.path.join(output, "deck.pptx")
    if template and os.path.isfile(plan_path):
        cmd = [script("build_deck.py"), "--template", template,
               "--map", tmap, "--plan", plan_path,
               "--out", deck_out, "--work", work]
        if os.path.isfile(fmap_path):
            cmd += ["--figures", fmap_path]
        run_stage(status, "build_deck", cmd)
    else:
        status["stages"].append({"stage": "build_deck", "skipped":
                                 "no template or no plan"})

    # --- 7. export (auto-degrades without soffice)
    render_dir = os.path.join(work, "render")
    render_rep = os.path.join(render_dir, "render_report.json")
    if os.path.isfile(deck_out):
        run_stage(status, "export_render",
                  [script("export_render.py"), "--deck", deck_out,
                   "--map", tmap, "--outdir", render_dir], timeout=600)

    # --- 8. verify
    vrep = os.path.join(work, "verify_report.json")

    def do_verify():
        # in multi-paper runs the fact spot-check reads the concatenated
        # fulltext of every source, so paper-2 numbers are not "unmatched"
        vparsed = os.path.join(work, "parsed_all") \
            if len(parsed_dirs) > 1 else parsed
        cmd = [script("verify_deck.py"), "--deck", deck_out,
               "--template", template or "", "--plan", plan_path,
               "--build", os.path.join(work, "build_log.json"),
               "--parsed", vparsed, "--out", vrep,
               "--profile", os.path.join(work, "case_profile.json")]
        if os.path.isfile(render_rep):
            cmd += ["--render", render_rep]
        return run_stage(status, "verify_deck", cmd)

    if os.path.isfile(deck_out):
        do_verify()

    # --- 9. one mechanical auto-fix pass (plan-level issues only)
    verify = read_json(vrep)
    failing = [n for n, c in (verify or {}).get("checks", {}).items()
               if not c.get("pass")]
    auto_fixed = []
    if failing and not no_autofix and os.path.isfile(plan_path):
        auto_fixed = fixable_plan_patch(plan_path, verify)
        if auto_fixed and os.path.isfile(deck_out):
            run_stage(status, "build_deck(autofix)",
                      [script("build_deck.py"), "--template", template,
                       "--map", tmap, "--plan", plan_path,
                       "--figures", fmap_path, "--out", deck_out,
                       "--work", work])
            run_stage(status, "export_render(autofix)",
                      [script("export_render.py"), "--deck", deck_out,
                       "--map", tmap, "--outdir", render_dir],
                      timeout=600)
            do_verify()
            verify = read_json(vrep)
            failing = [n for n, c in (verify or {}).get("checks", {})
                       .items() if not c.get("pass")]

    # --- 10. result.json (always, honest)
    case_path = os.path.join(input_dir, "case.json")
    cmd = [script("build_result.py"), "--case", case_path,
           "--work", work, "--outdir", output, "--deck", deck_out]
    if os.path.isfile(render_rep):
        cmd += ["--render", render_rep]
    ok_res, _ = run_stage(status, "build_result", cmd)

    total_s = round(sum(s.get("seconds") or 0
                        for s in status["stages"]), 2)
    # the agent reads THIS stdout: turn every remaining verify failure
    # into a concrete next action, so Phase B never starts from a blank
    # read of the report
    next_actions = []
    if failing and os.path.isfile(plan_path):
        checks = (verify or {}).get("checks", {})
        if "language_matches_task" in failing:
            hint = (checks["language_matches_task"]["detail"].get("hint")
                    or "the task language")
            next_actions.append(
                "TRANSLATE slide_plan.json titles/claims/bullets into %s "
                "(keep evidence.quote verbatim), then run the four "
                "rebuild commands in SKILL.md Phase C" % hint)
        if "action_titles" in failing:
            pages = checks["action_titles"]["detail"] \
                .get("label_titled_pages", [])
            next_actions.append(
                "REWRITE label titles on slides %s into one-sentence "
                "conclusion titles carrying the page's key number"
                % [p.get("slide") for p in pages])
        if "figure_references" in failing:
            next_actions.append(
                "FIX dangling figure references listed in "
                "verify_report.json (insert the figure or drop the "
                "reference)")
        if "numeric_fact_spotcheck" in failing:
            next_actions.append(
                "RE-CHECK the listed numbers against fulltext.md; "
                "correct or remove any not found verbatim")
        if "render_consistency" in failing:
            next_actions.append(
                "render check open (often no LibreOffice locally): if "
                "soffice exists, re-run export_render.py; otherwise it "
                "is an honest recorded uncertainty, no action")
    summary = {"mode": "deck-first" if use_deck else "paper-first",
               "stages_ok": sum(1 for s in status["stages"]
                                if s.get("exit_code") == 0),
               "stages_total": len(status["stages"]),
               "stage_seconds": total_s,
               "auto_fixes": auto_fixed,
               "verify_failing": failing,
               "next_actions": next_actions,
               "result_json": os.path.join(output, "result.json")
               if ok_res else None,
               "status_log": status_path}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
