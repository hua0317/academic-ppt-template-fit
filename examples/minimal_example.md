# 最小调用示例（示意）

> 本示例使用 `make_fixture.py` 生成的**合成**模板与**合成**论文，
> 所有输出均为示意，用于说明接口与流程；**不是**平台正式案例，也
> 不代表任何评测成绩。

## 输入

```
fixture/
  case.json        # {"case_id": "fixture-001", "output_contract": {...}}
  task.md          # “8 页中文组会汇报，10 分钟，套用 template.pptx …”
  paper.pdf        # 4 页合成论文，含 Figure 1/2 与具体数字
  template.pptx    # 含 11 个版式的真实母版模板
  deck.pptx        # 3 页"旧稿"，用于验证起始 deck 导出与 deck-first 迁移
```

## 调用

一条命令跑完整条流水线（推荐，编排器逐阶段记录状态与耗时）：

```bash
SK=/path/to/skill
python $SK/scripts/run_case.py --input fixture --work work --output output \
    --max-slides 8
```

分阶段手动调用（用于调试或编排器之外的定制流程）：

```bash
SK=/path/to/skill
python $SK/scripts/probe_case.py --input fixture --work work
python $SK/scripts/parse_pdf.py fixture/paper.pdf --outdir work/parsed
python $SK/scripts/inspect_template.py fixture/template.pptx --out work/template_map.json
python $SK/scripts/extract_figures.py fixture/paper.pdf --parsed work/parsed \
    --outdir work/figures
# 机械起草 plan：要点为逐字原句 + page/block 证据，页数对齐 task.md
python $SK/scripts/draft_plan.py --parsed work/parsed \
    --figures work/figures/figure_map.json --map work/template_map.json \
    --out work/slide_plan.json --profile work/case_profile.json --max-slides 8
# Agent 就地修订 work/slide_plan.json：消灭 TODO、改写每页 claim、
# 按 task.md 语言翻译（架构见 docs/plan_schema.md）
python $SK/scripts/build_deck.py --template fixture/template.pptx \
    --map work/template_map.json --plan work/slide_plan.json \
    --figures work/figures/figure_map.json --out output/deck.pptx --work work
python $SK/scripts/export_render.py --deck output/deck.pptx \
    --map work/template_map.json --outdir work/render
python $SK/scripts/verify_deck.py --deck output/deck.pptx \
    --template fixture/template.pptx --plan work/slide_plan.json \
    --build work/build_log.json --parsed work/parsed \
    --render work/render/render_report.json --out work/verify_report.json
python $SK/scripts/build_result.py --case fixture/case.json --work work \
    --outdir output --deck output/deck.pptx --render work/render/render_report.json
```

## 示意输出（节选，来自合成夹具自测）

```json
// build_deck.py stdout（示意）
{"engine": "pptx", "slides": 8, "out": "output/deck.pptx", "warnings": 0,
 "body_sizes": {"18": 5},
 "build_log": "work/build_log.json"}

// verify_deck.py stdout（示意；本机无 LibreOffice 时 render_consistency
// 会记为待核，result.json 相应降为 partial）
{"overall": "pass", "failing": [], "report": "work/verify_report.json"}

// result.json 关键字段（示意）
{"case_id": "fixture-001", "status": "complete", "slide_count": 8,
 "verification": "pass",
 "uncertainties": []}
```

完整自测（58 项断言，含溢出移备注、图件 hash 核对、数字溯源、页数
对照任务、机械起草 plan 的逐字引用与零 TODO 可构建性、run_case
编排器 paper-first / deck-first 两种模式端到端）：

```bash
python examples/selfcheck.py
```
