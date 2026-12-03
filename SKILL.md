---
name: academic-ppt-template-fit
description: >-
  Build an editable academic slide deck that genuinely applies a given
  .pptx/.potx template (real master/layout/placeholder inheritance), from
  paper PDFs or an existing deck, with per-slide evidence mapping back to
  source pages/figures, speaker notes, deterministic layout rules
  (font-size ladder, overflow-to-notes, aspect-preserving figure fit) and
  exported PDF/PNG render verification. Use whenever a task supplies a
  paper plus a slide template (optionally a starting deck) and asks for
  an academic presentation / 学术汇报 / 论文转PPT / 模板与格式适配 deliverable
  that must stay editable, auditable and re-runnable.
---

# Academic PPT template & format adaptation

## What this skill is for

Turn a fixed case — paper PDF(s) (+ optional figure files) + a real
template (+ optional starting deck) + fixed audience/time/slide-count
rules in `task.md` — into:

1. an **editable .pptx** whose slides truly inherit the template's
   layouts/master/theme (placeholder shapes carry no own geometry,
   fonts/colours are never hard-coded);
2. a **per-slide evidence map** (every claim and figure points to a PDF
   page / block / figure label);
3. **speaker notes** on every slide, written for the ear, not the eye;
4. **render + version records**: exported PDF, per-slide PNGs, font
   substitution report, verification report, artifact hashes, a
   `ghost_deck.md` argument spine, and an honest `result.json`.

Built for the Harbor runtime contract: input under `/input`, work under
`/app/work`, deliverables under `/app/output` including `result.json`
with the case's `case_id` and ALL original `output_contract` fields.
Budget: ~64 model requests / 900 s. Phase A banks a complete deliverable
in one command; Phase B is where the scientific quality comes from.

## Phase A — bank a complete, honest deliverable (1 command)

Read `/input/task.md` yourself first; honour its fixed audience,
duration, language and slide count exactly. File names and domain labels
are hints only — the actual files are the ground truth. Then run:

```bash
SK=/skills/weekly-skill          # the folder containing this SKILL.md
python $SK/scripts/run_case.py --input /input --work /app/work \
    --output /app/output [--max-slides N]
```

（若环境只有 `python3` 没有 `python`，换用 `python3`；不要把预算花在
安装包装上——每个缺失的后端都会自动降级并记录。）

`run_case.py` chains probe → parse (EVERY paper) → inspect template
(+ starting deck) → figure extraction → draft → build → export →
verify → one mechanical auto-fix pass → result, and writes
`/app/work/stage_status.json` (per-stage exit codes, seconds, tails).
It never raises: failed stages are recorded and later stages run on what
exists; `result.json` is written even when the deck failed. **Read its
stdout to the end: the `next_actions` field is your prioritized Phase-B
fix queue** (translate, rewrite label titles, fix figure references),
each item mapped to the verify check that will flip to PASS.

The 18-check verifier includes two content gates that make an unrefined
draft IMPOSSIBLE to mistake for a finished deck:
`language_matches_task` (the delivered text must actually be in the
language task.md fixes) and `action_titles` (content-page titles must
be conclusion sentences, not topic labels). A mechanical draft fails
both on purpose — they flip to PASS only after real Phase B work.

**Content source is decided by the task, not by file names:**
- paper PDF(s), no edit instruction → **paper-first**: every bullet is
  drafted as a verbatim paper sentence with page/block evidence;
- a starting deck plus edit/adapt/改编/适配 wording → **deck-first**:
  the old deck's slides are migrated page by page and evidence cites
  `old_deck.pptx` slide numbers;
- both present without edit wording → paper-first, and the old deck's
  full text is still dumped to `/app/work/deck_map_deck_text.md`;
- several papers → all are parsed, all appear in `sources`, figure ids
  are namespaced per paper (`p2_fig1`), and the fact-check corpus spans
  every paper;
- no template → a real default template is generated and the
  substitution is declared in `uncertainties`; never skip the build.

## Phase B — rewrite the draft into a talk (mandatory, not optional)

The Phase-A draft is deliberately literal: it guarantees evidence, not
eloquence. **A deck that still has section names as titles and verbatim
paragraph sentences as bullets is NOT finished.** With the deliverable
already banked, now do the actual intellectual work on
`/app/work/slide_plan.json` (schema: **`docs/plan_schema.md`**):

1. Read `/app/output/ghost_deck.md` and the paper's `fulltext.md`
   sections for the pages you keep. If reading only the titles does not
   retell the paper's argument, the deck fails the ghost-deck test.
