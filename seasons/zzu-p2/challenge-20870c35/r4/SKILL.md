---
name: evidence-led-talk
description: Organize existing papers or research materials into editable academic presentations whose page order, evidence depth, notes, and Q&A are adapted to a specified audience, time limit, slide count, and template. Use for group meetings, defenses, review talks, or requests to derive short and long versions from the same material while preserving page-level source mappings, core numerical evidence, conclusion limits, exact note-time fields, and optional measured rehearsal timings. It also supports an in-progress talk when a host cuts the remaining time at a named slide: recover by reusing existing pages, notes, and backup pages without silently dropping core evidence or limits. Do not use for a summary without a presentation, manuscript writing, peer review, de novo experiments, or creating new scientific figure data.
---

# Evidence-led academic presentations

把已有科研材料组织成可讲、可编辑、可复核的页面，不按论文目录逐节搬运。本 Skill 的关键产物是**同一证据账本驱动的听众版本、精确到秒的页级计划，以及从计划到实际 PPTX/渲染件的核验链**。

## 1. 输入、优先级与工作位置

平台运行时先读取实际 `/input/case.json`、`/input/task.md` 及全部论文、数据、模板和起始演示文件；其他环境使用用户给定路径。不得根据文件名或领域标签猜科学内容。约束冲突按以下顺序处理：

1. 原任务显式要求；
2. `case.json` 中的听众、总时长、页数、输出契约、模板与起始 deck 要求；
3. 模板自身的母版、版式和字体规范；
4. 本 Skill 的默认组织规则。

在 `/app/work` 解析和中间编辑，最终文件放 `/app/output`。先保存可复核的 `presentation_plan.json`，再生成 deck，确保超时仍有诚实的部分结果。不得覆盖唯一原件。

## 2. 每个案例必须交付

- 每个要求的听众/时长版本一份可编辑 `.pptx`，主讲页数严格符合要求；备用页若获允许，单独标识且不计时。
- `presentation_plan.json`、每版 `*.evidence_map.json` 与 `*.qa.md`；页级主张、图表、讲稿、来源、时长和压缩取舍保持一致。
- 每版由实际 deck 导出的 PDF 和逐页 PNG，附 `render_record.json`。另行绘制的示意图不能冒充 deck 渲染。
- `result.json`：含原任务 `output_contract` 的**全部字段和 `case_id`**，并明确主结果、产物路径、来源、状态、不确定性与修改记录。先检查契约结构再映射字段，不以本 Skill 的字段替代原字段。
- `complete` 仅用于计划、PPTX、备注、来源映射和真实渲染均通过检查的情况；材料缺失、无法判断、工具失败分别记录，必要时交付 `partial` 或 `failed`，不得伪造数据或软件状态。

## 3. 建立证据账本，再组织页面

逐条记录研究问题、方法、主要/次要结果、源结论和限制。每条至少含：

- 稳定 `id`、`kind`、实际 `source_file` 与页码/章节/图表等 `locator`；
- 可回查的原文 `source_excerpt`、页级可支持的 `claim`；
- 数字、单位、样本量、比较对象、区间或不确定性，以及结论适用范围；
- `core: true/false`。核心集合至少覆盖研究问题、关键方法、主要结果和限制；源结论存在时也纳入。

PDF 必须读取实际文件并核对页码；文本来源可用校验器检查 `source_excerpt` 是否逐字存在。图和表同时记录图号/表号、面板、坐标轴、组别、误差含义及 caption。图片仅能裁剪排版，不得改变数据、显著性、比例或结论。推断与源文结果分开写，推断不得伪装成原文结论。

## 4. 先确定听众决策，再排叙事

每版明确 `audience.profile`、`prior_knowledge`、`decision` 和 `concerns`，把听众差异落实到页序、术语解释、方法深度和备用页，不只改封面：

- **组会/合作者**：优先方法可复现性、进度、异常与风险；保留必要操作细节，质疑集中在对照、可行性和下一步。
- **答辩**：优先问题—创新—证据链—边界；解释方法选择及替代方案，避免把相关性讲成因果。
- **评审/专家**：尽早给主要结论及其证据强度，突出比较、稳健性、偏倚与外推边界；背景只保留理解证据所需部分。
- **跨学科或非专业听众**：先定义问题和术语，解释图中坐标、单位和比较方向，再讲方法；不能用删去限制来换取通俗性。

