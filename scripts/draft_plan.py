#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Draft a slide plan mechanically from the parsed paper, so every bullet
starts as a VERBATIM sentence with its block_id/page evidence, and the
agent only edits/reorders/translates instead of writing content from
memory. This is the "genuinely-derived" guarantee: the draft cannot
contain a sentence that is not in the paper.

Sources: parsed structure.json (title, headings, captions), blocks.jsonl
(verbatim body text), figure_map.json (figures with page + caption),
optionally case_profile.json (slide-count / duration / audience hints).

Usage:
    python draft_plan.py --parsed /app/work/parsed \
        --figures /app/work/figures/figure_map.json \
        --map /app/work/template_map.json \
        --out /app/work/slide_plan_draft.json \
        [--profile /app/work/case_profile.json] [--max-slides 10]
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import eprint, read_json, write_json  # noqa: E402

MAX_BULLETS = 5
MAX_BULLET_CHARS = 150
SENT_SPLIT = re.compile(r"(?<=[.!?。；;])\s+")
# conclusion-like sections feed the conclusion page instead of getting
# their own content page
CONCL_PAT = re.compile(r"conclusion|discussion|limitation|future\s+work|"
                       r"结论|讨论|局限|展望", re.I)
# role split inside conclusion-like sections: conclusion-titled sections
# feed the conclusion page, limitation/discussion-titled ones feed the
# Q&A page (they are distinct corpora and must not compete)
CONCL_TITLE = re.compile(r"conclusion|concluding|总结|结论", re.I)
LIMIT_TITLE = re.compile(r"limitation|discussion|future\s+work|"
                         r"局限|讨论|展望", re.I)
# limitation/discussion markers for mechanically drafted Q&A questions
LIMIT_PAT = re.compile(r"limitation|however|fails?\s+to|cannot|"
                       r"does\s+not|in\s+future|future\s+work|remains?|"
                       r"局限|不足|然而|未来|仍", re.I)


def load_blocks(parsed_dir):
    blocks = {}
    path = os.path.join(parsed_dir, "blocks.jsonl")
    if not os.path.isfile(path):
        return blocks
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            b = json.loads(line)
            blocks[b["block_id"]] = b
    return blocks


def sentences(text):
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    parts = [s.strip() for s in SENT_SPLIT.split(text) if s.strip()]
    # merge tiny fragments into the previous sentence
    merged = []
    for s in parts:
        if merged and len(s) < 25 and not s.endswith((".", "。")):
            merged[-1] += " " + s
        else:
            merged.append(s)
    return merged


def bullets_from_block(b, cap=MAX_BULLETS):
    """Verbatim sentences with numeric facts first (highest evidence)."""
    out = []
    for s in sentences(b.get("text", "")):
        if len(s) < 15:
            continue
        ev = {"page": b.get("page"), "block_id": b.get("block_id"),
              "quote": s[:60]}
        out.append({"text": s[:MAX_BULLET_CHARS] +
                    ("…" if len(s) > MAX_BULLET_CHARS else ""),
                    "level": 1, "evidence": [ev],
                    "_has_num": bool(re.search(r"\d", s))})
    out.sort(key=lambda x: (not x["_has_num"],))
    for o in out:
        o.pop("_has_num", None)
    return out[:cap]


def section_body_blocks(blocks, headings):
    """Group body blocks under each level-1 numbered/keyword heading."""
    ordered = sorted(blocks.values(), key=lambda b: (b.get("page", 0),
                                                     b.get("order", 0)))
    sec_head = {}
    for h in headings:
        sec_head[h["block_id"]] = h
    sections, cur = [], None
    for b in ordered:
        if b["block_id"] in sec_head:
            h = sec_head[b["block_id"]]
            title = h.get("title") or h.get("text_verbatim", "")
            if re.match(r"^(abstract|references?|acknowledg)\b",
                        title, re.I):
                cur = None
                continue
            cur = {"title": title, "level": h.get("level", 1),
                   "page": h.get("page"), "block_id": h["block_id"],
                   "blocks": []}
            sections.append(cur)
            continue
        if cur is not None and b.get("kind") == "body" \
                and b.get("column", 0) != "hdrftr" \
                and len(b.get("text", "")) > 40:
            cur["blocks"].append(b)
    return [s for s in sections if s["blocks"]]


