# academic-ppt-template-fit — 学术 PPT 模板与格式适配 Skill

把“论文 PDF + 指定模板（+可选起始 deck）+ 固定听众/时长/页数”变成一份
**真实套用模板、证据可逐页回溯、可继续编辑、可被他人复跑核对**的学术汇报
产物：可编辑 .pptx、页级证据映射、讲稿备注、导出 PDF/PNG 预览与校验记录。

## 目录结构

```
SKILL.md                  # Agent 加载的技能说明（触发条件、五步工作流、异常处理）
README.md                 # 本文件：依赖、方法、限制、自查、维护
docs/
  plan_schema.md          # slide_plan.json 架构 + 确定性版式策略（字号阶梯等）
scripts/
  probe_case.py           # 输入盘点：论文/模板/起始deck、约束提示、工具与字体探测
  inspect_template.py     # 模板体检：母版/版式/占位符/主题色/主题字体/页面尺寸
  parse_pdf.py            # 论文解析流水线（复用已验证的 sci-pdf-evidence-parse）
  pdf_probe.py 等          #   └─ probe/extract/structure/tables/formulas/ocr 各阶段
  extract_figures.py      # 图件提取：题注定位 + 矢量/位图区域裁切（PyMuPDF）
  fit_util.py             # 文本适配估算：字号阶梯、换行/行高模型（双引擎共用）
  build_deck.py           # 组装 draw list：版式解析、几何计算、溢出处理、调度引擎
  pptx_std.py             # 无 python-pptx 时的 stdlib 兜底写入引擎
  export_render.py        # soffice 导出 PDF、pdftoppm 逐页 PNG、字体替换清单
  verify_deck.py          # 10 项只读校验（继承链/主题保真/溢出/图号/数字溯源…）
  build_result.py         # 装配 /app/output/result.json 并复制全部证据件
examples/
  make_fixture.py         # 生成合成模板+合成论文夹具（示意，非正式案例）
  selfcheck.py            # 端到端自测：双引擎 37 项断言
  minimal_example.md      # 最小调用示例（示意输出，非正式案例结果）
```

## 依赖与安装

核心流程仅需 Python 3.8+ 标准库即可启动；按可用性自动选择后端：

| 后端 | 用途 | 缺失时的行为 |
|---|---|---|
| python-pptx ≥1.0 | 首选 deck 写入引擎 | 自动切换 `pptx_std.py`（纯 stdlib，真实继承链不变） |
| PyMuPDF (fitz) ≥1.24 | PDF 版面解析、图件裁切 | 退化为 pdftotext 文本 + 整页渲染，裁切限制如实记录 |
| pdfplumber ≥0.11 | 论文表格提取 | 退化为词网格法并标注方法 |
| LibreOffice (soffice) | pptx→PDF 导出 | render_report 记录 error，导出件缺失写入 uncertainties，不伪造 |
| poppler (pdftotext/pdftoppm) | 兜底解析、PDF→PNG | 仅影响兜底路径 |
| tesseract ≥4 | 扫描页 OCR | 逐页标注不可读 |
| fontconfig (fc-list) | 主题字体装机核查 | 字体替换检查标注为“未能执行” |

评测环境（题目 resources 所列 scientific-python / office-renderer /
pdf-text-tool / pdf-render-tool / font-discovery）覆盖上述后端；本地复跑
任选安装：`python -m pip install python-pptx pymupdf pdfplumber`。
所有脚本以相对方式定位同目录资源，不依赖任何个人文件或手工步骤。

## 调用方式（评测运行时契约）

```bash
SK=/skills/weekly-skill
python $SK/scripts/probe_case.py --input /input --work /app/work
python $SK/scripts/parse_pdf.py /input/<paper>.pdf --outdir /app/work/parsed --ocr auto
python $SK/scripts/inspect_template.py /input/<template>.pptx --out /app/work/template_map.json
python $SK/scripts/extract_figures.py /input/<paper>.pdf --parsed /app/work/parsed \
    --outdir /app/work/figures
# …Agent 阅读产物，按 docs/plan_schema.md 编写 /app/work/slide_plan.json …
python $SK/scripts/build_deck.py --template /input/<template>.pptx \
    --map /app/work/template_map.json --plan /app/work/slide_plan.json \
    --figures /app/work/figures/figure_map.json \
    --out /app/output/deck.pptx --work /app/work
python $SK/scripts/export_render.py --deck /app/output/deck.pptx \
    --map /app/work/template_map.json --outdir /app/work/render
python $SK/scripts/verify_deck.py --deck /app/output/deck.pptx \
    --template /input/<template>.pptx --plan /app/work/slide_plan.json \
    --build /app/work/build_log.json --parsed /app/work/parsed \
    --render /app/work/render/render_report.json --out /app/work/verify_report.json
python $SK/scripts/build_result.py --case /input/case.json --work /app/work \
    --outdir /app/output --deck /app/output/deck.pptx \
    --render /app/work/render/render_report.json
```

