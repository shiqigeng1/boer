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
| evidence[] | 每个片段含 source_id、locator（原件页/段/表行列或图注）和 quote（连续原文）。全文唯一时自动定位。lines 可选，为工作文本 1 起算的闭区间。可加 role 标记 direct、condition 等作用。两段不相连则分成两条 |
| evidence[].anchors | 可选对象。键为 finding、subject、scope、comparator、qualification，值为该引文中唯一的原词或连续短语。自动记录 anchor_offsets；用于复核限定语与判断证据是否过长 |
| targets[] | 多目标案例可列出 target 和 claim_ids，例如 {"target":"探测上限","claim_ids":["C2"]}。无法确定则用空数组并写 reason。未被绑定的 ID 或空清单会使此次交付标为 partial |
| claims[].quantities[] | 示例 {"role":"upper bound","applies_to":"teaching sample, parameter A","operator":"<","value":"1.2e-4","unit":"1","evidence":[1]}。value 为有限数，建议使用字符串保留精度，operator 取 =、≈、<、>、<=、>=，unit 为原单位，无量纲填 1。evidence 从本断言第一段原文起编号。将观测、模型预测、误差、比较组分别赋予明确角色和所属对象。RDF 导出为 xsd:decimal，数值查询按原文绑定；脚本不替读者验证浓度、数量级、组别或换算 |
| review | 对某条 review_flags 的已完成核对说明，写原文位置、被怀疑的冲突和判定理由。修正了数值或关系时在交付的变更记录注明 |
| output_map、case_fields | output_map 映射原契约的顶层字段名到中间 JSON 指针。编制者回答的来源裁决、差异说明和附加问题放 case_fields，可保留对象或数组原形。常用映射为 `{"run_status":"/status","units":"/assertions","documents":"/sources","review":"/case_fields/review","attachments":"/files"}`。case_id 自动保留。/files 提供 graphs 数组、evidence_query、evidence_results，并在有数值且实际查询成功时提供 quantity_query、quantity_results。若契约要路径列表用 /artifacts。记录状态优先使用 /status |
| quantities[].metric | 每项数值的指标名称，如实验温度、准确率或测量时间。与所属条件 applies_to、量纲 unit、数值作用 role 分别保存。数值查询会将每个值连接到自己的引文和定位；多段证据允许同一数值出现多行 |
| quantities[].binding | 对简单并列组或表行，把数量和对应标签绑在同一原文片段，例如 `{"evidence":1,"text":"Group A: 12 mg","label":"Group A"}`。label 与 applies_to 匹配；遇到换算可写 mode 为 converted 并复核换算式。跨表头、多列或翻译别名时按原件逐项对齐，不适合用这个简式自动判定 |
| start, end, text_sha256 | 自动写入解码并归一化换行后的 Unicode 字符偏移，左闭右开。哈希对应提取文本原始字节。通过原件检查抽取过程保持了表意 |
| review_flags[] | 脚本对部分中英文措辞作提示，包括把相关写成因果、删去推测语气、把相容性写成排除。逐项回读并记录处置；即使列表为空，仍须核对语义、版本和外部标识符 |

示意调用，从任意可写目录执行 `python /skills/weekly-skill/scripts/bind.py /skills/weekly-skill/examples/draft.json bound.json`。示意输出的 `binding_status` 为 `complete`，`claims[0].id` 为 `C1`，`claims[0].evidence[0].locator` 为 `Teaching note, paragraph 1`，`issues` 为空。改掉数值且在给定行内找不到引文时，脚本返回 `no_verified_claims`，在 issues 写入索引和原因；多条输入仅隔离失败项。检查该状态再决定案例的最终状态。

RDF 的 rdf:Statement 表示被报告的命题，使用 rdf:value 保存带全部限定语的断言；分类谓词属于当前工作流的公开本地词表。来源图区分论文、片段与断言，发布信息记录本地编制人。sha256 标识文本字节，UUID 标识本地稿件。它们不能代替 DOI、ORCID 或经过签名的网络发布标识。结构依据 https://nanopub.net/guidelines/working_draft/ ；关系与证据字段可按案例本体扩展。
