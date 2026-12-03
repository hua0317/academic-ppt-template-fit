#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the editable deck from a slide plan, on top of the REAL template.

Two engines, one draw list:
  - "pptx": python-pptx (preferred when installed);
  - "std":  pptx_std.py, a stdlib-only writer (no third-party packages).
Both create slides whose only formatting source is the template's
layout -> master -> theme chain (placeholder shapes carry no own
geometry; fonts and colours are never hard-coded), so master/layout
inheritance is genuine and auditable.

Deterministic layout policy (documented in docs/plan_schema.md):
  - title goes to the title/ctrTitle placeholder;
  - bullets go to the first body/object placeholder; if none exists, a
    text box is placed in the computed content area and the substitution
    is logged;
  - a figure goes to the pic placeholder if the layout has one, else to
    the right ~42% of the content area (bullets shrink to the left ~55%),
    else — on figure-only slides — centred below the title;
  - images are scaled to FIT their box preserving aspect ratio
    (no stretching, no cropping), caption + source line under the image;
  - body font size comes from the ladder 20/18/16/14/12 pt
    (fit_util.choose_size); if 12 pt still overflows, trailing bullets
    move to the speaker notes (logged), never smaller fonts;
  - titles use the ladder 32/28/24/20 pt, max two lines;
  - a slide-number field is added bottom-right when the template layouts
    do not already provide sldNum placeholders.

Usage:
    python build_deck.py --template <tpl.pptx> --map template_map.json \
        --plan slide_plan.json --figures figure_map.json \
        --out /app/output/deck.pptx --work /app/work [--engine auto]
