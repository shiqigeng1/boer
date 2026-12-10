# 学术 PPT 生成与编辑：证据链、局部修改与真实渲染复核

## 任务、基线与资源边界

真实 PPTX 中的图表数值订正不能只改幻灯片上的可见文字或缓存。作者通常只给出图表标题、系列、分类、旧值、新值和修订来源，要求订正指定系列的一个点，同时保留其他系列、无关图表、同页表格、备注、样式和可编辑性。交付前需要核对实际内嵌工作表、图表缓存、真实应用显示标签以及未选原生系列状态。

本轮基线仍是官方 **Attempt #153624 / r3 / 68分**。归档 `outputs/` 的 SHA-256 为 `ea1cb17b1260a23dfe9be31fe1b467da78d05de4c56e755cfd2c1a83ba735125`；历史源仓库提交 `bd4dce7da80c2cdbf7a0bfbfd81c8c7b5843d62b` 仅用于说明该基线的来源，不是本轮提交标识。当前开发与核验身份为 **Kimi / SciMaster**，历史归档中的 `model` / `harness` 字段不作为当前身份声明。公开分数没有给出本轮需要修复的具体原生图表案例，因此实现变更依据实际可复现的功能边界，而非推测评分原因。

公开资源严格为七项：

- `SKILL.md`、`references/example.md`、`references/method.md`、`SUBMISSION.md`；
- `scripts/pptx_guard.py`、`scripts/windows_office.py`、`scripts/chart_values.py`。

相对于既有六项，`chart_values.py` 是唯一新增运行时资源。私有回归构造器、测试夹具和运行结果不属于公开资源集。Guard `VERSION` 为 **1.3.0**。原有论文到 PPT 的证据映射、模板继承、精确文本/备注编辑、v1 六项文本验证和 `output_contract` 审计继续保留；图表数值请求与文本/备注请求仍须分开运行。

## 实现范围与实质性修订

### 作者式选择和真实数据绑定

一个 `chart_values` 请求只包含一个目标点，要求准确的 `chart_title`、`series`、`category`、`old`、`new` 和 `expected_occurrences: 1`。作者不必提供图表 ID、形状 ID、工作簿名称、工作表/单元格或缓存索引；可选 `shape_name` 用于已检查对象的消歧，可选 `expected_label` 用于非空精确显示文本。

`chart_values.py` 沿原生图表关系与 `externalData` 定位实际内嵌工作簿，解析 `numRef/numCache` 数值矩形范围及工作表绑定。分类支持 `strRef/strCache`、`numRef/numCache` 和实际可唯一解析的单级 multilevel 字符串缓存，工作表公式可含带引号的空格名称。标题命中只考虑真实原生图表 graphic frame，同页表格等非图表对象会被跳过。外链、旧式/缺失工作簿、分散或不支持引用、歧义标题/系列/分类、目标公式/共享公式、非数字目标单元格、陈旧缓存、非有限值、非法索引和 `new == old` 均拒绝。

分类匹配按源类型执行：字符串标签是字面标识，`01` 不等于 `1`；只有真实 `numRef/numCache` 数字分类使用有限 `Decimal` 等价。因而 `2025.0` 可以在另行构造的数字分类源中命中 `2025`，但不能据此编辑原主用例的字符串分类。

### 写入前隔离和有限修改

在完成目标工作表、缓存和分类一致性解析后、写入前，入口拒绝以下直接影响范围：其他系列的值/分类等公式范围覆盖目标单元格，选定系列自身值与分类或系列名共用目标源，以及另一个原生图表关系指向同一工作簿。共享工作簿不在本版编辑范围内。直接范围拒绝不生成 PPTX 或编辑报告，源字节不变；分别绑定独立工作簿的相关图表则可以保留，仍须包级和原生证据。

字面写入只触及选定工作表单元格、对应值缓存点，以及该点已有的索引型 `c:dLbls/c:numCache`。不把静态自定义文本改为数值数据，不用 Office `SaveAs` 重建工作簿/图表，不更新其他单元格、样式或关系。PPTX 仅允许实际 chart XML 与绑定 XLSX 改变，XLSX 内仅目标工作表 XML 被编辑，其余 PPTX 部件和 XLSX 内部条目按未压缩内容字节复制。

