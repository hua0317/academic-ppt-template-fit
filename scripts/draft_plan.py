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
# reference entries are sometimes mis-detected as bold "headings":
# "L. Giles, K. D. Bollacker, and S. Lawrence. 1998." / "[12] Smith ..."
REF_ENTRY = re.compile(
    r"^\[\d+\]"                              # [12] ...
    r"|^[A-Z]\.(\s*[A-Z]\.)*\s*[A-Z][a-z]+,"  # L. Giles, / K. D. Bollacker,
    r"|,\s*and\s+[A-Z]\."                    # ..., and S. Lawrence
    r"|\bet al\.?"                           # ... et al.
    r"|,.*,.*\b(19|20)\d{2}[a-z]?\.\s*$",    # authors..., .... 1998.
    re.I)
# when the task fixes Chinese as the presentation language, stock English
# section names are mirrored into Chinese so even the UNREFINED draft
# carries a Chinese frame; the agent still rewrites them into action
# titles in Phase B (they remain label titles by design)
ZH_SECTION = {
    "introduction": "引言", "background": "背景",
    "related work": "相关工作", "method": "方法", "methods": "方法",
    "methodology": "方法", "approach": "方法",
    "experiments": "实验", "experiment": "实验",
    "experimental setup": "实验设置", "results": "结果",
    "evaluation": "评估", "discussion": "讨论",
    "conclusion": "结论", "conclusions": "结论",
    "limitations": "局限", "limitation": "局限",
    "future work": "未来工作", "applications": "应用",
    "application": "应用", "dataset": "数据集", "datasets": "数据集",
    "implementation": "实现", "analysis": "分析", "abstract": "摘要",
}


def zh_frame(title, hints):
    """Mirror a stock English section title into '中文（English）' when the
    task language is Chinese; anything else is returned unchanged."""
    if ((hints or {}).get("language_hint")) != "zh":
        return title
    key = re.sub(r"^\d+[\.\s]*", "", (title or "").strip()).lower()
    zh = ZH_SECTION.get(key)
    return "%s（%s）" % (zh, title) if zh else title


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


