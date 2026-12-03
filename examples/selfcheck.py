#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end self-check on the SYNTHETIC fixture (not a contest case).

Pipeline: make_fixture -> probe_case -> parse_pdf -> inspect_template ->
extract_figures -> build_deck (both engines) -> verify_deck ->
export_render (degrades honestly without LibreOffice) -> build_result.

Assertions cover: template inheritance chain, theme byte-identity,
planned figures embedded with preserved aspect ratio, speaker notes on
every slide, overflow policy (bullets moved to notes, never below the
font ladder minimum), numeric fact spot-check against the source, and
the result.json contract fields.

Usage:  python selfcheck.py [workdir]

The workdir defaults to a fresh directory under the system temp dir —
never inside the skill package, so a self-check run can never leave
binary artifacts (pdf/png/pptx) behind in the submission directory
(the platform precheck rejects non-whitelist file types).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
OUT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else \
    tempfile.mkdtemp(prefix="pptfit_selfcheck_")
FIX = os.path.join(OUT, "fixture")
WORK = os.path.join(OUT, "work")
OUTPUT = os.path.join(OUT, "output")

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name,
                         (" — " + detail) if detail and not ok else ""))


def run(script, *args, expect=0):
    cmd = [sys.executable, os.path.join(SCRIPTS, script)] + list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if p.returncode != expect:
        print("---- %s stdout ----\n%s\n---- stderr ----\n%s"
              % (script, p.stdout[-2000:], p.stderr[-2000:]))
    return p


def read(path):
    try:
        return open(path, encoding="utf-8").read()
    except Exception:
        return ""