内容页只保留一个可回答“所以怎样”的 `claim`。标题可以是该主张本身；正文、图和备注共同支撑它。若一页需要两个互不依赖的主张，拆页或明确主次，不能堆砌 Results。

## 5. 核心证据与长短版压缩

同一材料生成短版和长版时，共用同一证据账本与核心集合。每版主讲页必须保留：

1. 研究问题及比较对象；
2. 足以解释结果来源的关键方法；
3. 主要结果的原始数字、单位、样本量/不确定性和对照；
4. 与证据强度一致的结论；
5. 至少一项实质限制或外推边界，出现在主讲的结论页而非仅备注或备用页。

短版优先合并背景、压缩操作步骤、将次要结果移至允许的备用页；不得通过删掉样本量、对照、负向结果或限制来“节省时间”。长版增加机制、方法选择、次要结果和问答证据，不简单放大字号或重复摘要。每个被压缩的非核心证据记录 `condense`、`backup` 或 `omit` 及听众/时长理由；核心证据不得 `backup` 或 `omit`。结论强度不得随版本变短而升高。

为防止“证据 ID 还在、条件却丢了”，核心 `primary_result` 和 `limitation` 必须在账本中声明 `page_tokens`：从原文摘录或 qualifiers 逐字复制的数字、单位、区间、样本量或限制短语。每个版本引用该证据的主讲页面合起来必须包含全部 token；长版相对短版还必须至少增加一条主讲证据记录。

## 6. 页级计时与问答闭环

统一用整数秒。若总时长含问答和缓冲，严格满足：

`sum(主讲页 seconds) + qa_seconds + buffer_seconds = total_seconds`

若任务另述计时口径，在 `time_basis` 明确写出并仍使等式成立。主讲页每页 `seconds > 0`，备用页为 0 且不计入 `slide_count`。先给主要证据和结论分配时间，再给标题与背景；不能出现内容塞满而备注只能几秒读完的页面。备注补充解释、过渡和限制，不逐字重复页面。`[Time]` 是带标签的精确字段：主讲页必须与该页整数秒完全一致，备用页必须为 `backup`；不能用全文子串搜索代替字段核对（例如 `30 s` 不能命中 `130 s`）。

每版至少准备方法、数据/对照、限制三类追问。答案列明 `answer_points`、证据 ID、可打开的备用页和口径边界；无法用源材料回答时写“材料不足，不能判断”，不得补造机制或统计结果。

### 进行中突减时长：从同一断点恢复

若主持人讲到指定页后突然减少时间，先记录 `source_version_id`、**含该页的断点**、削减秒数和实际切换耗时；断点前已经讲完的页面不能回改。使用 `recover-plan` 从断点后的既有主讲页中选择整页路线：页面顺序、正文、`speaker_notes`、证据 ID 与备用页保持不变，只允许省略断点后的整页。恢复后仍须满足全部核心证据与 `page_tokens`、至少一个结论页，以及结论页上的核心限制；结论强度不得提高。未被使用的剩余秒数明确加入 `buffer_seconds`，不把未讲内容写成已讲。

该命令不根据字符数假设“加速后能讲完”，也不自动改写科学内容。没有合法整页路线时返回 `RECOVERY_NO_ROUTE`；此时必须报告不可行，或由讲者明确批准另一次内容编辑，不能把新的备注秒数当作实际压缩。切换耗时（例如实际演示软件中的跳页）单独记录为 `switch_seconds`，不计入语音朗读时长，也不被隐藏到削减秒数中。恢复版仍要重新生成可编辑 deck、检查备注和真实渲染，并用同一语速的实测记录验收；TTS 只能标为 rehearsal proxy，不能冒充真人或听众。

## 7. 写计划并运行确定性预检

读取 [references/plan-schema.md](references/plan-schema.md)，生成 `presentation_plan.json`。解析路径均相对实际 Skill 目录，不依赖当前工作目录。平台安装位置通常为 `/skills/weekly-skill`：

```bash
python /skills/weekly-skill/scripts/talk_guard.py check-plan \
  --plan /app/work/presentation_plan.json \
  --report /app/output/plan_validation.json --strict
python /skills/weekly-skill/scripts/talk_guard.py export \
  --plan /app/work/presentation_plan.json \
  --outdir /app/output
```

有实测试讲记录时，再把逐页秒数交给 `check-rehearsal`；它检查页级和总时长是否超预算，不把字符数估算当作试讲：