def load_parsed_multi(parsed_dirs):
    """Load one or more parsed papers into a single namespace.

    The primary paper keeps its ids/behaviour byte-identical to the
    single-paper path. Additional papers get `sN:`-prefixed block ids
    (headings re-pointed accordingly) and a `source` label so every
    bullet's evidence says WHICH paper it came from.
    """
    if isinstance(parsed_dirs, str):
        parsed_dirs = [parsed_dirs]
    blocks, st = {}, {}
    for pi, pdir in enumerate(d for d in parsed_dirs if d):
        b = load_blocks(pdir)
        s = read_json(os.path.join(pdir, "structure.json")) or {}
        if pi == 0:
            blocks, st = b, s
            continue
        probe = read_json(os.path.join(pdir, "probe.json")) or {}
        src = os.path.basename(probe.get("pdf") or probe.get("input")
                               or "") or "paper-%d" % (pi + 1)
        prefix = "s%d:" % (pi + 1)
        for old_id, blk in b.items():
            blk["block_id"] = prefix + old_id
            blk["source"] = src
            blocks[prefix + old_id] = blk
        hs = []
        for h in s.get("headings") or []:
            h = dict(h)
            h["block_id"] = prefix + h.get("block_id", "")
            h["source"] = src
            hs.append(h)
        st.setdefault("headings", []).extend(hs)
        st.setdefault("multi_source", []).append(src)
    return blocks, st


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
        if b.get("source"):
            ev["source"] = b["source"]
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
            if REF_ENTRY.search(title.strip()):
                # a reference entry mis-detected as a heading: it belongs
                # to the bibliography, not to the storyline
                cur = None
                continue
            cur = {"title": title, "level": h.get("level", 1),
                   "page": h.get("page"), "block_id": h["block_id"],
                   "source": h.get("source"),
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
    blocks, st = load_parsed_multi(parsed_dir)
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
    # Chinese task? mirror stock English section names into a bilingual
    # frame so the unrefined draft already speaks the task's language
    for s in sections:
        s["title"] = zh_frame(s["title"], hints)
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

    def _key_numbers(bullets, cap=2):
        """Up to `cap` numeric tokens from the bullets, for notes that
        anchor the spoken script to the page's own evidence."""
        toks = []
        for b in bullets:
            for t in re.findall(r"\d+(?:\.\d+)?%?", b.get("text", "")):
                if t not in toks:
                    toks.append(t)
        return toks[:cap]

    def notes_for(page_kind, title, bullets, extra=""):
        """Mechanical but information-bearing speaker script: what to
        say first, which numbers to stress, how to leave the page."""
        # cover/outline numbers come from section titles (section
        # numbers, years) — no speaking value, skip them
        nums = [] if page_kind in ("cover", "outline") \
            else _key_numbers(bullets)
        parts = {"cover": "开场一句：本文解决什么问题、为什么重要。",
                 "outline": "预告讲述顺序；说明每部分大约用时。",
                 "section": "先给本页结论，再按要点展开证据。",
                 "content": "先给本页结论，再按要点展开证据。",
                 "figure": "先指图：坐标轴/图例/关键读数，再落到本页结论。",
                 "conclusion": "回收主线：贡献—证据—适用边界。",
                 "qa": "被追问时先回翻证据页，再回答。"}[page_kind]
        lead = "本页主张：%s。" % title
        stress = ("必讲数字：%s。" % "、".join(nums)) if nums else ""
        return " ".join(p for p in [parts, lead, stress, extra] if p)

    add({"layout": pick_layout(tmap, "cover"), "page_type": "cover",
         "title": paper_title,
         "subtitle": ("%s · 自动起草，请补充会议/日期" % authors).strip(" ·"),
         "notes": notes_for("cover", paper_title[:40], [],
                            "30 秒内进入提纲页。")})

    outline_b = [{"text": s["title"], "level": 1,
                  "evidence": [dict({"page": s["page"],
                                     "block_id": s["block_id"]},
                                    **({"source": s["source"]}
                                       if s.get("source") else {}))]}
                 for s in sections[:8]]
    add({"layout": pick_layout(tmap, "content"), "page_type": "outline",
         "title": "汇报提纲 Outline", "bullets": outline_b,
         "claim": "按 问题—方法—结果—结论 的主线组织",
         "notes": notes_for("outline", "汇报提纲", outline_b)})

    fig_used = set()
    attached = []  # (spec, figure) for possible later detachment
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
                "notes": ""}  # filled after figure attachment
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
                attached.append((spec, f))
                break
        spec["notes"] = notes_for(
            spec["page_type"] if spec["page_type"] == "figure"
            else "content", spec["title"], b,
            "要点出自%s第 %s 页。" % (
                (s["source"] + " ") if s.get("source") else "论文",
                s["page"]))
        add(spec)

    # page-count shortfall vs the fixed target: detach attached figures
    # into standalone figure pages (content is preserved — the section
    # keeps its text, the figure gets its own page right after)
    while n_target and n < n_target - 1 and attached:
        spec, f = attached.pop()
        spec.pop("figure", None)
        spec["layout"] = pick_layout(tmap, "content")
        spec["page_type"] = "content"
        spec["notes"] = notes_for("content", spec["title"],
                                  spec["bullets"],
                                  "要点出自论文页码见证据。")
        f_bul = [{"text": "见论文第 %s 页 %s"
                  % (f.get("page"), f["label"]), "level": 1,
                  "evidence": [{"page": f.get("page"),
                                "quote": (f.get("caption")
                                          or "")[:60]}]}]
        add({"layout": pick_layout(tmap, "figure"), "page_type": "figure",
             "title": "图表：%s" % f["label"],
             "claim": (f.get("caption") or "")[:80],
             "figure": {"fig_id": f["fig_id"], "image": f["image"],
                        "label": f["label"],
                        "caption": (f.get("caption") or "")[:160]},
             "bullets": f_bul,
             "notes": notes_for("figure", f["label"], f_bul,
                                "题注：%s" % (f.get("caption")
                                             or "")[:80])})

    # figures not claimed by any section get their own page(s)
    for f in figs:
        if f["fig_id"] in fig_used or (n_target and n >= n_target - 1):
            continue
        f_bul = [{"text": "见论文第 %s 页 %s"
                  % (f.get("page"), f["label"]), "level": 1,
                  "evidence": [{"page": f.get("page"),
                                "quote": (f.get("caption")
                                          or "")[:60]}]}]
        add({"layout": pick_layout(tmap, "figure"), "page_type": "figure",
             "title": "图表：%s" % f["label"],
             "claim": (f.get("caption") or "")[:80],
             "figure": {"fig_id": f["fig_id"], "image": f["image"],
                        "label": f["label"],
                        "caption": (f.get("caption") or "")[:160]},
             "bullets": f_bul,
             "notes": notes_for("figure", f["label"], f_bul,
                                "题注：%s" % (f.get("caption")
                                             or "")[:80])})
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
         "notes": notes_for("conclusion", "结论与局限", concl_b)})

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
         "notes": notes_for("qa", "问答准备", qa_b,
                            "每个追问点对应论文原句，回翻页码见证据。")})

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


