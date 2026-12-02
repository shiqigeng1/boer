---
name: nanopub
description: Extract atomic scientific claims from papers, bind each to minimal located evidence and verified source metadata, and export case-specific JSON or queryable nanopublication named graphs. Use for evidence-backed assertion generation, checking, and structured export.
---

# 从论文到可核查断言 · v1.0

读取当前案例的 task.md、/input/case.json、材料及资源清单。先找清问题针对的段落、版本、交付语言和 output_contract 的字段、类型、嵌套、基数及文件名。以真实论文为事实依据。写下 case_id，在 /app/work 建立工作文件，在 /app/output/result.json 尽早保存包含原字段、状态和未完成原因的有效 JSON。交付时原样满足案例约定；下面的中间字段服务于提取和验证。

## 读原文并判断关系

1. 对每个可能单独为真的结果建一条记录。把决定真值的人群、比较组、方法、时间、阈值、方向、单位和区间留在该条断言中。共同范围可复用，分别指明每个片段的角色。合并重复断言前对比对象、版本、条件和极性。
2. 写一个明确的主语、带方向的谓词、宾语和可独立阅读的句子。把“作者提出 P”编码为有归属的推测，把“未检出”连到特定检测限和样本。观察性关联保留关联谓词。限定条件不得只放在长引文里。置信依据写研究设计、支持类型和局限；论文报告的置信水平及其对象另记。
3. 在原件中找足以支持该句的最短连续片段。结果在表格时记录表、行、列、表头、单位、脚注，条件或比较组在别处时再绑一处。逐项反查每个数字、否定词、比较方向和推断归属。报告冲突、无法分辨的符号和缺失元数据，并指出人工复核位置。分别标记作者报告、读者间接推断和作者解释。
4. 核对实际版本中的题名、作者、年份、版本及可查标识符。未知值用案例约定的空值并说明原因。局部 claim/source ID 只在当前交付内标识资源。区分论文作者、测量数据来源和本次断言编制者。

## 绑定与交付

按 [中间字段及示例](references/fields.md) 建立 draft.json。输入文本可直接使用，PDF 按页抽取，HTML/表格保留段落和单元格边界。提取的 UTF-8 文本放在 /app/work，记录原件、提取命令及版本；页码和位置指向原论文。无文本层时按可用资源对目标页 OCR，目视核对符号、表头与单位。原件无法读取或证据不足时保留可验证子集，在结果写明缺失、原因和待查位置。

以下命令从工作目录执行，Skill 安装路径可替换。bind.py、rdf_export.py 使用 Python 3.9+ 标准库。引文匹配允许空白差异，保留命中的原文。输出 issues 中的记录需要逐条处理。

```sh
S=/skills/weekly-skill
python "$S/scripts/bind.py" draft.json bound.json
```

将 bound.json 中逐条记录映射进案例要求的 /app/output/result.json，核对 case_id、原 output_contract 全部字段及每个字段的类型。包括完整的答案、证据与来源、运行状态、不确定性、实际变更或空变更列表。将无支撑的请求项列在缺失/冲突项中；即使 quote 匹配也要人工或由当前 Agent 对原文做语义复核。用 JSON 解析器重新打开最终文件，核查断言 ID 唯一、来源引用可解、所需文件存在、主结果与附件一致。

案例要求或用户需要命名图时，选其指定的序列化。每条断言生成一份含 Head、Assertion、Provenance、PublicationInfo 的本地未签名文件，供离线交换。每次生成使用新的本地 UUID 和真实编制时间；同案语义比较用 claim ID。运行时如有 RDFLib 7.x，可执行真实 SPARQL，结果保存到案例允许的附件位置。

```sh
python "$S/scripts/rdf_export.py" bound.json rdf-run1 --creator "actual extracting agent" --format trig
python "$S/scripts/readback.py" bound.json rdf-run1 > joined-evidence.json
```

N-Quads 用 `--format nquads`。案例另有词表、URI 或 RDF 形态时按约定映射，随之改写查询。用原件复核检回的证据与断言。环境缺少 RDFLib 时先探测其他 RDF 解析器/查询引擎；在允许安装依赖的环境可安装 `python -m pip install 'rdflib>=7,<8'`。无法执行时报告未验证项目及影响，保留 JSON 和已生成的文件。只交付本次任务要求的结果和附件。

最小调用可直接对 [教学输入](examples/draft.json) 运行 bind.py，再用上面的两条命令导出与查询。关系选择、拆分和边界自测见 [20 条教学判例](references/practice.md)。维护时同样测试引文跨行、重复位置、混合有效和无效断言，以及 RDF 关联遭到破坏的情况。
