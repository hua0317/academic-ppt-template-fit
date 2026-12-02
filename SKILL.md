---
name: academic-ppt-template-fit
description: >-
  Build an editable academic slide deck that genuinely applies a given
  .pptx/.potx template (real master/layout/placeholder inheritance), from
  a paper PDF or research material, with per-slide evidence mapping back
  to source pages/figures, speaker notes, deterministic layout rules
  (font-size ladder, overflow-to-notes, aspect-preserving figure fit) and
  exported PDF/PNG render verification. Use whenever a task supplies a
  paper plus a slide template (optionally a starting deck) and asks for
  an academic presentation / 学术汇报 / 论文转PPT / 模板与格式适配 deliverable
  that must stay editable, auditable and re-runnable.
---

# Academic PPT template & format adaptation

## What this skill is for

Turn a fixed case — paper PDF (+ optional figure files) + a real
template (+ optional starting deck) + fixed audience/time/slide-count
rules in `task.md` — into:

1. an **editable .pptx** whose slides truly inherit the template's
   layouts/master/theme (placeholder shapes carry no own geometry,
   fonts/colours are never hard-coded);
2. a **per-slide evidence map** (every claim and figure points to a PDF
   page / block / figure label);
3. **speaker notes** on every slide;
4. **render + version records**: exported PDF, per-slide PNGs, font
   substitution report, verification report, artifact hashes — enough
   for a third party to re-run and check page by page.

It is built for the Harbor runtime contract: input under `/input`, work
under `/app/work`, deliverables under `/app/output` including
`result.json` with the case's `case_id` and all original
`output_contract` fields. Budget: ~64 model requests / 900 s — the
workflow below is designed to need **at most ~10 model turns**; spend
them on reading the paper and writing the slide plan, not on plumbing.

## Step 0 — probe (1 command, no thinking first)

```bash
SK=/skills/weekly-skill          # the folder containing this SKILL.md
python $SK/scripts/probe_case.py --input /input --work /app/work
```

（若环境只有 `python3` 没有 `python`，以下所有命令换用 `python3`；
不要把预算花在安装包装上——每个缺失的后端都会自动降级并记录。）

Read the printed summary and `/app/work/case_profile.json`: which PDF is
the paper, which file is the template, whether a starting deck exists,
what `case_id` and `output_contract` require, and which tools are
actually installed. **Read `/input/task.md` yourself** and honour its
fixed audience, duration and slide count exactly; treat file names and
domain labels as hints only — the actual files are the ground truth.

## Step 1 — parse the paper and inspect the template (3 commands)

```bash
python $SK/scripts/parse_pdf.py <paper.pdf> --outdir /app/work/parsed --ocr auto
python $SK/scripts/inspect_template.py <template.pptx> --out /app/work/template_map.json
python $SK/scripts/extract_figures.py <paper.pdf> --parsed /app/work/parsed \
    --outdir /app/work/figures
```

Then read, in this order: `template_map.md` (layout palette — the only
layouts you may use), `parsed/structure.json` + `parsed/fulltext.md`
(the paper's storyline), `figures/figure_map.json` (which figures exist,
with page + caption + confidence). If a stage reports `partial`/`failed`
in `parsed/summary.json`, continue with what exists and record the
limitation — never invent content.

If the case also supplies a **starting deck**, run
`inspect_template.py <deck.pptx> --out /app/work/deck_map.json` on it as
well: its `existing_slides` section tells you what the old deck already
contains. The default plan mode (`replace_existing: true`) rebuilds all
slides on the *template* using the paper + the old deck's content as
sources; set `replace_existing: false` only if the task asks to keep the
old slides and append.

## Step 2 — author the slide plan (your main intellectual work)

Write `/app/work/slide_plan.json` following **`docs/plan_schema.md`**
(schema, page-type rules, layout policy). Core rules:

- Slide count, language, audience and duration come from `task.md` /
  `case.json`, not from habit.
- Storyline: 问题 → 方法 → 结果 → 局限/结论, one claim per slide
  (`claim` field); cover, outline, content, figure, conclusion pages as
  needed.
- Every bullet that states a fact/number carries `evidence` with the
  source page and a verbatim quote; figure slides use `fig_id`s from
  `figure_map.json` and keep the source's own figure numbering
  (图3 stays 图3).
- Numbers must be copied verbatim from `fulltext.md` — the verifier
  cross-checks every multi-digit/decimal/year token on the slides
  against the source text.
- Notes: what the speaker says, anticipates (Q&A), or had to move off
  the slide — not a copy of the bullets.
- Use only layouts listed in `template_map.md`; prefer the layout whose
  placeholders match the page (e.g. a two-content or picture layout for
  figure pages).

