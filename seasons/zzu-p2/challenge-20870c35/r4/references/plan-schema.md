# `evidence-led-talk-plan/v1` 字段约定

计划是中间事实源，不是预先写好的正式案例答案。完整可运行输入见 `examples/synthetic-two-version/plan.json`。

## 顶层

```json
{
  "schema_version": "evidence-led-talk-plan/v1",
  "case_id": "原案例标识",
  "evidence": [],
  "versions": [],
  "uncertainties": [],
  "change_records": []
}
```

`change_records` 至少记录证据取舍、模板适配和渲染修正；每项写明 `stage`、`change`、`reason`。没有不确定性时使用空数组，不写“无”来掩盖尚未检查的项目。

## Evidence

```json
{
  "id": "E-P",
  "kind": "primary_result",
  "source_file": "paper.pdf",
  "locator": "p. 6, Fig. 2b",
  "source_excerpt": "原文 caption 或句子",
  "claim": "页面允许表达的、保留适用范围的结论",
  "qualifiers": "n、对照、区间、条件或明确 none",
  "core": true,
  "page_tokens": ["20.0 分钟", "95% CI, −0.2 to 1.6 kg", "n = 12"]
}
```

`kind` 常用值：`question`、`method`、`primary_result`、`secondary_result`、`limitation`、`conclusion`、`context`、`other`。`source_file` 相对计划文件或给绝对路径。文本来源的 `source_excerpt` 必须经空白归一化后逐字出现；PDF/图像由 Agent 对照原页核验。核心证据至少包含 `question`、`method`、`primary_result`、`limitation`。

`page_tokens` 是从 `source_excerpt` 或 `qualifiers` 逐字复制的页面保留串，用于防止短版只保留证据 ID 而丢掉数字、单位、区间或限制。核心 `primary_result` 与 `limitation` 必须至少声明一个 token；每个版本中，引用该核心证据的主讲页面合起来必须实际包含全部 token。token 不是新的科学断言，不得用页面文案另造来源数字。

## Version

```json
{
  "version_id": "short-review",
  "audience": {
    "profile": "评审专家",
    "prior_knowledge": "已具备的知识",
    "decision": "听完后需要形成的判断",
    "concerns": ["证据强度", "外推边界"]
  },
  "total_seconds": 300,
  "qa_seconds": 60,
  "buffer_seconds": 0,
  "time_basis": "5 分钟总额含 60 秒问答",
  "slide_count": 4,
  "compression_of": "long-group",
  "compression_changes": [
    {"evidence_id": "E-S", "action": "backup", "reason": "次要结果用于答问，主时间保留主要效应及限制"}
  ],
  "slides": [],
  "backup_slides": [],
  "qa": []
}
```

基准长版省略 `compression_of` 并使用空 `compression_changes`。`slide_count` 只计 `slides`。每版的全部核心证据必须出现在主讲的 `slides`，不能只存在于备注、账本或备用页。若声明 `compression_of`，长版主讲证据集合必须至少比短版多一条记录；增加的应是可定位的证据（方法、次要结果、亚组或限制），不是把短版句子重复说更久。

## Slide

```json
{
  "id": "S3",
  "kind": "result",
  "title": "可编辑页标题",
  "claim": "本页唯一、逐字出现在页面上的主张",
  "audience_purpose": "该页服务当前听众决策的作用",
  "evidence_ids": ["E-P", "E-L"],
  "on_slide_text": ["可编辑页标题", "本页唯一、逐字出现在页面上的主张", "20.0 分钟", "15.0 分钟"],
  "visual": {
    "kind": "native_table",
    "evidence_ids": ["E-P"],
    "rows": [["A", "20.0 分钟"], ["B", "15.0 分钟"]]
  },
  "speaker_notes": "解释比较、读图顺序和不能推出的结论",
  "transition": "下一页因此转向结论边界",
  "seconds": 100,
  "layout": "实际母版中的版式名称"
}
```

`kind` 常用值：`title`、`background`、`method`、`result`、`conclusion`、`other`、`backup`。`on_slide_text` 列出需要在实际 PPTX 中逐字匹配的标题、主张、数字和限制，必须包含 `claim`。`visual.kind` 可为 `none`、`source_figure`、`native_table`、`editable_chart`、`equation`、`text`；`source_figure` 还需真实存在的 `asset_path`，`native_table` 需 `rows`。视觉证据 ID 必须同时列入本页 `evidence_ids`。

结论页 `kind` 必须为 `conclusion`，并同时引用核心限制以及核心主要结果或源结论。备注中写入 `[Time]`、`[Claim]`、`[Talk]`、`[Transition]`、`[Sources]`，以便 `check-deck` 验证。

## Q&A

