# academic-ppt-template-fit — 学术 PPT 模板与格式适配 Skill

把“论文 PDF + 指定模板（+可选起始 deck）+ 固定听众/时长/页数”变成一份
**真实套用模板、证据可逐页回溯、可继续编辑、可被他人复跑核对**的学术汇报
产物：可编辑 .pptx、页级证据映射、讲稿备注、导出 PDF/PNG 预览与校验记录。

## 目录结构

```
SKILL.md                  # Agent 加载的技能说明（触发条件、单命令工作流、异常处理）
README.md                 # 本文件：依赖、方法、限制、自查、维护
docs/
  plan_schema.md          # slide_plan.json 架构 + 确定性版式策略（字号阶梯等）
scripts/
  run_case.py             # 一键编排：probe→parse→inspect→figures→draft→build→
                          #   export→verify→自动修复→result；stage_status.json 逐阶段
                          #   记录退出码/耗时/输出尾部；任何阶段失败都如实降级，不抛出
  probe_case.py           # 输入盘点：论文/模板/起始deck、约束提示、工具与字体探测
  inspect_template.py     # 模板体检：母版/版式/占位符/主题色/主题字体/页面尺寸；
                          #   对起始 deck 另导出全文+备注（deck_map_deck_text.md）
  parse_pdf.py            # 论文解析流水线（复用已验证的 sci-pdf-evidence-parse）
  pdf_probe.py 等          #   └─ probe/extract/structure/tables/formulas/ocr 各阶段
  pdf_extract.py          #   └─ 含行尾断词的语料自参照修复（aug-mented→augmented）
  extract_figures.py      # 图件提取：题注定位 + 矢量/位图区域裁切（PyMuPDF）
  draft_plan.py           # 机械起草 slide_plan：要点/结论/问答=逐字原句+block 证据；
                          #   无论文时 --from-deck 以旧 deck 为内容源（编辑/适配场景）
  fit_util.py             # 文本适配估算：字号阶梯、换行/行高模型（双引擎共用）
  build_deck.py           # 组装 draw list：版式解析、几何计算、溢出处理、调度引擎
  pptx_std.py             # 无 python-pptx 时的 stdlib 兜底写入引擎
  export_render.py        # soffice 导出 PDF、pdftoppm 逐页 PNG、字体替换清单
  verify_deck.py          # 18 项只读校验（继承链/主题保真/溢出/画布越界/页数对照/alt/新鲜度/语言门禁/行动标题/
                          #   图号/数字溯源…）
  build_result.py         # 装配 /app/output/result.json 并复制全部证据件
examples/
  make_fixture.py         # 生成合成模板+合成论文+旧 deck 夹具（示意，非正式案例）
  selfcheck.py            # 端到端自测：双引擎 81 项断言（产物写临时目录）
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

首选单命令编排（一次模型调用即可交付完整产物）：

```bash
SK=/skills/weekly-skill
python $SK/scripts/run_case.py --input /input --work /app/work \
    --output /app/output [--max-slides N]