2. Rewrite every content `title` as an **action title**: one complete
   conclusion sentence in the task's language, carrying the page's key
   number or comparison where one exists ("CovDec 在 0.25 采样率下准确率
   提升 11.3 个百分点", not "Results"). `claim` renders as a bold lead
   paragraph under the title; make it support the title, not repeat it.
3. Rewrite bullets as spoken-language points (≤5 per slide, ≤2 lines
   each): state the finding, then the evidence. **Never change a number,
   unit, figure label or method name**; keep `evidence.quote` in the
   source language so the verifier can still match it.
4. If `task.md` requires Chinese (or another language), translate the
   visible text — titles, claims, bullets, captions — while keeping
   numbers, symbols, figure numbers and quotes verbatim.
5. Rewrite `notes` as a spoken script: opening sentence, which number to
   stress, transition to the next page, and one anticipated question
   with its evidence. Do not repeat the bullets verbatim. Match the
   fixed duration: roughly 150–200 Chinese characters (or 100–130
   English words) per minute of talk across the whole deck.
6. Resolve every `TODO` from the real paper text; a plan with TODOs may
   be built but must never be the final deliverable. Use only layouts
   present in `template_map.md` and figure ids from `figure_map.json`.

## Phase C — rebuild, verify, and stop on evidence

After every plan edit, re-run all four commands (verify's
`report_freshness` check rejects stale reports, and `build_result`
downgrades delivery if the verify report predates the deck):

```bash
python $SK/scripts/build_deck.py --template <template.pptx> \
    --map /app/work/template_map.json --plan /app/work/slide_plan.json \
    --figures /app/work/figures/figure_map.json \
    --out /app/output/deck.pptx --work /app/work
python $SK/scripts/export_render.py --deck /app/output/deck.pptx \
    --map /app/work/template_map.json --outdir /app/work/render
python $SK/scripts/verify_deck.py --deck /app/output/deck.pptx \
    --template <template.pptx> --plan /app/work/slide_plan.json \
    --build /app/work/build_log.json --parsed /app/work/parsed \
    --render /app/work/render/render_report.json \
    --profile /app/work/case_profile.json \
    --out /app/work/verify_report.json
python $SK/scripts/build_result.py --case /input/case.json \
    --work /app/work --outdir /app/output --deck /app/output/deck.pptx \
    --render /app/work/render/render_report.json
```

修订纪律：一轮只修一类问题；同一页两次修不好就拆页或删内容，
**不再降字号**（阶梯下限 12 pt 已由构建器强制，溢出要点自动移入
备注并记录）；连续两轮 PASS 即停手。

**Done means all of these are true:**
- [ ] slide count == the task's fixed count; cover → outline →
      problem/method/evidence → conclusion/limitations all present;
- [ ] `verify_report.md` has no FAIL you could fix by editing the plan;
      unfixable ones (e.g. no LibreOffice) are named in `uncertainties`;
- [ ] `ghost_deck.md` reads as a coherent argument in the task language;
- [ ] every content page has an action title, a claim, real figures with
      captions/alt text, and spoken speaker notes;
- [ ] `result.json` carries `case_id`, every original `output_contract`
      field (sources / uncertainty / change records included), honest
      `status`, and paths that point into `/app/output`.

Do not spend the last turns re-reading the paper: if the wall clock is
nearly exhausted, ship the banked deliverable with honest status.

## How the six graded elements are covered

| 要素 | 机制 |
|---|---|
| 论文主线 | plan 的 claim + page_type 序列（问题→方法→结果→局限），draft_plan 从 structure.json/blocks.jsonl 逐字起草，agent 修订；导出 ghost_deck.md 标题主张链供一键复核主线 |
| 页结构 | 只用 template_map 中真实存在的版式；占位符缺失时的替代方案全部记入 build_log |
| 图表引用 | figure_map（页码+题注+裁切区域）→ 幻灯片等比嵌入 + 来源标注 + 语义 alt 文本（题注原文）；verify 核对图号引用、图片 hash 与 alt 覆盖 |
| 讲解逻辑 | 每页 notes（讲稿+过渡+预期追问+溢出要点），duration/audience/language 来自 task.md |
| 模板约束 | 主题字体/颜色不硬编码、逐字节或语义级 theme 一致性校验、字号阶梯、批量页码字段 |
| 导出渲染 | soffice 导出 PDF + pdftoppm 逐页 PNG、页数一致性、空白页/低墨量页、fc-list 字体替换清单 |

## Abnormal inputs and honest failure modes

- **模板缺失或不是 zip/pptx** — probe/inspect 会明说；用真实默认模板
  继续并把该限制写入 uncertainties，不假装套用了指定模板。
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
- **预算紧张** — Phase A 的一条命令就已交付完整产物；草稿不修订也
  能交付，修订只是把"能用"提升为"讲好"。任何时刻都要有一个诚实的
  result.json——900 秒墙钟到时还停在 plan 修订是最大的失分模式。

## What this skill does NOT do

- 不替论文做科学判断：页面论断必须能在源材料中定位，找不到就写
  “文中未报告”。
- 不重绘论文图表：只裁切/引用原图，保证图与数据对应。
- 不包含任何预置答案：所有产物来自运行时实际输入。
- 不把"工具未安装"写成"渲染失败"，也不把"没找到"写成"不相关"；
  缺证据就标 unknown 并写进 uncertainties。