```bash
python /skills/weekly-skill/scripts/talk_guard.py check-rehearsal \
  --plan /app/work/presentation_plan.json --version VERSION_ID \
  --timings /app/work/VERSION_ID.rehearsal.json \
  --report /app/output/VERSION_ID.rehearsal_check.json
```

发生临时削减时，从原计划生成一个独立恢复计划（`--at` 包含断点页；`--switch-seconds` 只记录单独测得的跳页时间）：

```bash
python /skills/weekly-skill/scripts/talk_guard.py recover-plan \
  --plan /app/work/presentation_plan.json --version VERSION_ID \
  --at SLIDE_ID --cut-seconds 120 --switch-seconds MEASURED_SWITCH_SECONDS \
  --out /app/work/recovered_plan.json \
  --report /app/output/recovery_report.json
```

然后对 `recovered_plan.json` 中的 `VERSION_ID-cut-120` 运行 `check-plan`、生成恢复 deck，并重复 `check-deck`、`render` 和 `check-rehearsal`。恢复计划的 `recovery` 字段记录选中/省略页、剩余预算、备用页和备注复用情况。

修复所有 error 与可执行的 warning。校验器只证明结构、文本摘录、计时和保留规则，不证明科学正确；Agent 仍须逐条回查原文、图和表。

## 8. 按实际母版生成可编辑 deck 与备注

先打开模板/起始 deck，检查既有页、母版、版式、占位符、尺寸、字体、页脚和必须保留的元素。要求改编起始 deck 时在其副本上操作；没有指定模板时才使用默认主题。固定页数与核心内容冲突时合并相关页面，不删除核心证据；仍不可行则报告具体冲突。

标题、主张、数字和限制必须是可编辑文本；表格/示意图优先使用原生对象。禁止把整页渲染成一张图片来伪装可编辑 PPTX。来源图使用实际提取资产并标注定位，分辨率不足时保留原图并记录，不虚构高清化。每页短来源标识与完整 `evidence_map.json` 对应。

每页备注采用以下可机检结构，`[Talk]` 为讲解而非页面复述，`[Transition]` 与下一页或问答衔接：

```text
[Time] 45 s
[Claim] 与本页完全一致的 claim
[Talk] speaker_notes
[Transition] transition
[Sources] E1 | 实际文件 | 页/章节/图表；E2 | …
```

备用页使用 `[Time] backup`。生成后用实际 deck 检查文本、备注、页序和来源：

```bash
python /skills/weekly-skill/scripts/talk_guard.py check-deck \
  --plan /app/work/presentation_plan.json --version VERSION_ID \
  --deck /app/output/VERSION_ID.pptx \
  --report /app/output/VERSION_ID.deck_check.json
```

## 9. 真实导出、逐页目视检查与定稿

优先使用环境提供的 Office renderer；Linux 可用 LibreOffice + `pdftoppm`，Windows 可使用装有 pywin32 的 Python 调用本机 PowerPoint 或兼容的 WPS 演示。每次从实际 PPTX 新导出 PDF 和逐页 PNG。

```bash
python /skills/weekly-skill/scripts/talk_guard.py render \
  --deck /app/output/VERSION_ID.pptx \
  --outdir /app/output/VERSION_ID-render \
  --expected-slides EXPECTED_TOTAL_INCLUDING_BACKUPS --backend auto
```

逐页查看 PNG，检查裁切、重叠、字体替换、模板配色、公式/符号、图例、坐标、对比度和来源行；对照 PDF 页数与 deck 页数。修改计划或生成源后重新导出并复核，不能只修预览图。记录渲染器、命令、字体/模板、文件哈希和每轮修改。

若缺字体，选模板允许的替代并记录；若模板与内容冲突，先调整布局而非缩小到不可读；若导出失败，保留 PPTX、计划和真实错误，状态标为 `partial`，不得用其他图片冒充渲染。最后在 `result.json` 中列全部产物、验证报告、未决限制与修改记录，并再次核对原 `output_contract`。

## 10. 独立最小示例

[examples/synthetic-two-version/example.md](examples/synthetic-two-version/example.md) 给出明确标注的合成材料、同一来源的 5 分钟评审版与 15 分钟组会版、调用命令和示意输出。它不是正式案例结果，也不证明现实干预有效。附近非触发示例：用户只要“把这篇论文概括为 300 字”时，不调用本 Skill。