def pick_layout(tmap, want):
    """Return a layout name from the template palette matching intent."""
    names = [(l.get("name") or "").lower() for l in tmap["layouts"]]
    pref = {
        "cover": ["title slide", "标题幻灯片", "title"],
        "content": ["title and content", "标题和内容", "content",
                    "title only"],
        "figure": ["two content", "内容与标题", "picture",
                   "content with caption", "title and content"],
    }[want]
    for p in pref:
        for i, n in enumerate(names):
            if p in n:
                return tmap["layouts"][i]["name"]
    return tmap["layouts"][min(1, len(tmap["layouts"]) - 1)]["name"]


def draft(parsed_dir, fig_map, tmap, profile, max_slides):
    blocks = load_blocks(parsed_dir)
    st = read_json(os.path.join(parsed_dir, "structure.json")) or {}
    hints = ((profile or {}).get("constraints_hints") or {})
    n_target = max_slides or hints.get("slide_count_hint", {}).get("value")

    titles = (st.get("front_matter") or {}).get("title_candidates") or []
    paper_title = (titles[0]["text_verbatim"] if titles
                   else (profile or {}).get("case_id") or "学术汇报")
    authors = "; ".join(t["text_verbatim"].split("\n")[0]
                        for t in titles[1:4]
                        if "@" not in t["text_verbatim"]
                        and not re.search(r"university|institut|学院",
                                          t["text_verbatim"], re.I))
    sections = section_body_blocks(blocks, st.get("headings") or [])
    # split conclusion-like sections out: they feed the conclusion/QA
    # pages with verbatim sentences instead of getting a content page
    concl_secs = [s for s in sections if CONCL_PAT.search(s["title"])]
    sections = [s for s in sections if not CONCL_PAT.search(s["title"])]
    figs = [f for f in (fig_map or {}).get("figures", [])
            if f.get("label") and f.get("confidence") != "low"]

    # budget: cover + outline + conclusion + qa are fixed; the remaining
    # slots go to section pages (figures attach for free inside them),
    # then to standalone figure pages for unused figures
    fixed = 4
    slots = (int(n_target) - fixed) if n_target else \
        len(sections) + len(figs)
    # keep the richest sections, then restore document order
    ranked = sorted(enumerate(sections),
                    key=lambda t: (-len(t[1]["blocks"]), t[0]))
    keep = sorted(i for i, _ in ranked[:max(slots, 1)])
    sections = [sections[i] for i in keep]
    slides, n = [], 1

    def add(spec):
        nonlocal n
        spec["n"] = n
        slides.append(spec)
        n += 1

    add({"layout": pick_layout(tmap, "cover"), "page_type": "cover",
         "title": paper_title,
         "subtitle": ("%s · 自动起草，请补充会议/日期" % authors).strip(" ·"),
         "notes": "开场：一句话说明本文研究问题（见第2页提纲）。"})

    outline_b = [{"text": s["title"], "level": 1,
                  "evidence": [{"page": s["page"],
                                "block_id": s["block_id"]}]}
                 for s in sections[:8]]
    add({"layout": pick_layout(tmap, "content"), "page_type": "outline",
         "title": "汇报提纲 Outline", "bullets": outline_b,
         "claim": "按 问题—方法—结果—结论 的主线组织",
         "notes": "预告讲述顺序与每部分时长。"})

    fig_used = set()
    for si, s in enumerate(sections):
        b = []
        for blk in s["blocks"][:3]:
            b += bullets_from_block(blk, cap=2)
        b = b[:MAX_BULLETS]
        if not b:
            continue
        spec = {"layout": pick_layout(tmap, "content"),
                "page_type": "section" if si == 0 else "content",
                "title": s["title"], "claim": b[0]["text"][:80],
                "bullets": b,
                "notes": "本页要点逐字摘自论文第 %s 页 %s 等区块；"
                         "讲解时按原文顺序展开，并准备 1 个追问点。"
                         % (s["page"], s["block_id"])}
        # attach one figure near this section when available
        for f in figs:
            if f["fig_id"] in fig_used:
                continue
            if abs((f.get("page") or 99) - (s["page"] or 0)) <= 2:
                spec["figure"] = {"fig_id": f["fig_id"],
                                  "image": f["image"],
                                  "label": f["label"],
                                  "caption": (f.get("caption") or "")[:160]}
                fig_used.add(f["fig_id"])
                spec["layout"] = pick_layout(tmap, "figure")
                spec["page_type"] = "figure"
                break
        add(spec)

    # figures not claimed by any section get their own page(s)
    for f in figs:
        if f["fig_id"] in fig_used or (n_target and n >= n_target - 1):
            continue
        add({"layout": pick_layout(tmap, "figure"), "page_type": "figure",
             "title": "图表：%s" % f["label"],
             "claim": (f.get("caption") or "")[:80],
             "figure": {"fig_id": f["fig_id"], "image": f["image"],
                        "label": f["label"],
                        "caption": (f.get("caption") or "")[:160]},
             "bullets": [{"text": "见论文第 %s 页 %s"
                          % (f.get("page"), f["label"]), "level": 1,
                          "evidence": [{"page": f.get("page"),
                                         "quote": (f.get("caption")
                                                   or "")[:60]}]}],
             "notes": "指图讲解：坐标轴、曲线含义、关键读数。"})
        fig_used.add(f["fig_id"])

    # --- conclusion page: verbatim sentences from conclusion-titled
    # sections; limitation/discussion sections are reserved for the Q&A
    # page so the two pages never compete for the same sentences
    concl_title_secs = [s for s in concl_secs
                        if CONCL_TITLE.search(s["title"])]
    limit_title_secs = [s for s in concl_secs
                        if not CONCL_TITLE.search(s["title"])
                        and LIMIT_TITLE.search(s["title"])]
    concl_b = []
    for s in concl_title_secs:
        for blk in s["blocks"][:2]:
            concl_b += bullets_from_block(blk, cap=2)
    concl_b = concl_b[:MAX_BULLETS]
    if not concl_b:
        # no conclusion-titled section: borrow from the limitation pool
        for s in limit_title_secs:
            for blk in s["blocks"][:1]:
                concl_b += bullets_from_block(blk, cap=2)
        concl_b = concl_b[:3]
    if not concl_b:
        concl_b = [{"text": "TODO: 摘录论文结论/limitation 段原句",
                    "level": 1}]
        concl_claim = "（请从论文结论段核实后填写）"
    else:
        concl_claim = concl_b[0]["text"][:80]
    add({"layout": pick_layout(tmap, "content"), "page_type": "conclusion",
         "title": "结论与局限 Conclusion", "claim": concl_claim,
         "bullets": concl_b,
         "notes": "总结贡献、证据强度与适用边界。"})

    # --- QA page: mechanically drafted from limitation-marker sentences
    # found across the whole paper (verbatim, with evidence), topped up
    # with generic probes only if fewer than 3 were found
    qa_b = []
    # never probe a sentence already used as a conclusion bullet: probing
    # points must be distinct content (limitations, caveats, open issues)
    seen_q = {b["text"][:40] for b in concl_b if b.get("text")}
    # limitation/discussion-titled sections first: every sentence there
    # is a probing point; then marker sentences anywhere else; never a
    # sentence already used on the conclusion page
    cand = []
    for s in limit_title_secs:
        for blk in s["blocks"]:
            for sent in sentences(blk.get("text", "")):
                if len(sent) >= 20:
                    cand.append((0 if LIMIT_PAT.search(sent) else 1,
                                 sent, blk))
    for s in concl_title_secs + sections:
        for blk in s["blocks"]:
            for sent in sentences(blk.get("text", "")):
                if len(sent) >= 20 and LIMIT_PAT.search(sent):
                    cand.append((2, sent, blk))
    for _rank, sent, blk in sorted(cand, key=lambda t: t[0]):
        if len(qa_b) >= 4:
            break
        key = sent[:40]
        if key in seen_q:
            continue
        seen_q.add(key)
        qa_b.append({"text": sent[:MAX_BULLET_CHARS] +
                     ("…" if len(sent) > MAX_BULLET_CHARS else ""),
                     "level": 1,
                     "evidence": [{"page": blk.get("page"),
                                   "block_id": blk.get("block_id"),
                                   "quote": sent[:60]}]})
    if not qa_b:
        # only a paper with truly no limitation/discussion content lands
        # here; keep the marker so the agent fills it from the text
        qa_b = [{"text": "TODO: 补充追问点（方法有效性/数据复现/"
                         "局限与未来工作）", "level": 1}]
    add({"layout": pick_layout(tmap, "content"), "page_type": "qa",
         "title": "问答准备 Q&A", "bullets": qa_b,
         "notes": "每个追问点对应一条论文原句，讲解前可回翻到对应页。"})

    plan = {"case_id": (profile or {}).get("case_id"),
            "language": "请依据 task.md 设置；正文要点目前为原文逐字",
            "audience": hints.get("audience_hints", ["待定"])[0]
            if hints.get("audience_hints") else "待定",
            "duration_minutes": hints.get("duration_minutes_hint",
                                          {}).get("value"),
            "replace_existing": True, "add_page_numbers": True,
            "slides": slides,
            "_draft_note": "mechanical draft from the parsed paper: every "
                           "bullet is a verbatim sentence with block_id "
                           "evidence; the agent must refine claims, "
                           "translate if the case asks another language, "
                           "and resolve TODOs — then build."}
    if n_target and len(slides) != int(n_target):
        plan["_slide_count_note"] = (
            "draft has %d slides but the case fixes %d: add/remove whole "
            "pages (backup figure or detail pages are cheapest) so the "
            "final count matches exactly" % (len(slides), int(n_target)))
    return plan


