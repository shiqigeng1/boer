---
name: nanopub
description: Extract independently testable scientific assertions from a paper, bind each to minimal located evidence and verified source metadata, and deliver case-specific JSON or queryable RDF nanopublications. Also use to audit existing claims, identify unsupported relations, or repair evidence links.
---

# 论文断言与证据 · v2.2

从 /input/case.json、task.md 和实际材料确定目标、交付语言、证据范围和 output_contract。工作区用 /app/work，最终文件放 /app/output。抽取、修订既有断言和查询各按案例要求执行。材料残缺或时间紧时先交付有依据的部分，指出未完成的请求和缺少什么材料。

**直接生成完整交付**。先按下文从材料编写一份 draft.json。案例字段名不同、还问来源裁决或未报告信息时，把这些回答放进 draft.case_fields，在 draft.output_map 中指定去向。同一次 run_case.py 调用可完成字段映射、命名图导出和查询。需要按指标检回数值时填 quantities 中的 applies_to、metric、value、unit、evidence；数值查询同时返回证据位置、原文、来源与编制者。[带自定义字段的可运行输入](examples/mapped-draft.json)

## 独立读者如何回源

正常运行 `scripts/run_case.py` 后，把整份输出目录交给读者。每次有证据的交付都会生成 `nanopub-…-sources/source-index.json` 和旁边的 `replay.py`。在任意目录运行 `python "<该目录>/replay.py"`，可离线复核最终 JSON、各文件摘要和引文在文本中的起止位置；加 `--rdf` 用 RDFLib 7 重跑已有查询，检查返回的断言、来源、原句、定位、创建者及保存值。输出存在多次运行的目录时，选生成命令打印的 source_index；脚本也会核对当前 result.json 的 SHA-256。请在最终调整合同、映射、草稿后重新生成整份交付。

索引按证据的来源版本保留输入工作文本原始字节的 SHA-256。字符位置以去除 UTF-8 BOM、将 CRLF/CR 统一为 LF 后的 Unicode 文本计算，从 0 起算，结束位置不含。默认逐字节附上不超过 16 KiB 的已用工作文本；较长文本仅附引文前后各至多 240 个字符的窗口，并记录各窗口起点、结尾及自身哈希。可用 `--source-mode excerpts` 限制为窗口，或在需要且获准移交整份工作文本时选择 `--source-mode full`。窗口只能据其片段核验，独立核对原件摘要仍需取得完整输入。OCR 文本的副本不能替代原始页面核对表头和符号。

读者先从证据查询结果找到 claim id、引文、locator 和来源，再在索引同一条记录打开 segment 读相邻上下文，逐项比对对象、统计力道、量值和置信范围。哈希与字符匹配只验证文件和引文的位置；证据是否支持断言仍需读原句。自定义输出合同如允许单列索引，可把该字段映射到 `/source_index`；原有字段投影可照用。

## 从原文建立草稿

1. 按问题列出要解释的结果或需要审查的断言。一个句子可能报告两个可独立检验的结果，也可能只在一句条件和一句主句合读后提出一个结果。用“如果第一个是错的，第二个能否仍然为真”决定拆分。给每项任务目标记下对应 claim ID；缺失项写原因。作者的推测、基于模型的预测与观测结果分别归属。
2. 给每条断言填 subject、predicate、object、statement、力道 force 和置信依据 basis。测量或比较应能从这一条恢复样本、对照、方向、单位、条件和不确定度。为每个数字问“它属于哪组、哪个指标和时间点”；对否定、无显著差异和上限指明否定对象及检测范围。保留论文自己的统计措辞。
3. 每个片段写连续原文 quote、source_id、原件 locator 和作用 role。先找能让另一读者恢复谓词或数值的结果句，再按需要加条件、方法、表头、脚注。对每一段做删除试验，只保留删去后会改变结论或归属的片段。跨段证据分别记录。相邻表格或多条件段可用 anchors 标出 finding、subject、scope 等各自对应的局部原词。遇到翻译、表头跨列、上标或 OCR 负号，回到原图核对。
4. 从该版本的文章首页、出版元数据或来源记录核对作者、年份、版本和标识符。把引用文献、数据集标识和论文自己的 DOI 分开记录。如果材料未给 DOI，使用本地 source ID，写明缺项；有多个版本时保留版本各自的 ID、定位与材料文件。明确纳米出版物编制者。