保存采用临时文件与新目标，不原地修改 PPTX。`edit --after` 与 `create --output` 均在保存或创建分派前以解析路径和 `Path.samefile` 检查实际文件身份：`edit` 保护源 PPTX 与作者编辑指令，`create` 保护计划、模板、`starting_deck`/`source_pptx` 及实际有路径值的 `slide.figure.path` 素材。`--force` 只允许有意识地替换与来源、证明和指令均不同的普通既有目标，不能绕过这些输入及其别名保护。报告与 `.tmp` 临时报告、`verify`、`inspect`、`audit-result` 路径也执行同类保护，既有编辑报告预检仍在候选写入前完成；最终原生证明及其已存在别名不能写回所读 PPTX。实际 NTFS 硬链接碰撞测试已通过，受保护输入哈希保持不变；尚无成功的符号链接运行时测试，因此不作符号链接实测声明。

### v2 双原生证明和九项验证

原生证明 schema 更新为 **`pptx-guard-native-chart-proof-v2`**。BEFORE 必须在编辑前以独立 CLI 调用只读重开源稿，显式把旧值传给兼容旧参数名的 `--new-value`，并使用 `--observe-only`；它记录旧数值及所有系列的真实值、标签和分类，`expected_label=null`、`display_label_matches=null`，不评估未来新标签。FINAL 在候选稿保存关闭后的另一次独立调用中生成，`observation_only=false`，绑定候选路径和读写前后哈希，并验证目标工作表、系列点及实际 `DataLabel.Text`。

默认 FINAL 标签与新值作有限十进制比较；要求 `15%` 等精确格式时，指令 `chart_values[0].expected_label` 与 FINAL `--expected-label` 必须一致，且实际显示文本逐字符相同。BEFORE 不接受 `--expected-label`，观察证明也不能作为 FINAL。两份证明的 `presentation_application` 与 `workbook_application` 均须包含非空字符串 `name` 和不超过 64 字符、由 2–4 个数字点分组件组成的字符串 `version`；本轮实际后端返回 Microsoft PowerPoint / Microsoft Excel 与 12.0，但校验不要求 Microsoft 或固定 12.0，兼容实际提供者可返回其他合格值。上述字段缺失、为 `null`/空白/整数，或版本为单组件 `12`、`bogus`、其他畸形/超长字符串时均失败关闭；其余包及渲染项通过时默认产生结构化 `partial` 并非零退出，绝不能九项全通过。`fresh_process_readonly_reopen` 指新的 CLI 调用，不保证新的 Office 主进程；工作簿内存激活可使 `workbook_read_only=false`，文件保全由不保存关闭和相同 PPTX 哈希证明。

图表验证报告为 **`pptx-guard-verification-v2`**，在原有六项之上增加：

7. `embedded_worksheet_and_value_cache_updated`；
8. `native_reopen_display_label_and_workbook_verified`；
9. `unselected_native_chartstate_unchanged`。

`verify` 必须同时接收 `--native-before-chart-proof` 和 `--native-chart-proof`，九项全为 `true` 才能 `passed`。第八项验证两份证明的模式、路径/哈希、应用和值/标签语义；第九项按原生集合顺序比较所有系列的名称、值、标签与分类，仅豁免选定点的新值/标签，并检查选定系列其他点和全部分类。缺失、损坏或不一致证据失败关闭。纯图表请求的 `requested_text_applied=true` 只因空文本集合未失败，不是显示标签证据。

## r3 与当前实现的代表性对照

以下数值全部来自明确的**合成软件夹具**，不是科研实测数据。对照使用同一 Python 3.12.14 和相同输入；当前测试另记录 python-pptx 1.0.2、Pillow 12.3.0、pywin32 312。python-pptx 用于构建测试素材，不是图表订正的运行时重写器。