def main(argv):
    parsed = figs = map_path = prof_path = out = None
    max_slides = None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--parsed" and i + 1 < len(argv):
            parsed = argv[i + 1]; i += 1
        elif a == "--figures" and i + 1 < len(argv):
            figs = argv[i + 1]; i += 1
        elif a == "--map" and i + 1 < len(argv):
            map_path = argv[i + 1]; i += 1
        elif a == "--profile" and i + 1 < len(argv):
            prof_path = argv[i + 1]; i += 1
        elif a == "--out" and i + 1 < len(argv):
            out = argv[i + 1]; i += 1
        elif a == "--max-slides" and i + 1 < len(argv):
            max_slides = int(argv[i + 1]); i += 1
        i += 1
    if not (parsed and map_path and out):
        eprint("usage: draft_plan.py --parsed DIR --map TMAP --out FILE "
               "[--figures FMAP] [--profile PJSON] [--max-slides N]")
        return 2
    plan = draft(parsed, read_json(figs, default={"figures": []}),
                 read_json(map_path), read_json(prof_path), max_slides)
    write_json(out, plan)
    n_todo = sum(1 for s in plan["slides"]
                 for b in s.get("bullets", [])
                 if "TODO" in b.get("text", ""))
    print(json.dumps({"slides": len(plan["slides"]),
                      "with_evidence": sum(
                          1 for s in plan["slides"]
                          for b in s.get("bullets", [])
                          if b.get("evidence")),
                      "figures_placed": sum(1 for s in plan["slides"]
                                            if s.get("figure")),
                      "todo_items": n_todo, "out": out},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