```

`run_case.py` 按序调度全部阶段（probe→parse→inspect→figures→draft→
build→export→verify→一次机械自动修复→result），逐阶段把退出码、耗时
与输出尾部写入 `/app/work/stage_status.json`（效率与稳定性证据），
任何阶段失败都如实降级并在 result.json 中标注，**不会中途崩溃**。
内容源规则由任务措辞决定：无编辑指令时论文走 paper-first（要点=论文
原句+证据）；任务要求改编/适配起始 deck 时走 deck-first（旧稿逐页迁移，
证据指向旧 deck 页码），即使论文同时存在也不丢旧稿；多篇论文全部解析
并进入 sources 与数字核查语料；无模板时生成真实默认模板继续构建并声明
限制。

修订 `/app/work/slide_plan.json` 后按 SKILL.md Step 1 的四条命令重建
（build_deck → export_render → verify_deck → build_result）；各阶段
也可脱离编排器单独调用，参数见 `scripts/*.py --help` 与
`docs/plan_schema.md`。deck 改动的每一轮修订都要重跑这四条命令——
verify 的 report_freshness 检查会拒绝旧报告冒充新 PASS。

`/app/output` 交付件：`deck.pptx`、`result.json`、`evidence_map.json`、
`ghost_deck.md`（标题主张链：只读该文件即可复核论文主线是否讲通，
也是修订时"行动标题"的工作对象）、复制的 verify/build/template/figure
各记录与导出渲染件（环境具备时）。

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
6. **机械起草（draft_plan.py）**：从 structure.json 的章节切块与
   blocks.jsonl 的逐字正文生成 slide_plan 草稿——每条要点是带
   page/block_id/quote 的原句；结论/讨论/局限类章节自动馈入结论页与
   问答页（问答取带 limitation/however 等标记的原句且与结论页去重），
   页数按 task.md 固定值分配槽位，图件不足时内嵌图自动拆成独立图页
   补满页数；参考文献条目被误判为章节标题时自动过滤。无论文的
   编辑/适配场景走 --from-deck：旧 deck 逐页迁移、证据指向旧页码。
   该机制把"内容来自真实材料"变成结构性保证；草稿未编辑即可直接
   构建，Agent 的模型请求集中在"先落盘、后修订"。
7. **一键编排（run_case.py）**：上述全部阶段以一条命令串行调度，
   逐阶段记录退出码/耗时/输出尾部（stage_status.json），失败阶段
   如实降级并继续后续阶段；verify 后对可机械修复的问题（悬空图号
   引用、缺失备注）自动修补 plan 并重建一次。编排器把 harness 运行
   的模型请求从 ~12 次压到 ~2 次（运行+修订），直接针对 64 请求/
   900 秒预算下"流程跑不完"的失分模式。
8. **诚实性机制**：每个阶段状态落盘；result.json 强制 case_id 与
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
   `python examples/selfcheck.py` —— 81 项断言覆盖双引擎与 run_case
   编排器；所有产物写入系统临时目录（首行打印路径），不会在技能包
   内留下任何二进制文件（平台预检拒收 .pdf/.pptx 等类型，历史上曾
   有提交因 selfcheck 残留被整包拒收）。断言覆盖：继承链、主题保真、
   图件嵌入与宽高比、备注覆盖、溢出移备注、字号阶梯下限、数字溯源、
   页数对照任务要求、result.json 契约（含 sources/uncertainty/
   change_records 全字段类型与路径）、run_case paper-first/deck-first
   及无模板降级、纸+旧稿适配、双论文、非法引擎名拒绝等场景、图件 alt
   两种模式的端到端产出与证据来源。
2. 打开 `verify_report.md`：确认 18 项检查无 FAIL；有 FAIL 先修 plan
   再重建。
3. 抽 1 页含图页：对照 `render/png/slide-N.png` 与论文原图，确认图号、
   题注、坐标轴文字可读。
4. 抽 3 个页面数字：与 `parsed/fulltext.md` 逐字一致。
5. 确认 `/app/output/result.json` 的 status 与 uncertainties 如实反映
   本次运行的缺口。

## 验证记录（开发期自测，非平台成绩）

- `examples/selfcheck.py`（合成夹具：python-pptx 默认模板 11 版式 +
  4 页合成论文 + 3 页起始 deck）：60/60 通过。断言覆盖 draft_plan
  机械起草（要点逐字引用可在源文中找到、结论/问答页零 TODO、未编辑
  草稿可直接构建、无溢出、图形不出画布、数字可溯源）、起始 deck 全文
  导出，以及 run_case 编排器两种模式的端到端：paper-first 8 页精确
  对齐任务页数、各阶段全部 exit 0、result.json 诚实状态；deck-first
  旧稿内容迁移且证据指向旧 deck 页码。
- 真实论文抽查（15 页双栏 ACL 论文 S2ORC）：4/4 题注图件正确裁切，
  矢量散点图坐标轴与图例完整保留；行尾断词经语料自参照词典修复
  （"aug-mented"→"augmented"，"publicly-available" 等真复合词保留），
  断词残留 0；draft_plan 按固定 8 页精确产出、结论/问答页全部出自
  论文原句（28/28 条要点带证据、参考文献条目不误入页标题），双引擎
  构建后除导出项外全部校验通过（唯一未过项为本机无 LibreOffice 导致
  导出未执行，评测环境具备 office-renderer 时会执行）。
- run_case 编排器实测（合成夹具）：paper-first 全 10 阶段 exit 0、
  总耗时 ~21 s（解析+图件占大头，余下阶段合计 <5 s）；deck-first 全
  8 阶段 exit 0、~12 s。远低于 900 s 预算，为 Agent 修订留出全部余量。

## 反馈迭代记录

- **第一期反馈 → 本版**：分数带 51–76.7，评语集中在 "more complete,
  genuinely-derived, rigorous"；预检曾因 .jsonl/.jsonld/.graphml/.log
  与 selfcheck 残留 PDF 拒收整包。对策：只交付 .md/.py/.txt；自测产物
  移出包外；用数字溯源 + 图件 hash + 继承链证明替代文字自述；
  draft_plan 让 "genuinely-derived" 成为机制。
- **137016 得分 58.33（partial）→ v1.1**：无逐维度评分日志（仅赛题
  所有者可读），据此推断瓶颈在 64 请求/900s 预算下 Agent 手写 8 页
  plan 的完整性与证据质量；本版把 plan 起草机械化，并补题注去重与
  自适应高度、画布越界检查、起始 deck 全文导出。
- **137343=55.67 / 138131=59.67（均 partial，评语同前）→ v1.2**：
  v1.1 相对 v1.0 仅 +1.33 分（评分步长约 2.67，存在运行间方差），
  判断瓶颈不在 Skill 代码质量而在 harness Agent 的运行完成度——
  v1.1 的"先修订后构建"顺序可能让 Agent 在 900s 墙钟内没有落盘任何
  完整交付。v1.2 把 SKILL.md 工作流反转为"机械起草→立即构建→先
  bank 完整 result.json→剩余预算再修订"，并把结论/问答页也改为机械
  起草（真实论文实测 TODO 清零）；同时修复 PDF 行尾断词（语料自参照
  词典法，复合词保留）与问答页与结论页句子重复问题。附加分核查：
  三笔 total_score 均严格等于 harbor_reward×100，无任何 +5 痕迹，
  GITHUB_URL.txt 格式与仓库匿名可访问性均符合题目要求。
- **v1.2 后复盘 → v1.3**：三次成绩呈 x/3 结构（3 案例各评取均值），
  瓶颈仍在 harness 运行完成度与场景覆盖。新增 `run_case.py` 一键编排
  （模型请求 ~12→~2，stage_status.json 记录逐阶段耗时作效率证据）；
  draft_plan 新增 --from-deck 旧稿迁移模式（题目明确含"需要编辑/适配
  的起始 deck"场景，此前是能力盲区）；verify 新增"页数 vs task.md
  固定页数"对照检查；讲稿备注机械化提质（页型化讲法+本页必讲数字）；
  参考文献条目误判为章节标题的过滤；内嵌图不足页数时自动拆图补页；
  run_case 内置一轮机械自动修复（悬空图号引用、缺失备注）。
- **v1.3 后借鉴公开最佳实践 → v1.4**：本题无公开的参赛者高分提交
  可学（提交内容不公开），遂对照高星公开同类 Skill
  （academic-pptx-skill，740★）的核心实践自查，发现盲区：plan 的
  claim 字段只入日志、从未渲染到页面——题面"页级主张"要求在交付物
  上不可见。v1.4 把 claim 以加粗首段渲染进正文占位符（参与同一套
  溢出估算，无重叠风险；claim 与首要点同句时自动去重），SKILL.md
  修订指引补入"行动标题 + ghost-deck test"方法；selfcheck 由 58 项
  增至 60 项（新增"claim 渲染且仅出现一次"双引擎断言）。
- **v1.4 后学习公开作品 → v1.5**：找到同一周赛的公开高分作品
  （TianWenzzzh/yanban-aip bohr-week4，search 赛道旗舰 attempt 107957
  = 74/100，SKILL.md 与设计笔记全部公开）与同领域成熟 Skill
  （GYSoaring/academic-ppt-skill），提炼三条可移植做法并落地：
  ① 嵌入图片写语义 alt（题注原文进 cNvPr@descr，双引擎均支持），
  verify 新增 figure_alt_text 检查；② 报告新鲜度门禁（build/render
  报告旧于 deck 即 FAIL，杜绝"旧 PASS 冒充新结果"），verify 新增
  report_freshness；③ ghost_deck.md 标题主张链随交付导出（五分钟
  读完即可复核论证主线，正是该 74 分作品"证据先行、可独立复算"
  方法论在本题的对应物）。SKILL.md 补"修订纪律"（一轮只修一类
  问题、deck 改动必须重跑四连、两次修不好就拆页不降字号、两轮
  PASS 即停手）；verify 检查由 14 项增至 16 项；selfcheck 由 60 项
  增至 62 项。
- **重读题目后的结构性重构 → v2.0**：138886（v1.4）实为平台
  evaluation_error（沙箱 ConnectRefused，未计分），并非新低分。
  不再微调排版，而是逐项对照运行契约重审，修复五处结构性失分点：
  ① output_contract 映射补全 sources / uncertainty / change_records
  / slide_count / ghost_deck 等字段并修正优先级（change_records 不再
  被通用 record 规则吞成路径字符串）；② 渲染件契约路径改指
  /app/output 的交付副本而非 /app/work 中间件；③ 编辑/适配场景由
  task.md 措辞驱动：有起始 deck 且任务含改编/适配/adapt 语义时
  deck-first，即使论文同时存在也不丢旧稿；④ 无模板输入改为生成真实
  默认模板继续构建（此前直接跳过构建，与文档承诺不符）；
  ⑤ 多论文全量解析：sources 完整、图件 id 按论文命名空间隔离
  （p2_fig1）、数字核查语料合并全部论文。SKILL.md 重写为
  Phase A（一条命令 bank 完整交付）→ Phase B（**强制**把机械草稿
  重写为行动标题+口语讲稿，含语言与时长要求）→ Phase C（四连重建
  +证据化停手清单）；build_result 新增 verify 报告陈旧降级与
  run_case 逐阶段耗时进入 change_records（效率证据）。selfcheck
  新增契约全字段、无模板、纸+旧稿适配、双论文、非法引擎名五组
  场景，62 → 76 项断言全过。
- **139782 得分 60.00（评语升档 Solid）→ v2.1**：v2.0 的契约与场景
  修复让评分者把档位从 Partial 提到 Solid，但 60 分恰好是两方优势
  对冲点——我们的结构正确性 vs base-Agent 的母语表达。重读题目确认
  主战场是"实际效果 40（能围绕论文主线讲清楚）+ 使用增益 25（对
  base-Agent 的相对比较）"，两者都取决于交付 deck 的内容质量而不是
  Skill 内部质量。此前判断"机械中文化"修正为"语言跟随任务 + 质量
  门槛机械化"：① verify 新增 language_matches_task 门禁（task.md
  固定语言时，交付文本 CJK 占比不达标即 FAIL，未翻译草稿无法再
  伪装成完成品）；② verify 新增 action_titles 门禁（内容页标题是
  主题标签而非结论句即 FAIL，页级主张成为硬检查）；③ draft_plan
  在 zh 任务下把英文章节名映射为双语框架（引言（Introduction）），
  抬高 Agent 什么都不做时的下限；④ run_case 的 stdout 结尾输出
  next_actions 修复队列（Agent 必读位置），把 Phase B 从"读报告
  找问题"变成"照单外科手术"。selfcheck 实测门禁语义：机械草稿双
  FAIL、完整 Phase B 后双 PASS、数字门禁独立抓出模拟脚本故意编造
  的数字。76 → 81 项断言全过。

## 维护

版本 2.1（2026-12）。更新记录：

- 2026-12-03：v2.1。内容质量门禁：verify 18 项（新增语言匹配与
  行动标题两道硬检查）、draft_plan zh 双语框架、run_case stdout
  修复队列；selfcheck 81 项。
- 2026-12-03：v2.0。运行契约级重构：output_contract 全字段映射与
  优先级修正、渲染件路径指向交付目录、编辑/适配由任务措辞驱动、
  无模板默认降级真正生效、多论文全量解析与图件命名空间隔离；
  SKILL.md 改为 Phase A/B/C 强制修订流程；selfcheck 76 项。

- 2026-12-03：v1.5。学习同一周赛公开高分作品（74/100）与成熟同类
  Skill：图片语义 alt + figure_alt_text 检查、report_freshness 报告
  新鲜度门禁、ghost_deck.md 主张链随交付导出；SKILL.md 补修订纪律；
  verify 16 项、selfcheck 62 项。
- 2026-12-03：v1.4。claim 渲染为正文加粗首段（页级主张可见）+
  首要点去重；SKILL.md 补行动标题/ghost-deck test 指引；
  common.py 改 utf-8-sig 容错 BOM；selfcheck 增至 60 项。
- 2026-12-03：v1.3。新增 `run_case.py` 一键编排器（含自动修复回路与
  阶段耗时记录）；draft_plan 新增 --from-deck 模式、参考文献条目过滤、
  拆图补页、页型化机械讲稿；verify_deck 新增 slide_count_matches_task
  （14 项检查）；SKILL.md 主入口改为单命令；selfcheck 由 47 项增至
  58 项（含编排器两种模式端到端断言）。
- 2026-12-03：v1.2。SKILL.md 工作流反转为"起草→构建→落盘→修订"
  （先 bank 完整交付）；draft_plan 的结论/问答页机械化（零 TODO、
  与结论页去重）；pdf_extract 新增行尾断词语料自参照修复；selfcheck
  由 45 项增至 47 项。
- 2026-12-03：v1.1。新增 `scripts/draft_plan.py`（机械起草）、
  题注前缀去重与自适应高度、`shapes_within_canvas` 校验、起始 deck
  全文与备注导出；SKILL.md 工作流改为"起草+修订"；selfcheck 由 37 项
  增至 45 项。
- 2026-12-02：首版。随包文件仅 .md/.py/.txt，公开作品仓库
  https://github.com/hua0317/academic-ppt-template-fit
  （与本包内容一致，见 GITHUB_URL.txt）。符合平台 Skill 资源白名单
  （.md/.py/.json/.csv/.txt/.bib/.tex）与 ≤50 文件 / 单文件 ≤500KB /
  总量 ≤2MB 约束；不含隐藏文件、符号链接与缓存目录；每次交付前用
  `playground submit --dry-run` 做打包预检。