def make_plan(path, figdir):
    fig1 = os.path.join(figdir, "fig1.png")
    fig2 = os.path.join(figdir, "fig2.png")
    plan = {
        "case_id": "fixture-001",
        "language": "zh",
        "audience": "组会（导师与同学）",
        "duration_minutes": 10,
        "replace_existing": True,
        "add_page_numbers": True,
        "slides": [
            {"n": 1, "layout": "Title Slide", "page_type": "cover",
             "title": "覆盖引导解码用于合成信号恢复",
             "subtitle": "Alice Testauthor 等 · 组会汇报 · 10 分钟",
             "notes": "开场 30 秒：说明选题动机与汇报结构。"},
            {"n": 2, "layout": "Title and Content", "page_type": "outline",
             "title": "汇报提纲",
             "bullets": [
                 {"text": "研究问题：低采样率下的信号恢复", "level": 1},
                 {"text": "方法：覆盖引导的迭代解码", "level": 1},
                 {"text": "结果：91.4% 恢复准确率", "level": 1},
                 {"text": "局限与结论", "level": 1}],
             "notes": "用 20 秒交代四段式主线。"},
            {"n": 3, "layout": "Title and Content", "page_type": "content",
             "title": "研究问题与动机",
             "claim": "低采样率下现有恢复方法精度不足",
             "bullets": [
                 {"text": "采样率 0.25 时基线方法准确率仅 80.1%",
                  "level": 1,
                  "evidence": [{"page": 1, "quote": "outperforming the "
                                "strongest baseline by 11.3 points"}]},
                 {"text": "目标：在低采样率下稳定提升恢复精度", "level": 1}],
             "notes": "强调问题设定：合成基准含 2400 条信号。"},
            {"n": 4, "layout": "Two Content", "page_type": "figure",
             "title": "方法：覆盖引导解码（CovDec）",
             "claim": "覆盖图重加权残差使残差快速衰减",
             "bullets": [
                 {"text": "维护采样支撑集的覆盖图", "level": 1,
                  "evidence": [{"page": 2, "quote": "keeps a running "
                                "coverage map"}]},
                 {"text": "每次迭代后重加权残差", "level": 1},
                 {"text": "单次扫描 O(n log n) 时间、128 MB 内存",
                  "level": 1,
                  "evidence": [{"page": 2, "quote": "O(n log n) time and "
                                "128 MB"}]}],
             "figure": {"fig_id": "fig1", "image": fig1,
                        "label": "Figure 1",
                        "caption": "CovDec 残差随迭代衰减"},
             "notes": "指图讲解：横轴迭代次数，纵轴残差。"},
            {"n": 5, "layout": "Two Content", "page_type": "figure",
             "title": "结果：准确率全面领先",
             "claim": "CovDec 在采样率 0.25 达到 91.4%，领先 11.3 个百分点",
             "bullets": [
                 {"text": "采样率 0.25：CovDec 91.4% vs 贪心 80.1%",
                  "level": 1,
                  "evidence": [{"page": 3, "quote": "91.4"}]},
                 {"text": "F1：0.90 vs 0.79", "level": 1,
                  "evidence": [{"page": 3, "quote": "0.90 versus 0.79"}]},
                 {"text": "采样率低于 0.30 时差距进一步拉大", "level": 1}],
             "figure": {"fig_id": "fig2", "image": fig2,
                        "label": "Figure 2",
                        "caption": "不同采样率下的恢复准确率"},
             "notes": "对照 Figure 2 的两条曲线讲差距。"},
            {"n": 6, "layout": "Title and Content", "page_type": "content",
             "title": "局限",
             "claim": "方法假设噪声平稳，支撑集漂移时退化",
             "bullets": [
                 {"text": "假设噪声模型平稳", "level": 1,
                  "evidence": [{"page": 4, "quote": "stationary noise "
                                "model"}]},
                 {"text": "支撑集随时间漂移时性能退化", "level": 1}],
             "notes": "主动说明边界条件，预防评委追问。"},
            {"n": 7, "layout": "Title and Content",
             "page_type": "conclusion",
             "title": "结论",
             "claim": "覆盖引导在静态采样设定下是实用的改进",
             "bullets": [
                 {"text": "低采样率下准确率提升 11.3 个百分点",
                  "level": 1},
                 {"text": "内存开销 modest（128 MB）", "level": 1}],
             "notes": "一句话收束：静态场景推荐使用。"},
            {"n": 8, "layout": "Title and Content",
             "page_type": "content",
             "title": "讨论与问答（溢出策略演示页）",
             "bullets": [{"text": "备用要点 %d：用于演示溢出时移动到备注"
                          "而不压缩字号的策略，句子需要足够长才能占满一"
                          "行以上的空间并触发估算器的换行累计" % i,
                          "level": 1} for i in range(1, 16)],
             "notes": "此页故意放入 15 条长要点，验证溢出处理。"},
        ],
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(plan, fh, ensure_ascii=False, indent=2)


def main():
    os.makedirs(OUT, exist_ok=True)
    print("selfcheck workdir: %s" % OUT)
    subprocess.run([sys.executable, os.path.join(HERE, "make_fixture.py"),
                    FIX], check=True, capture_output=True, timeout=300)
    check("fixture generated",
          os.path.isfile(os.path.join(FIX, "paper.pdf")) and
          os.path.isfile(os.path.join(FIX, "template.pptx")))

    tpl = os.path.join(FIX, "template.pptx")
    paper = os.path.join(FIX, "paper.pdf")
    parsed = os.path.join(WORK, "parsed")
    figdir = os.path.join(WORK, "figures")
    tmap = os.path.join(WORK, "template_map.json")

    p = run("probe_case.py", "--input", FIX, "--work", WORK)
    check("probe_case", p.returncode == 0)
    prof = json.load(open(os.path.join(WORK, "case_profile.json"),
                          encoding="utf-8"))
    check("probe found template+paper",
          prof.get("template") and prof.get("papers"))

    p = run("parse_pdf.py", paper, "--outdir", parsed)
    check("parse_pdf", p.returncode == 0)

    p = run("inspect_template.py", tpl, "--out", tmap)
    check("inspect_template", p.returncode == 0)
    tm = json.load(open(tmap, encoding="utf-8"))
    check("template has >=11 layouts", len(tm["layouts"]) >= 11,
          str(len(tm["layouts"])))

    # starting deck: full text + notes must be dumped for re-planning
    deck_in = os.path.join(FIX, "deck.pptx")
    dmap = os.path.join(WORK, "deck_map.json")
    run("inspect_template.py", deck_in, "--out", dmap)
    dtxt = read(os.path.join(WORK, "deck_map_deck_text.md"))
    check("starting deck text dumped",
          "STARTING-DECK-MARKER-9x7" in dtxt and
          "OLD-NOTES-MARKER-4f2" in dtxt, dtxt[:120])

    # --- run_case orchestrator: paper-first end-to-end in one command
    rc_work = os.path.join(WORK, "rc_work")
    rc_out = os.path.join(WORK, "rc_output")
    p = run("run_case.py", "--input", FIX, "--work", rc_work,
            "--output", rc_out, "--max-slides", "8")
    check("run_case paper-first", p.returncode == 0)
    rc_res = os.path.join(rc_out, "result.json")
    if os.path.isfile(rc_res):
        rj = json.load(open(rc_res, encoding="utf-8"))
        check("run_case result honest", rj.get("status") in
              ("complete", "partial"), str(rj.get("status")))
        check("run_case deck built", os.path.isfile(
            os.path.join(rc_out, "deck.pptx")))
        check("run_case 8 slides vs task", rj.get("slide_count") == 8,
              str(rj.get("slide_count")))
        ss = json.load(open(os.path.join(rc_work, "stage_status.json"),
                            encoding="utf-8"))
        n_ok = sum(1 for s in ss["stages"] if s.get("exit_code") == 0)
        check("run_case stages all ok", n_ok == len(ss["stages"]),
              "%d/%d" % (n_ok, len(ss["stages"])))
        # ghost deck: the argument spine must ship as an output artifact
        gd = os.path.join(rc_out, "ghost_deck.md")
        gd_ok = os.path.isfile(gd) and "**" in open(
            gd, encoding="utf-8").read()
        check("run_case ghost_deck.md", gd_ok)
        # figures carry semantic alt text in the delivered deck
        vrep = os.path.join(rc_work, "verify_report.json")
        if os.path.isfile(vrep):
            cc = json.load(open(vrep, encoding="utf-8"))["checks"]
            check("run_case figure alt text",
                  cc.get("figure_alt_text", {}).get("pass"))
            # v2.1 content gates: the raw mechanical draft (English
            # paper, 中文 task) must FAIL both gates loudly, with the
            # fix instructions attached, so the harness agent cannot
            # overlook Phase B
            check("gate fires: language on raw draft",
                  cc.get("language_matches_task", {}).get("pass")
                  is False,
                  json.dumps(cc.get("language_matches_task", {}),
                             ensure_ascii=False)[:160])
            check("gate fires: action titles on raw draft",
                  cc.get("action_titles", {}).get("pass") is False,
                  json.dumps(cc.get("action_titles", {}),
                             ensure_ascii=False)[:160])
            # simulated Phase B: Chinese action titles + translated
            # bullets (numbers only from the fixture paper) -> both
            # gates must flip to PASS
            plan1 = json.load(open(os.path.join(
                rc_work, "slide_plan.json"), encoding="utf-8"))
            REAL = ("91.4", "0.25", "11.3", "0.90", "2400", "128")
            for s in plan1["slides"]:
                pt = s.get("page_type")
                if pt in ("content", "section", "figure"):
                    s["title"] = "结论：CovDec 在低采样率 %s 下恢复" \
                        "准确率 91.4%%" % REAL[1]
                    s["claim"] = "CovDec 在采样率 0.25 达到 91.4%，" \
                        "领先最强基线 11.3 个百分点。"
                    for b in s.get("bullets", []):
                        b["text"] = "在 %s 采样率下准确率达到 91.4%%。" \
                            % REAL[1]
                elif pt in ("conclusion", "qa"):
                    # a REAL Phase B translates these pages too — the
                    # gate must demand exactly that completeness
                    for b in s.get("bullets", []):
                        b["text"] = "结论要点：CovDec 以 128 MB 内存" \
                            "在 2400 条信号上达到 0.90 的 F1。"
                elif pt == "cover":
                    s["subtitle"] = "汇报人：测试作者 · 组会汇报"
            zh_plan = os.path.join(rc_work, "slide_plan_zh.json")
            with open(zh_plan, "w", encoding="utf-8") as fh:
                json.dump(plan1, fh, ensure_ascii=False)
            zh_deck = os.path.join(rc_out, "deck_zh.pptx")
            run("build_deck.py", "--template", tpl, "--map", tmap,
                "--plan", zh_plan, "--figures",
                os.path.join(rc_work, "figures", "figure_map.json"),
                "--out", zh_deck, "--work",
                os.path.join(rc_work, "zh"))
            zvr = os.path.join(rc_work, "zh", "verify_report.json")
            run("verify_deck.py", "--deck", zh_deck, "--template", tpl,
                "--plan", zh_plan, "--build",
                os.path.join(rc_work, "zh", "build_log.json"),
                "--parsed", os.path.join(rc_work, "parsed"),
                "--out", zvr, "--profile",
                os.path.join(rc_work, "case_profile.json"))
            zc = json.load(open(zvr, encoding="utf-8"))["checks"]
            check("gate passes: language after Phase B",
                  zc.get("language_matches_task", {}).get("pass"),
                  json.dumps(zc.get("language_matches_task", {}),
                             ensure_ascii=False)[:160])
            check("gate passes: action titles after Phase B",
                  zc.get("action_titles", {}).get("pass"),
                  json.dumps(zc.get("action_titles", {}),
                             ensure_ascii=False)[:160])
            check("numbers still traced after Phase B",
                  zc.get("numeric_fact_spotcheck", {}).get("pass"),
                  json.dumps(zc.get("numeric_fact_spotcheck", {}),
                             ensure_ascii=False)[:200])

    # --- run_case deck-first (edit/adapt: no paper, only template+deck)
    deckonly = os.path.join(WORK, "deckonly_input")
    os.makedirs(deckonly, exist_ok=True)
    for f in ("template.pptx", "deck.pptx", "case.json", "task.md"):
        shutil.copy2(os.path.join(FIX, f),
                     os.path.join(deckonly, f))
    os.rename(os.path.join(deckonly, "deck.pptx"),
              os.path.join(deckonly, "old_deck.pptx"))
    p = run("run_case.py", "--input", deckonly,
            "--work", os.path.join(WORK, "rc_work2"),
            "--output", os.path.join(WORK, "rc_output2"))
    check("run_case deck-first", p.returncode == 0)
    rj2p = os.path.join(WORK, "rc_output2", "result.json")
    if os.path.isfile(rj2p):
        rj2 = json.load(open(rj2p, encoding="utf-8"))
        plan2 = json.load(open(os.path.join(WORK, "rc_work2",
                                            "slide_plan.json"),
                               encoding="utf-8"))
        all_text = json.dumps(plan2, ensure_ascii=False)
        check("deck-first migrated old content",
              "STARTING-DECK-MARKER-9x7" in all_text,
              all_text[:150])
        check("deck-first no None-prefix text",
              "None:" not in all_text)
        ev_srcs = [e.get("source", "") for s in plan2["slides"]
                   for b in s.get("bullets", [])
                   for e in b.get("evidence", [])]
        check("deck-first evidence cites old deck",
              any("old_deck.pptx" in s for s in ev_srcs),
              str(ev_srcs[:2]))

    # --- S1: a RICH output_contract must be fully populated, with the
    # right types (sources/uncertainty/change_records are lists, not
    # nulls or file-path strings) and render paths pointing at /output
    cdir = os.path.join(WORK, "contract_input")
    os.makedirs(cdir, exist_ok=True)
    for f in ("template.pptx", "paper.pdf", "task.md"):
        shutil.copy2(os.path.join(FIX, f), os.path.join(cdir, f))
    fields = ["deck_pptx", "render_pdf", "evidence_map", "speaker_notes",
              "status", "sources", "uncertainty", "change_records",
              "verification", "slide_count", "ghost_deck"]
    with open(os.path.join(cdir, "case.json"), "w", encoding="utf-8") as fh:
        json.dump({"case_id": "contract-full",
                   "output_contract": {k: "required" for k in fields}}, fh)
    p = run("run_case.py", "--input", cdir,
            "--work", os.path.join(WORK, "rc_work_contract"),
            "--output", os.path.join(WORK, "rc_output_contract"))
    crp = os.path.join(WORK, "rc_output_contract", "result.json")
    if os.path.isfile(crp):
        cr = json.load(open(crp, encoding="utf-8"))
        missing = [k for k in fields
                   if k not in cr or cr[k] is None]
        # render_pdf is legitimately null on machines without soffice
        check("contract fields populated",
              not [m for m in missing if m != "render_pdf"],
              "missing=%s" % missing)
        check("contract sources is list", isinstance(cr.get("sources"),
                                                     list))
        check("contract uncertainty is list",
              isinstance(cr.get("uncertainty"), list))
        check("contract change_records is list",
              isinstance(cr.get("change_records"), list),
              type(cr.get("change_records")).__name__)
        rpdf = (cr.get("render") or {}).get("pdf")
        check("render pdf points into output dir",
              rpdf is None or os.path.dirname(
                  os.path.abspath(rpdf)).startswith(os.path.abspath(
                      os.path.join(WORK, "rc_output_contract"))),
              str(rpdf))

    # --- S2: no template in the input -> declared default-template
    # fallback still produces an editable deck (never a silent skip)
    ndir = os.path.join(WORK, "notemplate_input")
    os.makedirs(ndir, exist_ok=True)
    for f in ("paper.pdf", "task.md", "case.json"):
        shutil.copy2(os.path.join(FIX, f), os.path.join(ndir, f))
    run("run_case.py", "--input", ndir,
        "--work", os.path.join(WORK, "rc_work_notpl"),
        "--output", os.path.join(WORK, "rc_output_notpl"))
    check("no-template fallback deck built",
          os.path.isfile(os.path.join(WORK, "rc_output_notpl",
                                      "deck.pptx")))

    # --- S3: paper AND starting deck, task says ADAPT the old deck ->
    # deck-first wins; the old content must survive
    edir = os.path.join(WORK, "editadapt_input")
    os.makedirs(edir, exist_ok=True)
    for f in ("template.pptx", "paper.pdf", "case.json"):
        shutil.copy2(os.path.join(FIX, f), os.path.join(edir, f))
    shutil.copy2(deck_in, os.path.join(edir, "old_deck.pptx"))
    with open(os.path.join(edir, "task.md"), "w", encoding="utf-8") as fh:
        fh.write("在 template.pptx 模板下改编现有 old_deck.pptx，保留旧稿"
                 "核心内容并适配为 8 页中文组会汇报，时长 10 分钟。\n")
    run("run_case.py", "--input", edir,
        "--work", os.path.join(WORK, "rc_work_edit"),
        "--output", os.path.join(WORK, "rc_output_edit"))
    ep = os.path.join(WORK, "rc_work_edit", "slide_plan.json")
    if os.path.isfile(ep):
        etxt = open(ep, encoding="utf-8").read()
        check("edit/adapt keeps old deck content",
              "STARTING-DECK-MARKER-9x7" in etxt)
        check("edit/adapt evidence cites old deck",
              "old_deck.pptx" in etxt)

    # --- S4: two papers -> both parsed, both listed as sources, figure
    # ids namespaced, and the fact-check corpus spans both papers
    mdir = os.path.join(WORK, "multipaper_input")
    os.makedirs(mdir, exist_ok=True)
    for f in ("template.pptx", "case.json", "task.md"):
        shutil.copy2(os.path.join(FIX, f), os.path.join(mdir, f))
    shutil.copy2(paper, os.path.join(mdir, "paper_a.pdf"))
    shutil.copy2(paper, os.path.join(mdir, "paper_b.pdf"))
    run("run_case.py", "--input", mdir,
        "--work", os.path.join(WORK, "rc_work_multi"),
        "--output", os.path.join(WORK, "rc_output_multi"))
    mss = os.path.join(WORK, "rc_work_multi", "stage_status.json")
    if os.path.isfile(mss):
        stages = json.load(open(mss, encoding="utf-8"))["stages"]
        names = [s.get("stage") for s in stages]
        check("multi-paper second parse ran", "parse_pdf[2]" in names)
        check("multi-paper second figures ran",
              "extract_figures[2]" in names)
    mfm = os.path.join(WORK, "rc_work_multi", "figures", "figure_map.json")
    if os.path.isfile(mfm):
        mf = json.load(open(mfm, encoding="utf-8"))
        check("multi-paper figure ids namespaced",
              any(str(f.get("fig_id", "")).startswith("p2_")
                  for f in mf.get("figures", [])))
    mres = os.path.join(WORK, "rc_output_multi", "result.json")
    if os.path.isfile(mres):
        mr = json.load(open(mres, encoding="utf-8"))
        check("multi-paper sources complete", len(mr.get("sources", [])) >= 3)
    check("multi-paper combined fact corpus",
          os.path.isfile(os.path.join(WORK, "rc_work_multi",
                                      "parsed_all", "fulltext.md")))

    # --- S5: an invalid --engine must FAIL LOUDLY, not report success
    # without writing a deck
    bad = run("build_deck.py", "--template", tpl, "--map", tmap,
              "--plan", os.path.join(rc_work, "slide_plan.json"),
              "--out", os.path.join(WORK, "should_not_exist.pptx"),
              "--work", WORK, "--engine", "definitely-not-an-engine")
    check("invalid engine name rejected", bad.returncode == 2,
          "rc=%s" % bad.returncode)

    p = run("extract_figures.py", paper, "--parsed", parsed,
            "--outdir", figdir)
    fmap = json.load(open(os.path.join(figdir, "figure_map.json"),
                          encoding="utf-8"))
    n_cap = sum(1 for f in fmap["figures"] if f.get("label"))
    check("figures extracted with captions", n_cap >= 2,
          "captioned=%d" % n_cap)

    # mechanical draft: every bullet must be a verbatim source sentence
    # with evidence, and the plan must build without manual edits
    draft_path = os.path.join(WORK, "slide_plan_draft.json")
    p = run("draft_plan.py", "--parsed", parsed,
            "--figures", os.path.join(figdir, "figure_map.json"),
            "--map", tmap, "--out", draft_path, "--max-slides", "8")
    dp = json.load(open(draft_path, encoding="utf-8")) if \
        os.path.isfile(draft_path) else None
    check("draft_plan produced", bool(dp))
    if dp:
        d_bul = [b for s in dp["slides"] for b in s.get("bullets", [])]
        check("draft bullets carry evidence", d_bul and all(
            b.get("evidence") for b in d_bul
            if "TODO" not in b.get("text", "")))
        # the fixture has "4. Limitations" + "5. Conclusion" sections, so
        # the mechanical draft must resolve conclusion + Q&A without TODOs
        n_todo = sum(1 for b in d_bul if "TODO" in b.get("text", ""))
        check("draft resolves conclusion/QA without TODO", n_todo == 0,
              "todo=%d" % n_todo)
        concl = [s for s in dp["slides"]
                 if s.get("page_type") == "conclusion"]
        check("conclusion page is verbatim-derived",
              bool(concl) and any("11.3" in b["text"]
                                  for b in concl[0]["bullets"]),
              json.dumps([b["text"][:60] for b in
                          (concl[0]["bullets"] if concl else [])],
                         ensure_ascii=False))
        src = read(os.path.join(parsed, "fulltext.md"))
        quotes = [e["quote"] for b in d_bul for e in b.get("evidence", [])
                  if e.get("quote")]
        norm = " ".join(src.split())
        check("draft quotes are verbatim", bool(quotes) and all(
            " ".join(q.split()) in norm for q in quotes[:20]),
            str([q for q in quotes[:20]
                 if " ".join(q.split()) not in norm][:2]))
        draft_deck = os.path.join(WORK, "deck_draft.pptx")
        ddir = os.path.join(WORK, "draft")
        os.makedirs(ddir, exist_ok=True)
        p = run("build_deck.py", "--template", tpl, "--map", tmap,
                "--plan", draft_path,
                "--figures", os.path.join(figdir, "figure_map.json"),
                "--out", draft_deck, "--work", ddir, "--engine", "std")
        check("draft plan builds unedited", p.returncode == 0)
        vr = os.path.join(ddir, "verify_report.json")
        run("verify_deck.py", "--deck", draft_deck, "--template", tpl,
            "--plan", draft_path, "--build",
            os.path.join(ddir, "build_log.json"), "--parsed", parsed,
            "--out", vr, "--profile",
            os.path.join(WORK, "case_profile.json"))
        if os.path.isfile(vr):
            rep = json.load(open(vr, encoding="utf-8"))
            c = rep["checks"]
            check("draft deck overflow-free",
                  c["text_overflow"]["pass"],
                  json.dumps(c["text_overflow"]["detail"])[:200])
            check("draft deck within canvas",
                  c["shapes_within_canvas"]["pass"],
                  json.dumps(c["shapes_within_canvas"]["detail"])[:200])
            check("draft deck numbers traced",
                  c["numeric_fact_spotcheck"]["pass"],
                  json.dumps(c["numeric_fact_spotcheck"]
                             ["detail"], ensure_ascii=False)[:200])

    plan_path = os.path.join(WORK, "slide_plan.json")
    make_plan(plan_path, figdir)

    for engine in ("pptx", "std"):
        try:
            __import__("pptx")
        except ImportError:
            if engine == "pptx":
                print("[SKIP] pptx engine (python-pptx not installed)")
                continue
        deck = os.path.join(WORK, "deck_%s.pptx" % engine)
        wdir = os.path.join(WORK, engine)
        os.makedirs(wdir, exist_ok=True)
        p = run("build_deck.py", "--template", tpl, "--map", tmap,
                "--plan", plan_path, "--figures",
                os.path.join(figdir, "figure_map.json"),
                "--out", deck, "--work", wdir, "--engine", engine)
        check("build_deck[%s]" % engine,
              p.returncode == 0 and os.path.isfile(deck))

        vr = os.path.join(wdir, "verify_report.json")
        p = run("verify_deck.py", "--deck", deck, "--template", tpl,
                "--plan", plan_path, "--build",
                os.path.join(wdir, "build_log.json"),
                "--parsed", parsed, "--out", vr, "--profile",
                os.path.join(WORK, "case_profile.json"))
        rep = json.load(open(vr, encoding="utf-8"))
        c = rep["checks"]
        # the page claim must be VISIBLE on the slide (bold lead
        # paragraph), and the draft's claim=first-bullet duplication
        # must be de-duplicated
        plan = json.load(open(plan_path, encoding="utf-8"))
        claim_s3 = [s for s in plan["slides"] if s.get("claim")
                    and s.get("page_type") == "content"][0]
        zf = zipfile.ZipFile(deck)
        s3 = ET.fromstring(zf.read("ppt/slides/slide%d.xml"
                                   % claim_s3["n"]))
        s3_text = "".join(t.text or ""
                          for t in s3.iter("{%s}t" % A_NS))
        n_occ = s3_text.count(claim_s3["claim"][:30])
        check("claim rendered once [%s]" % engine, n_occ == 1,
              "occurrences=%d claim=%r" % (n_occ,
                                           claim_s3["claim"][:40]))
        check("slide count vs task [%s]" % engine,
              c["slide_count_matches_task"]["pass"],
              json.dumps(c["slide_count_matches_task"]["detail"],
                         ensure_ascii=False)[:200])
        check("inheritance chain [%s]" % engine,
              c["inheritance_chain"]["pass"])
        check("theme fidelity [%s]" % engine, c["theme_fidelity"]["pass"])
        check("figures embedded [%s]" % engine,
              c["planned_figures_present"]["pass"])
        check("aspect preserved [%s]" % engine,
              c["image_aspect_preserved"]["pass"])
        check("notes on all slides [%s]" % engine,
              c["speaker_notes"]["pass"],
              json.dumps(c["speaker_notes"]["detail"]))
        check("no text overflow [%s]" % engine,
              c["text_overflow"]["pass"],
              json.dumps(c["text_overflow"]["detail"],
                         ensure_ascii=False)[:300])
        check("figure refs resolve [%s]" % engine,
              c["figure_references"]["pass"],
              json.dumps(c["figure_references"]["detail"]))
        check("numbers traced to source [%s]" % engine,
              c["numeric_fact_spotcheck"]["pass"],
              json.dumps(c["numeric_fact_spotcheck"]["detail"],
                         ensure_ascii=False)[:300])
        # the stdlib-written deck must also parse under python-pptx
        # (validates relationships/content-types against a real reader)
        try:
            from pptx import Presentation
            check("deck parses under python-pptx [%s]" % engine,
                  len(list(Presentation(deck).slides)) == 8)
        except ImportError:
            pass
        except Exception as exc:
            check("deck parses under python-pptx [%s]" % engine, False,
                  str(exc))

        blog = json.load(open(os.path.join(wdir, "build_log.json"),
                              encoding="utf-8"))
        s8 = [s for s in blog["slides"] if s["n"] == 8][0]
        check("overflow bullets moved to notes [%s]" % engine,
              len(s8["report"].get("moved_to_notes", [])) >= 1)
        sizes = blog.get("body_size_distribution", {})
        check("font ladder respected [%s]" % engine,
              all(int(k) >= 12 for k in sizes), str(sizes))

        rend = os.path.join(wdir, "render")
        run("export_render.py", "--deck", deck, "--map", tmap,
            "--outdir", rend)
        rr = json.load(open(os.path.join(rend, "render_report.json"),
                            encoding="utf-8"))
        if rr.get("error"):
            print("[info] export skipped on this machine: %s"
                  % rr["error"])
        else:
            check("pdf pages == slides [%s]" % engine,
                  rr.get("pdf_pages") == 8, str(rr.get("pdf_pages")))
            check("no blank rendered pages [%s]" % engine,
                  not rr.get("blank_pages"))

        outdir = os.path.join(OUTPUT, engine)
        p = run("build_result.py", "--case", os.path.join(FIX,
                "case.json"), "--work", wdir, "--outdir", outdir,
                "--deck", deck, "--render",
                os.path.join(rend, "render_report.json"))
        res = json.load(open(os.path.join(outdir, "result.json"),
                             encoding="utf-8"))
        check("result.json assembled [%s]" % engine, p.returncode == 0)
        check("case_id + contract fields [%s]" % engine,
              res.get("case_id") == "fixture-001" and
              all(k in res for k in
                  ("deck", "evidence_map", "render", "status")))
        check("evidence map has per-slide entries [%s]" % engine,
              os.path.isfile(os.path.join(outdir, "evidence_map.json")))

    n_fail = sum(1 for _n, ok, _d in CHECKS if not ok)
    print("\n%d checks, %d failed" % (len(CHECKS), n_fail))
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