## 关键方法

1. **真实模板套用**：新页只携带占位符类型/idx 与文本，几何、字体、
   颜色全部由 版式→母版→主题 链继承；verify_deck 逐页解析关系链
   （slide→slideLayout→slideMaster→theme）并以字节级/语义级比对确认
   主题未被改写。占位符缺失时在版心内放置替代文本框并记入
   `build_log.json → substitutions`。
2. **可解释的字号阶梯**：fit_util 用字形宽度模型（CJK 1.0 em /
   ASCII 0.52 em、行高 1.25×、安全系数 1.10）估算块高，正文取
   20/18/16/14/12 pt 中首个可容纳档；12 pt 仍溢出则把尾部要点移入
   备注（`moved_to_notes` 记录），杜绝“压字号硬塞”。
3. **图表适配**：图件从论文 PDF 按“题注定位 + 同页图形并集”裁切
   （200 dpi，保留坐标轴与图例），按像素宽高比等比嵌入目标框
   （不拉伸、不裁切），图号沿用源编号，图下加 10 pt 题注与来源
   （文件+页码）；verify 以 sha256 核对计划图件确实入册、显示宽高比
   偏差 <2%、正文图号引用无悬空。
4. **批量一致性**：页码字段整册统一；verify 汇总标题几何种类数与
   显式字号分布，跨页漂移即报警。
5. **导出渲染横切核查**：soffice 导出 PDF，pdftoppm 逐页 PNG；
   核对 PDF 页数==页数、空白页/低墨量页（图片丢失信号）、fc-list
   对照主题字体的替换风险；全部写入 render_report.json。
6. **诚实性机制**：每个阶段状态落盘；result.json 强制 case_id 与
   output_contract 字段齐全（无生产者的字段置 null 并记入
   uncertainties）；verify 把页面上每个多位数/小数/年份与源文本比对，
   对不上的列入复核清单；材料缺失、无法判断、运行失败分别说明。

## 适用范围与限制

- 适用：英/中文论文（常见单双栏版式）→ 学术汇报 pptx；模板为
  .pptx/.potx（Office Open XML）；支持含起始 deck 的改写场景
  （replace_existing=false 时保留原页）。
- 限制：.ppt/.pot（二进制旧格式）需先由 LibreOffice 另存为 .pptx；
  纯图片型 PDF 的图件裁切置信度低（figure_map 标 low，需人工过目）；
  EMF/WMF/EPS 图件不能嵌入，需先转 PNG；无 LibreOffice 的环境无法导出
  PDF，只能交付 pptx + 结构校验并声明缺口。
- 不自包含任何预置答案；所有输出均来自运行时实际输入。

## 自查方法

1. 一键自测（合成夹具，非平台成绩）：
   `python examples/selfcheck.py` —— 37 项断言覆盖双引擎；所有产物写入
   系统临时目录（首行打印路径），不会在技能包内留下任何二进制文件
   （平台预检拒收 .pdf/.pptx 等类型，历史上曾有提交因 selfcheck
   残留被整包拒收）。
   （python-pptx / stdlib）的继承链、主题保真、图件嵌入与宽高比、
   备注覆盖、溢出移备注、字号阶梯下限、数字溯源、result.json 契约。
2. 打开 `verify_report.md`：确认 10 项检查无 FAIL；有 FAIL 先修 plan
   再重建。
3. 抽 1 页含图页：对照 `render/png/slide-N.png` 与论文原图，确认图号、
   题注、坐标轴文字可读。
4. 抽 3 个页面数字：与 `parsed/fulltext.md` 逐字一致。
5. 确认 `/app/output/result.json` 的 status 与 uncertainties 如实反映
   本次运行的缺口。

## 验证记录（开发期自测，非平台成绩）

- `examples/selfcheck.py`（合成夹具：python-pptx 默认模板 11 版式 +
  4 页合成论文）：双引擎 35/35 通过。
- 真实论文抽查（15 页双栏 arXiv 论文）：4/4 题注图件正确裁切，矢量
  散点图的坐标轴与图例完整保留。

## 维护

版本 1.0（2026-12）。更新记录：

- 2026-12-02：首版。随包文件仅 .md/.py/.txt，共 24 个文本文件；
  公开作品仓库 https://github.com/hua0317/academic-ppt-template-fit
  （与本包内容一致，见 GITHUB_URL.txt）。符合平台 Skill 资源白名单
  （.md/.py/.json/.csv/.txt/.bib/.tex）与 ≤50 文件 / 单文件 ≤500KB /
  总量 ≤2MB 约束；不含隐藏文件、符号链接与缓存目录。已通过
  `playground submit --dry-run` 打包预检（23 个产物全部接收，无类型
  拒绝）。