用 [字段字典](references/fields.md) 编写 UTF-8 draft.json。正文 TXT 可直接绑定；遇到 PDF，可用 `python "$S/scripts/pages.py" --help` 查看按页提取、渲染及显式 OCR 的选项。页码和行列表头指向原件。引文在材料全文只出现一次时可省略 lines，遇到重复再指定工作文本的 1 起算行窗口。对多项任务用 targets 记录覆盖情况。数值需要单独取回时填 quantities，分别记录测量值、误差或界值的所属对象、角色、运算符、单位及证据序号。它们会写入可作数值比较的 RDF 项，随附查询会按组别取回数值和原文。

## 一次交付

以下示例以 Harbor 安装位置运行。把输入替换成本案真实路径。Python 3.9+ 可完成绑定与 JSON 交付。标准工作流由当前 Agent 从论文选择、拆分和判断断言，脚本完成位置和契约检查。

```sh
S=/skills/weekly-skill
python "$S/scripts/run_case.py" /input/case.json /app/work/draft.json
```

要实际试用带数值、附加问题和自定义字段的教学例，可在空工作目录执行 `python "$S/scripts/run_case.py" "$S/examples/mapped-case.json" "$S/examples/mapped-draft.json" --rdf trig --creator "example reader" --work work --output out`。示意结果为 1 条比较断言、2 行带原文位置的数值和一份针对重复性的回答。案例有自定义问题时把本例的字段键改为实际契约。

常见字段 case_id、status、assertions、sources、evidence、uncertainty、changes、artifacts 由脚本组装。多处证据的 claim_id、引文、行号、字符偏移和哈希来自实际绑定。有未覆盖目标、错误引文或待复核提示时，检查输出的 issues 和工作目录 bound.json。对每条提示核对具体论文内容，修正草稿；确属误报时在该断言的 review 中写明核对位置和理由再运行。科学证据本身有不确定性时仍可以正确完成抽取。

同案的部分失败重试会将本轮结果保存在打印的工作目录，保留已有成功交付。确认原结果确需撤换时可加 `--replace-with-partial`。如果反复运行，检查 result.json 实际引用的附件目录。

需要运行日志时加 `--method-log`。程序写入 method-log.md，记录本次软件调用起止时间、断言数及状态。人工或 Agent 阅读、干预和重试的过程另在 draft.method 中按真实情况填写 first_input_read、commands_before_generation、self_checks、retries、human_repairs；缺项会显示未记录。

契约使用其他字段名时加 `--map /app/work/mapping.json`，例如 `{"findings":"/assertions","citations":"/sources","limitations":"/uncertainty","status":"/status"}`。映射只输出指定字段及 case_id。遇到嵌套、特殊语言、枚举或自定义附件格式，请按原约定调整工作目录的 payload.json，用下列命令写入并回读实际交付。结构检查通过后，对照 task.md 再查数量、语义及提示中列出的人工检查项。

```sh
python "$S/scripts/deliver.py" /input/case.json /app/work/shaped.json --output /app/output/result.json
python "$S/scripts/deliver.py" /input/case.json /app/output/result.json --check-only
```

需要 RDF 时，在 run_case.py 命令后加 `--rdf trig --creator "实际编制者"` 或 `--rdf nquads`。脚本逐条写出四图、回读校验图内 RDF 项并执行 evidence.rq。结果行含断言、主谓宾、版本、引文、位置和编制者。回读依赖 RDFLib 7.x（可安装依赖时用 `python -m pip install 'rdflib>=7,<8'`）。环境缺库时保留生成物并记录查询未验证。指定单一文件、特别的本体、RDF 查询或附件文件名时按案例调整并重跑实际查询。产物是本地未签名的科研记录。

**语义终检**。遮住 statement，只向读者提供证据以及必要表头，请其恢复谁、在什么条件下、发生了什么、结论有多强。和结构化主谓宾、原文版本逐项核对。同一段支持其中一个分句时，收窄断言或给另一分句另找证据。单纯回读 RDF 能发现导出与草稿不同，错误草稿仍须靠原文纠正。

**可运行示例**。在可写目录执行 `python "$S/scripts/run_case.py" "$S/examples/case.json" "$S/examples/draft.json" --work work --output out`。合成教学输入的示意输出是 out/result.json 中一条 C1，关系 association，证据来自 Teaching note 第 1 段，状态 success。[20 个拆解与边界练习](references/practice.md)
