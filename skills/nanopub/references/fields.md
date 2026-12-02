# 字段与位置

draft.json 是工作输入，bound.json 是可核查的中间产物。交付 JSON 的外形由当前案例定义。

| 字段 | 含义 |
| --- | --- |
| case_id | 当前实际输入的标识 |
| sources[] | id 是交付内唯一文本标识。text_file 指向相对 draft 的 UTF-8 文本；title、authors、year、version、uri 根据原件填写。不同版本单独登记。uri 可省略，填写时仅用已核对的论文 URL 或 DOI 解析地址 |
| claims[].id, statement | 本案唯一断言 ID、保留限定语的独立结论 |
| subject, predicate, object | 断言主体、可选的精确领域谓词和客体。受控 relation 记录语义类别，predicate 可区分升降、支持/排除、干预与响应等具体关系 |
| relation | association（关联）、comparison（比较）、measurement（测量或拟合）、limit（界限）、no_detection（未检出）、prediction（预测）、causal_effect（有依据的因果推断）、hypothesis（假说）、other（另附 predicate 说明） |
| force, basis | reported、inferred 或 proposed；用 basis 说明证据强度、研究设计与判定理由。统计置信度、模型置信度和编制者判断分别记录 |
| conditions, polarity, uncertainty | 保存样本与对照、阈值与单位、适用范围、肯定/否定的对象、无法定论之处。按材料可加字段 |
| evidence[] | 每个片段含 source_id、locator（原件页/段/表行列或图注）、lines（工作文本 1 起算的闭区间）和 quote（连续原文）。可加 role 区分结果、限定条件、图注等。两段不相连则分成两条 |
| start, end, text_sha256 | 自动写入解码并归一化换行后的 Unicode 字符偏移，左闭右开。哈希对应提取文本原始字节。通过原件检查抽取过程保持了表意 |
| review_flags[] | 脚本对部分中英文措辞作提示，包括把相关写成因果、删去推测语气、把相容性写成排除。逐项回读并记录处置；即使列表为空，仍须核对语义、版本和外部标识符 |

示意调用，从任意可写目录执行 `python /skills/weekly-skill/scripts/bind.py /skills/weekly-skill/examples/draft.json bound.json`。示意输出的 `binding_status` 为 `complete`，`claims[0].id` 为 `C1`，`claims[0].evidence[0].locator` 为 `Teaching note, paragraph 1`，`issues` 为空。改掉数值且在给定行内找不到引文时，脚本返回 `no_verified_claims`，在 issues 写入索引和原因；多条输入仅隔离失败项。检查该状态再决定案例的最终状态。

RDF 的 rdf:Statement 表示被报告的命题，使用 rdf:value 保存带全部限定语的断言；分类谓词属于当前工作流的公开本地词表。来源图区分论文、片段与断言，发布信息记录本地编制人。sha256 标识文本字节，UUID 标识本地稿件。它们不能代替 DOI、ORCID 或经过签名的网络发布标识。结构依据 https://nanopub.net/guidelines/working_draft/ ；关系与证据字段可按案例本体扩展。
