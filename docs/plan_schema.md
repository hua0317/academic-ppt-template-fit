# slide_plan.json 架构与版式策略

`slide_plan.json` 是 agent 与构建器之间的唯一接口：agent 负责内容与证据，
构建器负责确定性的版式与模板继承。本文件是双方都必须遵守的契约。

实践中不必手写：`scripts/run_case.py` 一条命令即调用
`scripts/draft_plan.py` 从 structure.json 与 blocks.jsonl 生成草稿
——要点、结论页与问答页均为逐字原句 + page/block_id/quote 证据
（结论/讨论/局限类章节自动馈入，问答取带 limitation 标记的原句并与
结论页去重），槽位按固定页数分配，未挂载的图自动成图页，图不够时
内嵌图自动拆成独立图页补满固定页数。无论文的编辑/适配任务自动走
`--from-deck`：以起始 deck 的逐页文字为内容源，证据指向旧 deck 页码。
任务含改编/适配/adapt 等编辑语义且存在起始 deck 时，即使论文同时提供
也走此模式；无论文时自动启用。多篇论文用重复 `--parsed DIR` 传入，
第一篇决定封面标题，其余论文的 block_id 加 `sN:` 前缀、证据带
`source` 文件名；图件 id 由编排器按论文加 `pN_` 前缀避免冲突。

**语言框架**：task.md 固定中文汇报（language_hint=zh）时，draft 把
常见英文章节名映射为双语标题（Introduction → 引言（Introduction），
Methods → 方法（…），覆盖约 20 个学术标准章节名），封面/提纲/结论/
问答页本为中英双语，讲稿备注本就为中文——未修订草稿也带着中文
框架。但 verify 的 language_matches_task 门禁（CJK 占比阈值）仍要求
Phase B 把标题/claim/要点真正翻译成任务语言；action_titles 门禁要求
内容页标题是结论句而非主题标签。两道门禁的设计意图正是"机械草稿
必然 FAIL、认真改写才能 PASS"。
草稿不修订即可直接构建；agent 就地修订提升表达，最终交付不允许残留
TODO（仅当论文确实没有结论段时草稿才会标出 TODO，此时必须从正文
补齐）。

## 顶层字段

```json
{
  "case_id": "与 case.json 一致",
  "language": "zh | en",
  "audience": "组会 | 答辩 | 评审 | …（来自 task.md）",
  "duration_minutes": 10,
  "slide_count": 8,                      // 可选；与 task.md 固定页数一致
  "replace_existing": true,              // 起始 deck 的页面是否清空重建
  "add_page_numbers": true,              // 版式无 sldNum 占位符时加页码字段
  "slides": [ ... ]
}
```

## 每页字段

```json
{
  "n": 4,                                 // 页序号，从 1 开始连续
  "layout": "Two Content",                // template_map.md 中的版式名或索引
  "page_type": "cover | outline | section | content | figure | table |
                conclusion | qa | backup",
  "title": "结果：准确率全面领先",            // 控制在两行以内
  "claim": "本页唯一主张，一句话",
  "bullets": [
    {"text": "采样率 0.25：CovDec 91.4% vs 贪心 80.1%",
     "level": 1,                          // 1 或 2（两级封顶）
     "evidence": [{"page": 3, "block_id": "p3-b012",
                   "quote": "91.4"}]}     // 事实/数字必填；quote 逐字
  ],
  "figure": {"fig_id": "fig2",            // 必须存在于 figure_map.json
             "label": "Figure 2",         // 沿用源论文编号，不改号
             "caption": "不同采样率下的恢复准确率",
             "max_height_in": 4.6},
  "notes": "讲稿：先指左下交点……预期追问：为什么 0.30 以下差距拉大？",
  "uncertainty": "可选：本页的不确定说明"
}
```

## 内容规则（结果正确性的来源）

1. 一页一个主张（`claim`）；bullets 只写支撑该主张的证据，每页正文要点
   建议 ≤6 条、每条 ≤2 行。
2. 数字、百分比、年份逐字摘自 `fulltext.md`；verify_deck 会把页面上每个
   多位数/小数/年份与源文本比对，对不上即列入
   `numeric_fact_spotcheck`。
3. 图号与源论文一致（源是 Figure 2 就不改成图 2）；引用先于出现
   （正文提到“见 Figure 2”的页不应晚于图页）。
4. 每页必须写 `notes`：讲解顺序、强调点、预期追问；溢出的要点由构建器
   自动追加到备注并标记。
5. 页数、语言、听众、时长以 task.md / case.json 为准；`slide_count`
   与 slides 长度不一致时构建器会警告。

## 版式策略（构建器的确定性规则）

版心：左右边距 0.6 in，内容区从标题占位符下沿 +0.15 in 开始，底部留
0.5 in。模板占位符几何以 template_map.json 为准（版式缺几何数据时回退
母版同型占位符）。

- **标题**：title/ctrTitle 占位符；超过两行时按 32→28→24→20 pt 阶梯
  下调，仍超两行保持 20 pt 并记 warning（不无限压缩）。**页级主张
  （claim）**：正文页/图页/结论页的 claim 以加粗首段渲染在正文
  占位符内，参与同一套溢出估算（因此绝不与其他元素重叠）；claim 与
  首条要点同句时（机械草稿默认 claim=首要点截断）该要点自动去重。
  封面/提纲页不渲染 claim。
- **正文**：第一个 body/obj 占位符；布局无正文占位符时在内容区放替代
  文本框并记录 substitution。字号阶梯 20→18→16→14→12 pt，取第一个
  估算可容纳的档位（估算模型见 fit_util.py：CJK 1.0 em、ASCII
  0.52 em、行高 1.25×、安全系数 1.10）；12 pt 仍溢出 → 尾部要点移入
  备注，记录 moved_to_notes，**绝不使用 12 pt 以下的正文**。
- **图片**：优先级 ① pic 占位符 → ② 双内容版式的第二内容占位符区域 →
  ③ 单内容区纵向切分（上文 48% / 下图 46%+题注带）→ ④ 无正文时内容区
  居中。图片按像素宽高比等比缩放进目标框（fit，不裁切、不拉伸），
  下方加 10 pt 题注 + 来源（文件/页码）。题注自带 "Figure N:"/"图N："
  前缀时先去重再拼接；题注框高度按估算行数自适应（与校验器同一模型，
  两到三轮迭代收敛），图片带高不小于 1 in，题注带不越过画布下沿，
  两个下限冲突时记入 substitutions 供人工取舍。图片同时写入语义 alt
  文本（`cNvPr@descr` = 题注原文，无题注时合成 "Figure N from the
  source paper"），供读屏与审阅者识别图意；verify 的 figure_alt_text
  检查缺 alt 的嵌入图。
- **页码**：版式无 sldNum 占位符时，每页右下加 slidenum 字段（12 pt，
  右对齐），整册一致。
- **字体与颜色**：一律继承主题（不设置字体名、不设置颜色）；强调用
  加粗，不用自定义颜色。
- **批量一致性**：同册只允许阶梯内的字号档；verify 的
  batch_consistency 汇总标题几何与显式字号分布。

## 证据映射

build_deck 把每页的 evidence、figure 来源、moved_to_notes 汇总进
build_log.json；build_result 生成最终 `evidence_map.json`
（页 → 论断/图 → 源文件、页码、block_id、逐字 quote）。封面、提纲等
无事实主张的页面 evidence 为空属正常，映射规则写在文件头部。