| 对照项 | r3 实测 | 当前实现实测 |
|---|---|---|
| 主用例 `ObservedRate - primary` / `ObservedRate` / `2025`，12→15 | 原入口退出 2：`Edit instruction requires at least one slide change`；图形框架名称的文本后备也无匹配。无输出，源稿不变 | 实际定位 `Sheet1!B3`，工作表和缓存改为 15；原生系列为 [9,15,14]，标签为 15，另一系列仍为 [11,18,23] |
| 主用例包范围 | 未产生候选稿 | 仅 `ppt/charts/chart1.xml` 与实际 `Microsoft_Excel_Sheet1.xlsx` 改变，其余 59 个部件字节一致 |
| 留出用例 `Retention - review` / 第二系列 `RetentionRatio-peer` / `Endpoint`，0.85→0.91 | 同样退出 2，无输出，源稿不变 | 实际定位第二系列索引 2、`'Review Data'!C4` 和 `Workbook1.xlsx`；原生系列为 [0.68,0.77,0.91]，标签为 0.91，另一系列仍为 [0.32,0.45,0.57] |
| 留出用例包范围 | 未产生候选稿 | 仅目标 `chart1.xml` 与 `Workbook1.xlsx` 改变，其余 77 个部件字节一致；独立绑定的控制图及其工作簿未改 |
| 原生证明与验证 | 无此图表证明入口 | 两例均使用 BEFORE/FINAL v2 证明和 `pptx-guard-verification-v2`，九项全为 `true` |

主用例源 SHA-256 为 `42ac9cec8df3119bb1a4692bbf8306dd5d03176141d45edf07581788b323f070`，候选 SHA-256 为 `4f28a0bc3702ebc717c7eb9a3c7f0e9c4e30507d41a3e4ed986a7f7764bbf20e`。同一轮匹配的 PowerPoint 源稿/候选稿渲染中，三个非目标页变化像素均为 0；目标页配对图已实际查看，未见新增裁切或重叠。

留出用例保留其原始数值与位置，未参与核心修复或据其调整测试目标。源 SHA-256 为 `63b8c15696bf0045e2bb95731e197a12e9b996a5723ba9dd6a7d31125af7ce7b`，候选 SHA-256 为 `33c5910ff775ba29367a1adf0435b86cf59a73058021ddfc22e14e2e9a7315ba`。当前匹配报告中三个非目标页变化像素均为 0，目标页为 3,914 个变化像素，目标渲染已实际查看。两例 COM 返回的应用名称为 Microsoft PowerPoint / Microsoft Excel，版本均为 12.0；这不用于推断具体发行版。

代表性私有运行日志记录于 `regression/primary/review-hardened/verification.v2.json` 与 `regression/holdout/review-hardened/verification.v2.json`；这些报告只供本地复核，其内容不作为额外公开资源发布。

## 边界、失败用例与回归记录

### 类型、对象和标签

- **真实数字分类**：私有转换后的源同时使用 `numRef/numCache` 与工作表字面数字年份，请求 `2025.0` 实际命中索引 1 / `Sheet1!B3`，以新 BEFORE/FINAL 证明和匹配渲染通过九项。原主用例 `strRef/strCache` 对 `2025.0` 仍退出 2、无输出，没有字符串数值强转。私有记录为 `regression/review-matrix/numeric-category-and-baseline-result.json`。
- **同页表格**：真实同页表格正例九项全为 `true`，仅目标 chart/workbook 改变，目标页 XML 及表格文本的原始字节未变。标题匹配没有把表格误当图表。
- **精确格式标签**：真实字面后缀 `%` 用例由旧标签 12% 改为新标签 15%，指令和 FINAL CLI 均给 `expected_label='15%'`，九项通过。指令或 CLI 缺失/不一致、把观察证明用于 FINAL，均为 `partial` 并非零退出。
- **直接范围与共享工作簿**：其他系列值范围、其他系列分类范围、选定系列自身值/分类重叠，以及其他真实相关图表共享工作簿的用例均在写出前拒绝；源字节不变，无新 PPTX 或编辑报告。

### 间接依赖不是包白名单可以排除的变化