## Step 3 — build the deck (1 command)

```bash
python $SK/scripts/build_deck.py --template <template.pptx> \
    --map /app/work/template_map.json --plan /app/work/slide_plan.json \
    --figures /app/work/figures/figure_map.json \
    --out /app/output/deck.pptx --work /app/work
```

The builder (python-pptx if installed, else a stdlib writer) applies the
deterministic layout policy documented in `docs/plan_schema.md`: titles
and bullets go into real placeholders; figures fit their box preserving
aspect ratio; body size comes from the 20/18/16/14/12 pt ladder and
overflowing bullets move to the notes (logged) — fonts are never shrunk
below 12 pt; a slide-number field is added when layouts lack one. Read
`/app/work/build_log.json`: every substitution, size decision and moved
bullet is recorded there.

## Step 4 — export and verify (2 commands)

```bash
python $SK/scripts/export_render.py --deck /app/output/deck.pptx \
    --map /app/work/template_map.json --outdir /app/work/render
python $SK/scripts/verify_deck.py --deck /app/output/deck.pptx \
    --template <template.pptx> --plan /app/work/slide_plan.json \
    --build /app/work/build_log.json --parsed /app/work/parsed \
    --render /app/work/render/render_report.json \
    --out /app/work/verify_report.json
```

Fix whatever `verify_report.md` flags as FAIL that you can fix by
editing the plan (e.g. dangling figure references, numbers not found in
the source, missing notes) and re-run steps 3–4. Checks you cannot fix
(e.g. no LibreOffice on the machine) stay as recorded uncertainties.

## Step 5 — assemble the result (1 command)

```bash
python $SK/scripts/build_result.py --case /input/case.json \
    --work /app/work --outdir /app/output --deck /app/output/deck.pptx \
    --render /app/work/render/render_report.json
```

This writes `/app/output/result.json` (`case_id`, all `output_contract`
fields, honest `status` ∈ complete/partial/failed, sources, evidence
map, uncertainties, change log, artifact hashes) and copies the deck,
rendered PDF/PNGs, evidence map, template map, build log and
verification report into `/app/output`. **Write a minimal honest
result.json early** (you may run this step right after step 3 and again
at the end) — a partial result that says its limits beats a missing one.

## How the six graded elements are covered

| 要素 | 机制 |
|---|---|
| 论文主线 | plan 的 claim + page_type 序列（问题→方法→结果→局限），由 agent 从 structure.json/fulltext.md 提炼 |
| 页结构 | 只用 template_map 中真实存在的版式；占位符缺失时的替代方案全部记入 build_log |
| 图表引用 | figure_map（页码+题注+裁切区域）→ 幻灯片等比嵌入 + 来源标注；verify 核对图号引用与图片 hash |
| 讲解逻辑 | 每页 notes（讲稿+预期追问+溢出要点），duration/audience 来自 task.md |
| 模板约束 | 主题字体/颜色不硬编码、逐字节或语义级 theme 一致性校验、字号阶梯、批量页码字段 |
| 导出渲染 | soffice 导出 PDF + pdftoppm 逐页 PNG、页数一致性、空白页/低墨量页、fc-list 字体替换清单 |

## Abnormal inputs and honest failure modes

- **模板缺失或不是 zip/pptx** — probe/inspect 会明说；用 python-pptx
  默认模板继续并把该限制写入 uncertainties，不假装套用了指定模板。
- **模板缺版式/占位符** — build_deck 在内容区放置替代文本框并在
  build_log 记录 `substitutions`；绝不把论文整段粘进默认空白页。
- **文本溢出** — 字号阶梯到 12 pt 为止；仍溢出则要点移入备注并记录
  `moved_to_notes`；verify 的 text_overflow 复核。
- **字体缺失** — export_render 用 fc-list 对照主题字体，替换风险写入
  `font_substitutions` 与 uncertainties。
- **图片源失效/无法裁切** — 该页保留文字，build_log 记 warning，
  figure_map 中 `confidence: low` 的裁切结果须人工看一眼再用。
- **扫描件 PDF** — parse_pdf 的 OCR 阶段自动降级并逐页标注可信度。
- **导出失败** — render_report 记录 `error`，result.json 降为
  `partial`；不得伪造 PDF/PNG。
- **预算紧张** — 优先级：probe → parse/inspect → plan → build →
  result.json → export → verify → 修复。任何时刻都要有一个诚实的
  result.json。

## What this skill does NOT do

- 不替论文做科学判断：页面论断必须能在源材料中定位，找不到就写
  “文中未报告”。
- 不重绘论文图表：只裁切/引用原图，保证图与数据对应。
- 不包含任何预置答案：所有产物来自运行时实际输入。