```json
{
  "category": "limitation",
  "question": "能否推广到真实场景？",
  "answer_points": ["只能据源材料回答的范围"],
  "evidence_ids": ["E-L", "E-C"],
  "backup_slide_ids": [],
  "boundary": "材料未提供外部验证，不能判断真实场景有效性"
}
```

每版至少覆盖 `method`、`data`、`limitation`。`backup_slide_ids` 只能引用已声明备用页；没有时使用空数组。`limitation`、`interpretation`、`generalization` 必须填写 `boundary`。

## 有时间记录的试讲（可选但推荐）

`check-rehearsal` 接受逐页实测记录，不把字符数换算成“已试讲”。记录可由人工秒表或实际语音朗读生成；机器语音只能标为 rehearsal proxy，不能冒充人类听众或人工试讲。格式如下：

```json
{
  "schema_version": "evidence-led-talk-rehearsal/v1",
  "version_id": "short-review",
  "method": "human stopwatch 或实际 TTS 朗读及音频时长",
  "slides": [{"slide_id": "S1", "measured_seconds": 14.2}],
  "total_measured_seconds": 238.4
}
```

每个主讲页必须有一条正的有限秒数，总测量值必须等于逐页之和；任一页实测超过该页 `seconds`，或总实测超过 `sum(seconds) + qa_seconds + buffer_seconds`，返回非零并给出 `REHEARSAL_*` 错误。实测低于预算可以留下停顿和换页余量，但不能借此删去核心 token。

```bash
python scripts/talk_guard.py check-rehearsal \
  --plan /app/work/presentation_plan.json --version VERSION_ID \
  --timings /app/work/VERSION_ID.rehearsal.json \
  --report /app/output/VERSION_ID.rehearsal_check.json
```

## 进行中恢复计划

`recover-plan` 读取原计划、原 `version_id`、包含断点的 `--at` 和正整数 `--cut-seconds`，生成仅含恢复版本的新计划。断点前的页面固定；断点后仅允许整页保留或省略，不改动正文、`speaker_notes`、`transition`、证据 ID 或备用页。恢复版本增加：

```json
{
  "recovery_of": "原版本 ID",
  "recovery": {
    "breakpoint_slide_id": "S3",
    "breakpoint_inclusive": true,
    "cut_seconds": 120,
    "selected_suffix_slide_ids": ["S5"],
    "omitted_suffix_slide_ids": ["S4"],
    "unused_seconds_assigned_to_buffer": 0,
    "switch_seconds": 0.08,
    "notes_and_page_text_reused_verbatim": true,
    "available_backup_slide_ids": ["B1"]
  }
}
```

恢复版的 `total_seconds` 为原总额减去 `cut_seconds`；若整页路线留下未用时间，差额明确加到 `buffer_seconds`。算法检查全部核心证据及核心 `page_tokens`，要求结论页和结论页上的核心限制仍存在。没有满足条件的路线时返回 `RECOVERY_NO_ROUTE`，不输出一个表面合法但科学内容缺失的版本。`switch_seconds` 是单独测得的跳页/切换耗时，不改变 TTS 或真人朗读的页时长；结束到结束的时间应另加该值。`recovery_computation_ms` 只是程序计算耗时，不能冒充讲者反应时间。

## 工具边界与依赖

- `talk_guard.py`：Python 3.9+。`check-plan`、`export`、`check-deck`、`check-rehearsal`、`recover-plan` 不需要第三方包。
- `render --backend soffice`：需要 LibreOffice/soffice 与 `pdftoppm`；可用 `SOFFICE` 环境变量指定可执行文件。
- `render --backend powerpoint`：Windows + 实现 `PowerPoint.Application` COM 接口的演示软件（例如 Microsoft PowerPoint 或 WPS 演示），需要在当前 Python 环境中提供 pywin32。脚本以只读方式打开实际演示稿，经 COM 导出 PDF 和逐页 PNG，并在 `render_record.json` 的 `office` 字段记录应用名称、版本与页数。
- PPTX 生成由 Agent 使用运行环境已有的演示库或 Office Open XML 完成；这些工具不随校验器自动安装。缺少生成或渲染工具时如实交付部分结果。
- 所有命令返回非零即需调查；`scientific_content_certified: false` 是固定边界，表示机械检查不能替代科学复核。

本 Skill 不捆绑二进制，也不自动安装依赖。Python、LibreOffice、`pdftoppm` 或兼容 COM 的演示软件应来自用户机器或评测环境已声明的资源；可执行文件通过 `PATH`、`SOFFICE` 或 Windows 注册的 Office COM 接口定位。交付时记录实际版本与渲染器，不能在未核验时声称采用某一厂商或版本。若环境允许另行安装，使用相应工具的官方发行渠道并记录版本；缺少权限或依赖时保留部分产物和错误。