真实公式间接用例在内嵌工作簿中使用 `C3=B3+6`。目标修改前原生 peer 值为 18，修改后为 21；编辑器可以写出候选稿，但 `unselected_native_chartstate_unchanged=false`，验证状态为 `partial` 并非零退出。这是实际原生 BEFORE/AFTER 快照发现连带变化的记录，不是仅凭手工 JSON 比较构造的结果，也说明包部件白名单不足以证明原生非干扰。

原生快照只覆盖记录的系列、点、标签和分类，不能据此宣称所有 XML 对象、所有 Office/查看器或所有工作簿重算模型普遍不变。对未支持的图表类型、公式目标、分散引用、共享工作簿或复杂标签，仍按拒绝或部分结果处理。

### 旧能力和失败历史

合法字体拆 run 的文本替换仍与历史合法结果逐字节一致，SHA-256 为 `041eb35c970f378d197d0b6fb42d14cc4c15b27be0b364fafa5e9d54d710df53`；跨手动换行的整词和重复名称仍拒绝。共享公式、真实 `t="b"` 布尔单元格、缓存不一致、重复标题和已正确值的负例仍有实际入口记录，均不生成编辑稿。布尔负例构造器最初未把修改单元格写入工作簿，首轮只验证到缓存不一致；该失败已保留，修正构造器并确认真实布尔类型后才记为类型拒绝。

早期非目标渲染比较曾出现差异，同一哈希不变的源 PPTX 跨时段重渲染也出现差异。相关失败和 diff 均保留；最终对照改用同一轮、同一应用及相同参数的源稿/候选稿导出，非目标页零像素条件没有放宽，跨时段差异原因未隔离。旧 PowerShell 原生启动还遇到 `RPC_E_CALL_REJECTED`，随后使用随附 Python 后端串行完成，没有通过终止应用进程规避问题。

继承的后端函数曾发生真实偏差：`create` 遗漏 figure 赋值和 EvidenceLocator 9 磅字号，`render` 出现 `03d` 文本变化。这些问题在回归比较中发现并恢复。当前恢复后的 `create`、`render` 顶层 AST 与已核验基线归档 `outputs/scripts/windows_office.py` 相等。真实创建回归生成了带实际图片、两页备注和证据文本的 2 页 PPTX，确认 `SourceFigure` 存在、`EvidenceLocator` 为 9.0 pt；新文件 SHA-256 为 `70c2c633a5f5cf25e16425db660e28d20917b5ea2c5466d407d8afd1595d3c5a`，原生只读打开前后不变，并导出 PDF/逐页 PNG。继承函数之外仅保留有意新增的图表证明/参数路径保护，以及 CLI 直接渲染目录创建。这些是聚焦回归，不是通用函数覆盖。

`regression/backend-inheritance-final/report.json` 记录了上述恢复及私有测试封装器警告，因此不能描述为“没有任何工具问题”。警告涉及私有命令封装器的控制台编码和私有报告构造器问题，已与公开后端功能结果区分；相关失败记录未删除。

## 明确不支持或未验证的范围

本轮验证环境是 Python 3.12.14、python-pptx 1.0.2、Pillow 12.3.0、pywin32 312，以及 COM 返回的 Microsoft PowerPoint / Microsoft Excel 12.0。未完成实际 WPS 或 LibreOffice 验证，也不推断精确 Office 发行版。不能据此声称所有 Office 版本、不受支持的图表类型、自动工作簿重算、任意标题解析或压力工作簿均受支持；静态自定义注释不会被重写为数值标签，所有 XML 对象保持不变也不是九项检查能单独证明的命题。

这些是本地合成软件回归结果，不是 r4 官方得分或科学结论。本文不给出本轮官方 r4 分数、Attempt ID、最终 Git commit/URL、提交回执或当前提交包 SHA-256；这些事实尚不存在。

## 开发过程实际调用的已有 Skill

- `skill-creator`：用于复核历史工作副本、受控文件修改、YAML frontmatter、最小资源集及代表性/边界/非触发测试设计。它不是本作品运行时依赖。
- 未调用 `academic-writing` 或 `paper-review`；本轮开发任务是复用 Skill 的图表编辑与验证，没有论文写作或审稿交付。