"""
import copy
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import eprint, read_json, write_json, now_iso  # noqa: E402
import fit_util  # noqa: E402

EMU_PT = 12700
EMU_IN = 914400
MARGIN_IN = 0.6
CAPTION_PT = 10


# ---------------------------------------------------------------------
# plan handling
# ---------------------------------------------------------------------
def load_plan(path):
    """Tolerant JSON load: strips // and /* */ comments and trailing
    commas so a hand-written plan still parses; errors are reported with
    line numbers."""
    import io
    raw = open(path, encoding="utf-8").read()
    raw = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
    raw = re.sub(r"(^|\s)//[^\n]*", r"\1", raw)
    raw = re.sub(r",(\s*[}\]])", r"\1", raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        eprint("plan JSON error at line %d col %d: %s"
               % (exc.lineno, exc.colno, exc.msg))
        raise


def resolve_layout(tmap, ref):
    layouts = tmap["layouts"]
    if isinstance(ref, int):
        if 0 <= ref < len(layouts):
            return layouts[ref], ref
        raise ValueError("layout index %d out of range (%d layouts)"
                         % (ref, len(layouts)))
    ref_l = str(ref).strip().lower()
    for i, l in enumerate(layouts):
        if (l.get("name") or "").strip().lower() == ref_l:
            return l, i
    for i, l in enumerate(layouts):
        if ref_l in (l.get("name") or "").strip().lower():
            return l, i
    raise ValueError("layout %r not found; available: %s"
                     % (ref, [l.get("name") for l in layouts]))


def _ph(layout, types, idx=None):
    for p in layout["placeholders"]:
        if p["type"] in types and (idx is None or str(p["idx"]) == str(idx)):
            return p
    return None


def _content_area(tmap, title_ph):
    ss = tmap["slide_size"]
    x = int(MARGIN_IN * EMU_IN)
    w = ss["cx"] - 2 * x
    if title_ph and title_ph.get("xfrm"):
        y = title_ph["xfrm"]["y"] + title_ph["xfrm"]["cy"] + int(0.15 * EMU_IN)
    else:
        y = int(1.5 * EMU_IN)
    h = ss["cy"] - y - int(0.5 * EMU_IN)
    return (x, y, w, h)


def fit_rect(img_w, img_h, box):
    """Fit img (px) into box (EMU) preserving aspect; centred."""
    bx, by, bw, bh = box
    scale = min(bw / img_w, bh / img_h)
    w, h = int(img_w * scale), int(img_h * scale)
    return (bx + (bw - w) // 2, by + (bh - h) // 2, w, h)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------
# draw-list construction (engine independent)
# ---------------------------------------------------------------------
def build_draw_list(plan, tmap, fmap, log):
    slides_out = []
    ss = tmap["slide_size"]
    fig_index = {f["fig_id"]: f for f in (fmap or {}).get("figures", [])}
    body_sizes = []

    for spec in plan.get("slides", []):
        rep = {"n": spec.get("n"), "warnings": [], "substitutions": [],
               "moved_to_notes": []}
        layout, lidx = resolve_layout(tmap, spec.get("layout", 1))
        rep["layout"] = {"name": layout.get("name"), "index": lidx,
                         "part": layout["part"]}
        shapes = []
        title_ph = _ph(layout, ("title", "ctrTitle"))
        body_ph = _ph(layout, ("body", "obj", "object", "content"))
        pic_ph = _ph(layout, ("pic",))
        sub_ph = _ph(layout, ("subTitle",))

        # --- title
        title = (spec.get("title") or "").strip()
        if title and title_ph:
            box_w_pt = ((title_ph.get("xfrm") or {}).get("cx",
                        ss["cx"] - 2 * int(MARGIN_IN * EMU_IN))
                        - int(0.2 * EMU_IN)) / EMU_PT
            chosen = None
            for sz in fit_util.TITLE_LADDER_PT:
                ok, lines = fit_util.title_fits(title, box_w_pt, sz)
                if ok:
                    chosen = sz
                    break
            if chosen is None:
                chosen = fit_util.TITLE_LADDER_PT[-1]
                rep["warnings"].append(
                    "title exceeds two lines even at %d pt; kept at %d pt"
                    % (chosen, chosen))
            rep["title_size_pt"] = chosen
            shapes.append({"kind": "ph",
                           "ph": {"type": title_ph["type"],
                                  "idx": title_ph.get("idx")},
                           "paras": [{"text": title, "level": 1,
                                      "size_pt": None}]})
            # size stays inherited unless ladder forces a smaller step
            if chosen < fit_util.TITLE_LADDER_PT[0]:
                shapes[-1]["paras"][0]["size_pt"] = chosen
        elif title:
            area = _content_area(tmap, None)
            shapes.append({"kind": "box", "name": "Title (substitute)",
                           "rect": (area[0], int(0.45 * EMU_IN), area[2],
                                    int(0.9 * EMU_IN)),
                           "paras": [{"text": title, "level": 1,
                                      "size_pt": 28, "bold": True}]})
            rep["substitutions"].append(
                "layout %r has no title placeholder; title placed in a "
                "text box at the standard title band" % layout.get("name"))

        # --- subtitle (cover)
        subtitle = (spec.get("subtitle") or "").strip()
        if subtitle and sub_ph:
            shapes.append({"kind": "ph",
                           "ph": {"type": sub_ph["type"],
                                  "idx": sub_ph.get("idx")},
                           "paras": [{"text": subtitle, "level": 1,
                                      "size_pt": None}]})
        elif subtitle:
            area = _content_area(tmap, title_ph)
            shapes.append({"kind": "box", "name": "Subtitle (substitute)",
                           "rect": (area[0], int(2.2 * EMU_IN), area[2],
                                    int(1.2 * EMU_IN)),
                           "paras": [{"text": subtitle, "level": 1,
                                      "size_pt": 16}]})
            rep["substitutions"].append(
                "no subtitle placeholder; subtitle placed in a text box")

        # --- figure geometry first (it constrains the body width)
        fig_spec = spec.get("figure")
        fig_rect = None
        fig_entry = None
        if fig_spec:
            fid = fig_spec.get("fig_id")
            fig_entry = fig_index.get(fid) if fid else None
            img = (fig_spec.get("image")
                   or (fig_entry or {}).get("image"))
            ok_ext = img and os.path.splitext(img)[1].lower() in \
                (".png", ".jpg", ".jpeg", ".gif", ".bmp")
            if img and os.path.isfile(img) and ok_ext:
                fig_spec["_image"] = img
            else:
                if img and os.path.isfile(img) and not ok_ext:
                    rep["warnings"].append(
                        "figure %r uses a non-embeddable format (%s); "
                        "convert to PNG first (e.g. via PyMuPDF/PIL) — "
                        "slide keeps its text only"
                        % (fid, os.path.splitext(img)[1]))
                else:
                    rep["warnings"].append(
                        "figure %r image not found (%s); slide keeps its "
                        "text and the gap is logged" % (fid, img))
                fig_spec = None
        area = _content_area(tmap, title_ph)

        bullets = spec.get("bullets") or []
        body_rect = None
        if body_ph and body_ph.get("xfrm"):
            g = body_ph["xfrm"]
            body_rect = (g["x"], g["y"], g["cx"], g["cy"])
        elif bullets:
            body_rect = area
            if not body_ph:
                rep["substitutions"].append(
                    "layout %r has no body placeholder; bullets placed in "
                    "a text box in the content area" % layout.get("name"))

        # a second content placeholder (Two Content layouts) can host the
        # figure so both text and image keep template geometry
        body2_ph = None
        if body_ph:
            for p in layout["placeholders"]:
                if p["type"] in ("body", "obj", "object", "content") and \
                        str(p["idx"]) != str(body_ph.get("idx")):
                    body2_ph = p
                    break

        if fig_spec:
            max_h = int((fig_spec.get("max_height_in") or 4.6) * EMU_IN)
            # reserve a caption band below the picture box
            cap_band = int(0.5 * EMU_IN)
            if pic_ph and pic_ph.get("xfrm"):
                g = pic_ph["xfrm"]
                fig_rect = (g["x"], g["y"], g["cx"],
                            min(g["cy"], max_h) - cap_band)
            elif body2_ph and body2_ph.get("xfrm"):
                g = body2_ph["xfrm"]
                fig_rect = (g["x"], g["y"], g["cx"],
                            min(g["cy"], max_h) - cap_band)
                rep["substitutions"].append(
                    "figure placed in the second content placeholder area "
                    "of a Two-Content layout")
            elif body_rect:
                # single content box: vertical split, body keeps the top
                # band (fit estimation guarantees it stays there), figure
                # the bottom band — no overlap, no shrunken fonts
                bh = int(body_rect[3] * 0.48)
                fig_rect = (body_rect[0], body_rect[1] +
                            (body_rect[3] - int(body_rect[3] * 0.48)),
                            body_rect[2],
                            min(int(body_rect[3] * 0.46), max_h))
                body_rect = (body_rect[0], body_rect[1], body_rect[2], bh)
            else:
                h = min(area[3], max_h)
                fig_rect = (area[0], area[1], area[2], h - cap_band)

        # --- body text with the size ladder; the page claim leads the
        # body as a bold first paragraph (action-title practice: the
        # one-sentence conclusion must be VISIBLE on the page, not only
        # logged in the plan). It participates in the same fit
        # estimation, so it can never overlap anything.
        claim = (spec.get("claim") or "").strip()
        show_claim = claim and spec.get("page_type") not in \
            ("cover", "outline")
        if show_claim:
            claim = (claim[:120] + "…") if len(claim) > 120 else claim
        if bullets and body_rect:
            paras = []
            if show_claim:
                paras.append({"text": claim, "level": 1, "bold": True})
                # drafts set claim = first bullet (truncated): skip the
                # bullet it duplicates instead of showing it twice
                if bullets and (bullets[0].get("text", "")[:40]
                                == claim[:40]):
                    bullets = bullets[1:]
            paras += [{"text": b.get("text", ""),
                       "level": int(b.get("level", 1))} for b in bullets]
            box_w_pt = (body_rect[2] - int(0.25 * EMU_IN)) / EMU_PT
            box_h_pt = (body_rect[3] - int(0.15 * EMU_IN)) / EMU_PT
            size, r = fit_util.choose_size(
                [(p["text"], p["level"]) for p in paras],
                box_w_pt, box_h_pt)
            while size is None and len(paras) > 1:
                moved = paras.pop()
                rep["moved_to_notes"].append(moved["text"])
                size, r = fit_util.choose_size(
                    [(p["text"], p["level"]) for p in paras],
                    box_w_pt, box_h_pt)
            if size is None:
                size = fit_util.BODY_LADDER_PT[-1]
                rep["warnings"].append(
                    "body still overflows at %d pt after moving bullets to "
                    "notes; manual split required" % size)
            rep["body_size_pt"] = size
            rep["fit"] = r
            body_sizes.append(size)
            for p in paras:
                p["size_pt"] = None  # inherit; only override when forced
            if size < fit_util.BODY_LADDER_PT[0]:
                for p in paras:
                    p["size_pt"] = size
            shp = {"kind": "ph" if body_ph else "box",
                   "paras": paras}
            if body_ph:
                shp["ph"] = {"type": body_ph["type"],
                             "idx": body_ph.get("idx")}
            else:
                shp["name"] = "Body (substitute)"
                shp["rect"] = body_rect
            shapes.append(shp)
            if rep["moved_to_notes"]:
                rep["moved_to_notes_note"] = (
                    "%d bullet(s) moved to speaker notes to respect the "
                    "%d pt minimum" % (len(rep["moved_to_notes"]),
                                       fit_util.BODY_LADDER_PT[-1]))

        # --- figure + caption (caption height first, then fit the
        # picture into what remains, so neither can overflow)
        if fig_spec and fig_rect:
            from pptx_std import img_size  # stdlib image probing
            cap = fig_spec.get("caption") or (fig_entry or {}).get("caption") \
                or ""
            src = fig_spec.get("source") or (
                "%s p.%s" % (os.path.basename(
                    (fmap or {}).get("pdf", "?")),
                    (fig_entry or {}).get("page", "?")))
            label = fig_spec.get("label") or (fig_entry or {}).get("label") \
                or ""
            # captions usually already carry "Figure N:"/"图N：": avoid the
            # duplicated prefix "Figure 1: Figure 1: ..."
            cap = re.sub(r"^\s*(figure|fig\.?|图)\s*[0-9]+[a-zA-Z]?"
                         r"[::．、\s]\s*", "", cap, flags=re.I)
            cap_text = ("%s: %s" % (label, cap) if label else cap).strip()
            cap_text = (cap_text[:150] + "…") if len(cap_text) > 150 \
                else cap_text
            full_cap = ("%s（来源：%s）" % (cap_text, src)) if cap_text \
                else "（来源：%s）" % src
            try:
                iw, ih = img_size(fig_spec["_image"])
            except Exception as exc:
                rep["warnings"].append("cannot read image size: %s" % exc)
                iw, ih = (4, 3)
            # iterate: the picture is centred so its width may be smaller
            # than the band, which makes the caption need more lines;
            # cap_h grows monotonically and converges in 2-3 passes, and
            # verify_deck re-estimates with the same final geometry
            gap = int(0.05 * EMU_IN)
            cap_h = int(0.3 * EMU_IN)
            fitted = None
            for _ in range(3):
                pic_band = fig_rect[3] - cap_h - gap
                if pic_band < int(1.0 * EMU_IN):
                    pic_band = int(1.0 * EMU_IN)
                    cap_h = max(int(0.3 * EMU_IN),
                                fig_rect[3] - pic_band - gap)
                    rep["substitutions"].append(
                        "caption band limited so the picture stays >=1in "
                        "high; a long caption may need manual shortening")
                new_fit = fit_rect(iw, ih, (fig_rect[0], fig_rect[1],
                                            fig_rect[2], pic_band))
                cap_w_pt = (new_fit[2] - int(0.25 * EMU_IN)) / EMU_PT
                new_cap_h = int(fit_util.block_height_pt(
                    [(full_cap, 1)], CAPTION_PT, cap_w_pt) * EMU_PT) \
                    + int(0.15 * EMU_IN)
                fitted = new_fit
                if abs(new_cap_h - cap_h) <= int(0.02 * EMU_IN):
                    break
                cap_h = new_cap_h
            # alt text = the source caption verbatim; only synthesise a
            # prefix when the caption itself carries none (avoid
            # "Figure fig2: Figure 2: ..." double prefixes)
            raw_cap = re.sub(r"\s+", " ", (fig_spec.get("caption")
                                           or (fig_entry or {}).get("caption")
                                           or "")).strip()
            alt_txt = raw_cap or ("Figure %s from the source paper"
                                  % (fig_spec.get("fig_id") or "?"))
            shapes.append({"kind": "pic", "image": fig_spec["_image"],
                           "rect": fitted,
                           "alt": alt_txt[:900],
                           "ph": {"idx": pic_ph["idx"]} if pic_ph else None})
            cy = fitted[1] + fitted[3] + gap
            # never let the caption run past the canvas bottom
            bottom = ss["cy"] - int(0.12 * EMU_IN)
            if cy + cap_h > bottom:
                cap_h = max(int(0.22 * EMU_IN), bottom - cy)
                rep["substitutions"].append(
                    "caption box clamped to the canvas bottom; consider a "
                    "shorter caption or a smaller max_height_in")
            shapes.append({"kind": "box", "name": "Figure caption",
                           "rect": (fitted[0], cy, fitted[2], cap_h),
                           "paras": [{"text": full_cap,
                                      "level": 1, "size_pt": CAPTION_PT}]})
            rep["figure"] = {"fig_id": fig_spec.get("fig_id"),
                             "image": fig_spec["_image"],
                             "sha256": sha256_file(fig_spec["_image"]),
                             "rect_emu": list(fitted),
                             "image_px": [iw, ih],
                             "aspect_delta":
                                 abs((fitted[2] / max(fitted[3], 1)) /
                                     (iw / ih) - 1.0)}

        # --- slide number (skip on cover pages, as customary)
        has_sldnum = _ph(layout, ("sldNum",)) is not None
        if plan.get("add_page_numbers", True) and not has_sldnum and \
                spec.get("page_type") != "cover":
            shapes.append({"kind": "pagenum",
                           "rect": (ss["cx"] - int(1.1 * EMU_IN),
                                    ss["cy"] - int(0.45 * EMU_IN),
                                    int(0.9 * EMU_IN), int(0.3 * EMU_IN))})
            rep["page_number"] = "field added (layout has no sldNum ph)"

        # --- notes
        notes = spec.get("notes") or ""
        if rep["moved_to_notes"]:
            notes = (notes + "\n" if notes else "") + \
                "【因版面限制移至备注的要点】\n" + \
                "\n".join("· " + t for t in rep["moved_to_notes"])
        slides_out.append({"n": spec.get("n"),
                           "page_type": spec.get("page_type"),
                           "title": spec.get("title"),
                           "layout_index": lidx,
                           "layout_part": layout["part"],
                           "layout_name": layout.get("name"),
                           "shapes": shapes, "notes": notes,
                           "report": rep,
                           "claim": spec.get("claim"),
                           "evidence": _collect_evidence(spec)})
    log["body_size_distribution"] = {
        str(s): body_sizes.count(s) for s in sorted(set(body_sizes),
                                                    reverse=True)}
    return slides_out


def _collect_evidence(spec):
    ev = []
    for b in spec.get("bullets", []) or []:
        for e in b.get("evidence", []) or []:
            ev.append({"bullet": b.get("text", "")[:80], **e})
    fig = spec.get("figure") or {}
    if fig.get("fig_id"):
        ev.append({"figure": fig.get("fig_id"),
                   "caption": fig.get("caption"),
                   "source": fig.get("source")})
    return ev


# ---------------------------------------------------------------------
# engine: python-pptx
# ---------------------------------------------------------------------
def render_with_pptx(tpl_path, plan, draw_list, out_path, log):
    from pptx import Presentation  # noqa: PLC0415
    from pptx.util import Emu, Pt  # noqa: PLC0415
    from pptx.oxml.ns import qn  # noqa: PLC0415

    prs = Presentation(tpl_path)
    if plan.get("replace_existing", True):
        sldIdLst = prs.slides._sldIdLst
        for sldId in list(sldIdLst):
            rId = sldId.get(qn("r:id"))
            prs.part.drop_rel(rId)
            sldIdLst.remove(sldId)
        log["existing_slides_removed"] = True

    # flat layout list across masters, matching template_map ordering
    layouts = [l for m in prs.slide_masters for l in m.slide_layouts]
    media_cache = {}
    for d in draw_list:
        layout = layouts[d["layout_index"]]
        slide = prs.slides.add_slide(layout)
        used_ph = set()
        for sh in d["shapes"]:
            if sh["kind"] == "ph":
                target = None
                for phs in slide.placeholders:
                    ph_el = phs._element.find(
                        qn("p:nvSpPr") + "/" + qn("p:nvPr") + "/" +
                        qn("p:ph"))
                    if ph_el is None:
                        continue
                    pht = ph_el.get("type", "body")
                    phi = ph_el.get("idx")
                    if pht == sh["ph"].get("type", "body") and \
                            (sh["ph"].get("idx") in (None, "") or
                             str(phi) == str(sh["ph"].get("idx"))):
                        target = phs
                        break
                if target is None:
                    d["report"].setdefault("warnings", []).append(
                        "placeholder %s idx=%s not found on new slide; "
                        "text dropped to notes" % (sh["ph"].get("type"),
                                                   sh["ph"].get("idx")))
                    d["notes"] = (d["notes"] + "\n" if d["notes"] else "") \
                        + "\n".join(p["text"] for p in sh["paras"])
                    continue
                used_ph.add(target.placeholder_format.idx)
                tf = target.text_frame
                tf.word_wrap = True
                for i, para in enumerate(sh["paras"]):
                    p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    p.level = max(para.get("level", 1) - 1, 0)
                    run = p.add_run()
                    run.text = para.get("text", "")
                    if para.get("size_pt"):
                        run.font.size = Pt(para["size_pt"])
                    if para.get("bold"):
                        run.font.bold = True
            elif sh["kind"] == "box":
                tb = slide.shapes.add_textbox(
                    Emu(sh["rect"][0]), Emu(sh["rect"][1]),
                    Emu(sh["rect"][2]), Emu(sh["rect"][3]))
                tb.name = sh.get("name", "TextBox")
                tf = tb.text_frame
                tf.word_wrap = True
                for i, para in enumerate(sh["paras"]):
                    p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    p.level = max(para.get("level", 1) - 1, 0)
                    run = p.add_run()
                    run.text = para.get("text", "")
                    if para.get("size_pt"):
                        run.font.size = Pt(para["size_pt"])
                    if para.get("bold"):
                        run.font.bold = True
            elif sh["kind"] == "pic":
                pic = slide.shapes.add_picture(
                    sh["image"], Emu(sh["rect"][0]), Emu(sh["rect"][1]),
                    Emu(sh["rect"][2]), Emu(sh["rect"][3]))
                if sh.get("alt"):
                    # semantic alt text on the actual pic element
                    pic._element.nvPicPr.cNvPr.set("descr", sh["alt"])
            elif sh["kind"] == "pagenum":
                tb = slide.shapes.add_textbox(
                    Emu(sh["rect"][0]), Emu(sh["rect"][1]),
                    Emu(sh["rect"][2]), Emu(sh["rect"][3]))
                tb.name = "PageNumber"
                p = tb.text_frame.paragraphs[0]
                fld = p._p.makeelement(qn("a:fld"), {
                    "id": "{B6F15528-21D3-4F3E-8A01-%012d}" % d["n"],
                    "type": "slidenum"})
                rPr = fld.makeelement(qn("a:rPr"),
                                      {"lang": "en-US", "sz": "1200",
                                       "dirty": "0"})
                t = fld.makeelement(qn("a:t"), {})
                t.text = str(d["n"])
                fld.append(rPr)
                fld.append(t)
                p._p.append(fld)
        # remove placeholders we deliberately left empty
        for phs in list(slide.placeholders):
            if phs.placeholder_format.idx not in used_ph:
                phs._element.getparent().remove(phs._element)
        if d["notes"]:
            slide.notes_slide.notes_text_frame.text = d["notes"]
    prs.save(out_path)
    return out_path


# ---------------------------------------------------------------------
# engine: stdlib
# ---------------------------------------------------------------------
def render_with_std(tpl_path, plan, draw_list, out_path, log):
    import pptx_std  # noqa: PLC0415
    deck = pptx_std.StdDeck(tpl_path)
    if plan.get("replace_existing", True):
        deck.remove_all_slides()
        log["existing_slides_removed"] = True
    for d in draw_list:
        deck.add_slide(d["layout_part"], d["shapes"],
                       notes_text=d["notes"] or None)
    deck.save(out_path)
    return out_path


# ---------------------------------------------------------------------
def main(argv):
    tpl = plan_path = map_path = fig_path = out_path = None
    work = "/app/work"
    engine = "auto"
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--template" and i + 1 < len(argv):
            tpl = argv[i + 1]; i += 1
        elif a == "--plan" and i + 1 < len(argv):
            plan_path = argv[i + 1]; i += 1
        elif a == "--map" and i + 1 < len(argv):
            map_path = argv[i + 1]; i += 1
        elif a == "--figures" and i + 1 < len(argv):
            fig_path = argv[i + 1]; i += 1
        elif a == "--out" and i + 1 < len(argv):
            out_path = argv[i + 1]; i += 1
        elif a == "--work" and i + 1 < len(argv):
            work = argv[i + 1]; i += 1
        elif a == "--engine" and i + 1 < len(argv):
            engine = argv[i + 1]; i += 1
        i += 1
    if not (tpl and plan_path and map_path and out_path):
        eprint("usage: build_deck.py --template T --map M --plan P "
               "--out O [--figures F] [--work W] [--engine auto|pptx|std]")
        return 2

    tmap = read_json(map_path)
    plan = load_plan(plan_path)
    fmap = read_json(fig_path, default={"figures": []})
    if not tmap:
        eprint("template map unreadable: %s" % map_path)
        return 1

    log = {"built_at": now_iso(), "template": os.path.abspath(tpl),
           "plan": os.path.abspath(plan_path), "out": out_path,
           "engine": None, "slides": []}

    # honour the case's fixed slide count when it is known
    profile = read_json(os.path.join(work, "case_profile.json")) or {}
    hint = ((profile.get("constraints_hints") or {})
            .get("slide_count_hint") or {}).get("value")
    explicit = plan.get("slide_count")
    want = explicit or hint
    if want and len(plan.get("slides", [])) != int(want):
        log.setdefault("warnings", []).append(
            "plan has %d slides but the case fixes %d; kept the plan's "
            "count — reconcile before delivery unless task.md allows a "
            "range" % (len(plan.get("slides", [])), int(want)))

    draw_list = build_draw_list(plan, tmap, fmap, log)

    use = {"pptx_std": "std", "stdlib": "std", "python-pptx": "pptx",
           "pptx": "pptx", "std": "std", "auto": "auto"}.get(
               engine.lower() if engine else "", None)
    if use is None:
        eprint("unknown --engine %r (use auto|pptx|std)" % engine)
        return 2
    if use == "auto":
        try:
            import pptx  # noqa: F401
            use = "pptx"
        except ImportError:
            use = "std"
    if use == "pptx":
        try:
            render_with_pptx(tpl, plan, draw_list, out_path, log)
        except Exception as exc:  # engine failed -> honest fallback
            log["pptx_engine_error"] = str(exc)[:300]
            eprint("python-pptx engine failed (%s); falling back to stdlib"
                   % exc)
            use = "std"
    if use == "std":
        render_with_std(tpl, plan, draw_list, out_path, log)
    log["engine"] = use
    log["slides"] = [{"n": d["n"], "page_type": d["page_type"],
                      "title": d.get("title"),
                      "layout": d["layout_name"],
                      "layout_part": d["layout_part"],
                      "claim": d.get("claim"),
                      "evidence": d.get("evidence"),
                      "report": d["report"]} for d in draw_list]
    os.makedirs(work, exist_ok=True)
    write_json(os.path.join(work, "build_log.json"), log)
    n_warn = sum(len(s["report"].get("warnings", [])) for s in log["slides"])
    print(json.dumps({"engine": use, "slides": len(draw_list),
                      "out": out_path, "warnings": n_warn,
                      "body_sizes": log.get("body_size_distribution"),
                      "build_log": os.path.join(work, "build_log.json")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