def draft_from_deck(deck_text_path, tmap, profile, max_slides):
    """Draft a plan whose content source is the STARTING DECK itself
    (edit/adapt jobs: 把旧稿迁移到新模板并美化). Each existing slide
    becomes one planned slide; evidence points at the old deck's slide
    numbers so the result is still auditable."""
    raw = open(deck_text_path, encoding="utf-8").read()
    deck_name = "?"
    m = re.search(r"^# Starting deck content:\s*(\S+)", raw, re.M)
    if m:
        deck_name = m.group(1)
    slides_src = []
    for m in re.finditer(
            r"^## Slide (\d+) \(layout=(\S+)\)\n(.*?)(?=^## Slide |\Z)",
            raw, re.M | re.S):
        n_old, _lay, body = int(m.group(1)), m.group(2), m.group(3)
        texts, notes = [], ""
        for ln in body.splitlines():
            ln = ln.strip()
            if ln.startswith("- notes:"):
                notes = ln[len("- notes:"):].strip()
            elif ln.startswith("- "):
                txt = ln[2:].strip()
                # "body: 旧稿要点" -> keep the payload after the ph type
                txt = re.sub(r"^(title|body|ctrTitle|subTitle|text|"
                             r"content|obj|pic|dt|ftr|sldNum|None)"
                             r"\s*[:：]\s*", "", txt, flags=re.I)
                if txt:
                    texts.append(txt)
        slides_src.append({"n_old": n_old, "texts": texts,
                           "notes": notes})
    hints = ((profile or {}).get("constraints_hints") or {})
    n_target = max_slides or hints.get("slide_count_hint", {}).get("value")

    slides, n = [], 1

    def ev(quote, old_n):
        return [{"page": old_n, "quote": quote[:60],
                 "source": "starting deck %s slide %d" % (deck_name,
                                                          old_n)}]

    for s in slides_src:
        if n_target and n > int(n_target):
            break
        texts = s["texts"]
        title = texts[0][:80] if texts else "（空页，请从旧稿补齐）"
        rest = texts[1:] if len(texts) > 1 else []
        is_cover = (s["n_old"] == 1)
        spec = {"layout": pick_layout(tmap,
                                      "cover" if is_cover else "content"),
                "page_type": "cover" if is_cover else "content",
                "title": title,
                "claim": rest[0][:80] if rest else title,
                "bullets": [{"text": t[:MAX_BULLET_CHARS] +
                             ("…" if len(t) > MAX_BULLET_CHARS else ""),
                             "level": 1,
                             "evidence": ev(t, s["n_old"])}
                            for t in rest[:MAX_BULLETS]],
                "notes": s["notes"] or
                         "本页内容迁移自旧稿第 %d 页；请核对与新模板的"
                         "适配效果。" % s["n_old"]}
        spec["n"] = n
        slides.append(spec)
        n += 1
    plan = {"case_id": (profile or {}).get("case_id"),
            "language": "请依据 task.md 设置；正文要点来自旧稿原文",
            "audience": (hints.get("audience_hints") or ["待定"])[0],
            "duration_minutes": (hints.get("duration_minutes_hint") or {})
                                .get("value"),
            "replace_existing": True, "add_page_numbers": True,
            "slides": slides,
            "_draft_note": "mechanical draft from the STARTING DECK "
                           "(edit/adapt mode): every bullet is the old "
                           "deck's own text with its slide number as "
                           "evidence; the agent must re-structure, "
                           "shorten and re-title as the task requires, "
                           "then build. If the case also supplies a "
                           "paper, prefer the paper-first mode."}
    if n_target and len(slides) != int(n_target):
        plan["_slide_count_note"] = (
            "draft has %d slides but the case fixes %d: split/merge old "
            "pages so the final count matches exactly"
            % (len(slides), int(n_target)))
    return plan


def main(argv):
    parsed_dirs = []
    figs = map_path = prof_path = out = from_deck = None
    max_slides = None
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--parsed" and i + 1 < len(argv):
            parsed_dirs.append(argv[i + 1]); i += 1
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
        elif a == "--from-deck" and i + 1 < len(argv):
            from_deck = argv[i + 1]; i += 1
        i += 1
    if not ((parsed_dirs or from_deck) and map_path and out):
        eprint("usage: draft_plan.py (--parsed DIR [--parsed DIR2 ...] | "
               "--from-deck MD) --map TMAP --out FILE [--figures FMAP] "
               "[--profile PJSON] [--max-slides N]")
        return 2
    if from_deck:
        plan = draft_from_deck(from_deck, read_json(map_path),
                               read_json(prof_path), max_slides)
    else:
        plan = draft(parsed_dirs, read_json(figs, default={"figures": []}),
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
