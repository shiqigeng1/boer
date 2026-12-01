# 核验印刷原值、运算与附件

命令中的 `I` 是选定文献的实际 `document.json`，`S` 是 Skill 目录。下面的字段和数字均为接口示意，使用时按当前案例替换。

原表数据先确认“样本／行名 × 比较条件 × 父指标 × 方法子列”，再填写数值。比较组使用不同设备、语料、分母、评价集或重复次数时，在解释中写明差异。误差列是标准差、标准误或区间，要从原表标题、脚注或方法核对。

```json
[
  {
    "field": "/measurements/0/value",
    "document_id": "paper",
    "table": "1",
    "row": "研究对象的印刷名称",
    "columns": ["完整父指标", "实际方法"],
    "where": ["条件列=实际值"],
    "component": "estimate"
  },
  {
    "field": "/difference",
    "operation": "difference",
    "left": {"document_id":"paper","table":"1","row":"条件 B","columns":["时间"]},
    "right": {"document_id":"paper","table":"1","row":"条件 A","columns":["时间"]},
    "decimals": 2
  }
]
```

`component` 仅用于一个格内印有“估计值 ± 不确定性”的情形，可选 `estimate` 或 `uncertainty`。普通印刷值省略此键。数值与字面符号应按资料分别保存；当原文为 `NA`、横线、星号或白格时，核实作者所定义的含义。`difference` 计算 left − right，`ratio` 计算 left / right，`relative_change_pct` 计算 (left − right) / right × 100；这些操作不计算误差传播。单位换算需在答案中单列原值、单位、因子和结果。

判断某个配置在一张表里未列出，先查看整张表。只有表身份、页段、条件列完整且 `all_body_rows_listed=true`，才能把相同条件下实际出现的行名逐一填入结果。核验示意：

```json
[
  {"field":"/observed_rows","operation":"row_labels","table":"1","document_id":"paper","label_column":1,"contains":"同一设备"},
  {"field":"/unreported_value","operation":"missing_row","table":"1","document_id":"paper","label_column":1,"contains":"同一设备","target_label":"所问完整配置","observed_field":"/observed_rows"}
]
```

重复行名若按跨列分区标题区分，在 `find_evidence.py` 中加 `--row-group '组名'`，对应的 claim 或计算操作数中加 `"row_group":"组名"`。同一行在该组中确有其格却留白时，可用 `"operation":"empty_cell"` 指向它，并在答案目标字段填 `null`；请保留空格的页框以及所属表头、行和分组。行根本未列出时才使用上例的 `missing_row`。这两种核验的范围均限于选定表，正文、附录或另一张表可能另有报告。若要求确认整篇论文，需检索作者使用的别名、查阅方法、结果和相关附录，写出实际检查范围。

逐字摘录可从 `--rank` 或 `--passages` 输出中选取 JSONL 记录，并在发布时传 `--quotes "$W/selected.jsonl"`。来源是不同论文时，分别提供文档 ID 和 `--document`。原文相冲突，保留两条引文及各自限定。译文和解释与引文分字段保存；程序核查的是原文行、页与坐标，执行案例的 Agent 需要核对翻译含义。页框、行序、原格或计算不一致时，修正工作区草稿后重新发布；已有结果在校验失败时保留。

需要实际文件时，先生成文件并打开检查，再按案例在结果中写相对于输出目录的路径。在 publish 中重复 `--artifact /字段名` 可逐项核对文件及格式。Office 成品和由成品渲染的 PDF/PNG 预览分别检查。仅有扩展名或源 PDF 的截图不足以证明可编辑成品能正常渲染。
