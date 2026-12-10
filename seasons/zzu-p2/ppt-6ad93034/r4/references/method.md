# 方法、接口与完成标准

## 决策范围

本作品聚焦“证据可追踪的学术演示局部迭代”。生成阶段解决页面叙事与证据错配，编辑阶段解决指定页修改波及模板、其他系列、其他图表和其他页的问题。既有精确文本与备注入口及其六项验证保持不变；新增入口在受支持的已绑定原生图表中只订正一个数值点，并以原生应用读回而不是 XML 值推断证明最终显示。通用论文精读算法、科学绘图模型和 Office UI 自动化不是独立交付目标，可由运行时工具完成。Guard `VERSION` 为 **1.3.0**。

## 输入

1. 案例对象：`case_id`、原始 `output_contract`、受众、时长、语言、页数和明确的编辑要求。
2. 事实材料：实际 PDF、正文/研究记录、原始数据表、原始图像。先读内容再判断学科与结论。
3. 演示材料：模板、起始 PPT、可选的页面布局或槽位规则。
4. 页级计划：`slides[]` 中每项支持 `role`、`claim`、`bullets`、`evidence`、`speaker_notes`、`layout_name`、`body_placeholder_idx`、`evidence_placeholder_idx`。图片以 `figure={path,source,placeholder_idx}` 或 `figure={path,source,position_inches}` 指向真实材料。浮图位置依次为左、上、宽、高（英寸）；宽或高取 0 表示按比例由另一边确定。
5. 编辑单：`slide` 为从 1 开始的实际放映序号。文本/备注请求使用 `changes[]` 和可选 `notes_changes[]`，包含形状选择器、精确 `old`、`new`、`expected_occurrences`。
6. 原生图表请求：`chart_values[]` 仅有一项，包含准确的 `chart_title`、`series`、`category`、`old`、`new` 与 `expected_occurrences: 1`。可选 `shape_name` 只作已检查对象的额外消歧；可选 `expected_label` 是非空的完整显示字符串。缓存点索引、工作表名、单元格、工作簿路径及图表/形状 ID 不是作者必须预填的输入。`source` 与 `reason` 记录修改依据。原生图表目标一次运行只改一个点，不得与同次文本/备注编辑混合。

若计划中存在 `starting_deck` 或 `source_pptx`，创建入口拒绝把该路径用作输出。源 PPT 和输出的解析后绝对路径相同也会被拒绝。

## 连续文本与视觉换行的匹配边界

`old` 使用字面精确匹配，不启用空白归一化。一个 `a:p` 内的连续 `a:t` 节点按文档顺序拼接，因此同一词被不同字体的 `a:r` 拆分后仍能整体替换。遇到 `a:br` 或 `a:tab` 时停止当前连续片段；各片段分别计数，不把边界两侧拼起来形成原本不存在的词。不同段落同样不合并。

`inspect` 用 `\n` 表示手动换行、用 `\t` 表示制表符，与匹配的边界模型一致。若错误地搜索跨行拼成的词，编辑器报告实际匹配数为 0，不生成输出；此时应核对可见分行，并按所需行内文本分别修改，而不是通过删除换行绕过约束。中文、英文、数字或由字体变化产生的多个 run 都按这一规则处理。

形状名称不保证唯一。先 `inspect`，存在同名重复标签时使用形状 ID，必要时同时校验名称；只按名称得到多个匹配时拒绝执行。表格文字、组合形状中的文字与备注页正文都要使用各自实际对象选择器，不能通过整页拼接匹配来代替对象定位。未请求的备注保持原字节，文本验证继续使用 `pptx-guard-verification-v1`。

## 原生图表的数值绑定

### 选择与解析

`inspect` 按实际放映顺序，沿幻灯片关系定位图表部件，读取原生图表标题、系列标签、分类缓存与 `externalData` 关系。编辑选择只遍历实际含原生图表引用的 graphic frame，表格等无关 frame 会被跳过，即使其非视觉名称或文字与目标标题相似也不参与命中。准确标题、系列、分类和旧值共同确定一个点；多个命中、相似标签替代或猜“第一个图”均不允许。必要时用实际 `shape_name` 消歧。

原生图表关系与 `externalData` 必须指向包内实际存在的工作簿部件，且是包含 `xl/workbook.xml` 的可解析 OOXML XLSX/XLSM。不能硬编码 `Microsoft_Excel_Sheet1.xlsx`、`Workbook1.xlsx`、`Sheet1`、`B3` 或 Chart 1。外部工作簿关系、旧式二进制或无法识别的工作簿、缺失工作簿和逃逸包路径均拒绝。

系列值必须来自 `c:val/c:numRef/c:numCache`，其公式是可映射到缓存点的字面单元格或矩形范围；二维范围按行优先映射，缓存索引从 0 开始。工作表名可使用成对引号并含空格，不支持依赖名称求值、分散区域或其他不能确定矩形位置的引用。分类支持：

- `c:cat/c:strRef/c:strCache`；
- `c:cat/c:numRef/c:numCache`；
- 实际仅有一个可解析层级的 `multiLvlStrRef/multiLvlStrCache`。

分类公式也必须能定位相应工作表单元格，并与缓存一致。需要完整多级路径、重复同级标签、布尔或负点索引、越界索引及缺失目标缓存点均属失败，不做近似选择。

**分类类型不可混淆。** 字符串缓存和可解析单级 multilevel 字符串标签是字面标识，`01` 不匹配 `1`，`2025.0` 也不匹配字符串 `2025`。只有实际 `numRef/numCache` 分类使用有限 `Decimal` 等价；因此单独构造的真实数字分类源可以让请求 `2025.0` 命中数值 `2025` 的索引 1。这个结论不适用于原主用例的 `strRef/strCache`，后者对 `2025.0` 正确退出 2 且不生成输出。

### 写入前验证和直接范围拒绝

所有请求值、工作表值和缓存值采用字面有限 `Decimal` 比较，不以二进制浮点近似代替。目标源稿须依次满足：

1. 标题、系列和分类在相应类型下恰好命中一点，`expected_occurrences` 为整数 1；`old != new`，无操作请求直接拒绝。
2. 目标工作表单元格和值缓存均存在，二者一致地等于请求旧值；分类工作表值与分类缓存一致。陈旧源缓存、非有限值或不一致绑定均拒绝。
3. **目标值单元格**的 `t` 为 `n` 或省略，且不含 `<f>` 公式或共享公式标记。字符串、布尔和错误单元格不作数字强转。非目标单元格中的公式不等同于目标公式，其间接影响按后述原生快照处理。
4. 在目标工作表、缓存和分类一致性已经解析之后、实际写入之前，检查直接范围：其他系列任一可解析公式范围（值、分类或其他直接绑定）不得覆盖目标单元格；选定系列自身的分类或系列名源也不得与该目标值单元格重叠，否则单点改值会改变标签。
5. 扫描其他原生图表关系。若另一个图表关系解析到同一内嵌工作簿，拒绝本版编辑；共享工作簿不在支持范围。相关但分别绑定独立工作簿的图表可以保留，需继续由包差分和原生状态核对。

上述直接范围拒绝发生在写出前，源 PPTX 字节不变，不生成新 PPTX 或编辑报告。`inspect.supported=true` 只是基础解析结论，不表示缺少这些条件的文件也普遍安全。

### 间接依赖与写入边界

当前直接范围分析不声称能够计算所有工作簿公式依赖。若另一单元格通过公式间接引用目标单元格，编辑器可能生成候选稿，但这不是完成结论。BEFORE 与 FINAL 原生快照必须揭示同图表未选系列、分类或选定系列非目标点的实际值/标签变化；第九项比较失败时，验证为 `partial` 并非零退出。不能用“包白名单通过”覆盖这种原生连带变化。

字面写入只改变：

- 实际工作簿中选定的工作表字面数字单元格；
- 选定系列值缓存中的对应索引点；
- 选定系列中该点**已经存在**的索引型 `c:dLbls/c:numCache` 缓存点。

不把静态自定义文本改为数值数据，不为凑标签新增图形对象，不用 Office `SaveAs` 重建工作簿或图表，不主动更新其他单元格、分类、系列、轴、样式、关系或备注。PPTX 的变化部件只能是实际选中的 chart XML 与其 `externalData` 指向的 XLSX；其他 PPTX 部件按未压缩内容字节复制。XLSX 重打包时仅目标工作表 XML 被序列化，其他内部条目按未压缩内容字节复制。

编辑使用原子临时输出和新的目标路径，不原地修改 PPTX。`edit --after` 与 `create --output` 均在保存或创建分派前，使用解析路径和 `Path.samefile` 检查目标与受保护输入的实际文件身份：`edit` 保护源 PPTX 与作者编辑指令；`create` 保护计划、模板、`starting_deck`/`source_pptx` 及实际有路径值的 `slide.figure.path` 素材。`--force` 仅用于有意识地替换与来源、证明和指令均不同的普通既有输出，不解除这些输入及其别名保护。编辑报告及其 `.tmp` 临时报告路径仍在创建候选稿之前预检；`verify`、`inspect`、`audit-result` 与 `create` 的报告及临时报告也在写入前执行同类保护，不能把已知冲突推迟到候选稿生成之后。最终原生证明的路径及其已存在别名不得指向源 PPTX 本身。

## 原生重开与显示标签证明

### 两次独立调用

`windows_office.py chart-check` 是实际原生核验入口，不是文件解析替身。`point_index` 是从 XML 检查派生的零基索引，工作表和单元格来自实际绑定。第一次必须在编辑前读取源稿；CLI 为向后兼容仍使用 `--new-value` 参数名，此处显式传旧值 12：

```bash
python "$SKILL_DIR/scripts/windows_office.py" chart-check \
  /app/output/presentation.initial.pptx \
  /app/output/native-before-chart-proof.json \
  --slide 2 --chart-title "Exact chart title" --series "Exact series name" \
  --worksheet "Actual worksheet name" --cell B3 --point-index 1 \
  --new-value 12 --observe-only
```

保存并关闭候选稿后，第二次读取新值 15：

```bash
python "$SKILL_DIR/scripts/windows_office.py" chart-check \
  /app/output/presentation.edited.pptx \
  /app/output/native-chart-proof.json \
  --slide 2 --chart-title "Exact chart title" --series "Exact series name" \
  --worksheet "Actual worksheet name" --cell B3 --point-index 1 \
  --new-value 15
```

若要求精确 `15%`，在指令的 `chart_values[0].expected_label` 和 FINAL 命令末尾同时给出完全相同的 `15%`。BEFORE 不得带 `--expected-label`；该参数组合在启动 Office 前被拒绝。最终报告路径必须是新报告，不能与所读 PPTX 相同或成为其已存在别名。

### v2 证明语义

实际 schema 为 **`pptx-guard-native-chart-proof-v2`**。证明至少核对/记录：`source`、`source_sha256_before_read`、`source_sha256_after_read`、`source_unchanged_after_reopen`、`observation_only`、`expected_value`（保留报告所存储形式）、`expected_label`、`selected_categories`、`selected_categories_readable`、`series_values`、`series_snapshots`、工作表/单元格、`presentation_application` 与 `workbook_application` 的实际应用元数据、`display_label` 和 `checks`。每份 BEFORE/FINAL 证明的这两个应用对象均须含非空字符串 `name`，以及不超过 64 字符且由 2–4 个数字点分组件构成的字符串 `version`；本轮实际值 Microsoft PowerPoint / Microsoft Excel 与 12.0 仅是后端返回值，不要求 Microsoft 或固定 12.0，其他兼容实际提供者的合格值也可通过格式校验。上述字段缺失、为 `null`/空白/整数，或版本为单组件 `12`、`bogus`、其他畸形/超长字符串时失败关闭；其余包及渲染项通过时默认保留结构化 `partial` 并非零退出，绝不能九项全通过。

- **BEFORE**：是新的原生 PowerPoint 只读重开源稿的独立 CLI 调用，`observation_only=true`、`label_check=observed_only`、`expected_label=null`、`checks.display_label_matches=null`。`expected_value` 和读回目标是旧数值；同时记录旧 `DataLabel.Text`、所有系列的名称/值/标签/分类，但不声称旧标签等于未来新值。
- **FINAL**：是候选稿保存关闭后的另一次独立调用，`observation_only=false`、`status=passed`，路径与两组哈希严格对应候选稿。目标工作表、原生系列点和缓存检查均须等于新值，`checks.display_label_matches=true`，并记录满足上述条件的实际应用元数据。

默认 FINAL 标签仅在不带 `expected_label` 时按有限十进制与新值等价。带精确标签时，实际 `DataLabel.Text` 必须逐字符匹配；百分号、单位或其他格式化数字文本不会被静默转换为数值后放行。静态注释不会因数据订正而被自动重写。

COM 定位按实际放映页、唯一原生图表标题和系列名执行。`Chart.ChartData.Activate()` 成功后读取工作表值、`Series.Values`、`Series.XValues` 和各点 `DataLabel.Text`。`fresh_process_readonly_reopen` 表示新的 CLI 调用，不保证新建 Office 主进程。激活的内嵌工作簿是内存对象，`workbook_read_only=false` 并不单独证明源文件被写；文件保全依赖不保存关闭和 PPTX 读前/读后哈希一致。

缺失、损坏、模式错误、定位/哈希不一致或原生值/标签不合格的报告均不能算通过。观察证明作为 FINAL、FINAL 含未声明精确标签、格式化数值字符串无效等情形必须失败关闭；验证器应返回结构化 `partial` 报告，而不是出现未捕获的 `Decimal`/`AttributeError` 异常后形成误导性结果。

## 输出和可追溯性

运行期建议结构如下；实际文件名服从案例契约。二进制产物只在运行时生成，不属于文本 Skill 提交包。

```text
/app/output/
├── presentation.initial.pptx
├── presentation.edited.pptx
├── evidence-map.json
├── change-records.json
├── native-before-chart-proof.json  # 图表请求的 BEFORE v2 观察证明
├── native-chart-proof.json         # 图表请求的 FINAL v2 证明
├── render-verification.json
├── source-manifest.json
├── environment.json
├── run-log.md
├── result.json
└── renders/
    ├── initial/  # actual PDF, slide-001.png ..., render.json
    ├── edited/   # actual PDF, slide-001.png ..., render.json
    └── diff/     # target before-after and pixel-difference images
```

`source-manifest.json` 记录每个真实输入的相对路径、字节数和 SHA-256；不要记录或上传凭据。`environment.json` 记录 Python、创建后端、渲染器、Pillow 与可用字体，不声称未检测的软件版本。

页级证据映射建议按 `slides[]` 组织：

```json
{
  "slide": 2,
  "role": "result",
  "claim": "source-supported claim",
  "content_items": [
    {
      "item": "exact value or statement used on slide",
      "kind": "source_observation",
      "source": {"file": "paper.pdf", "page": 6, "section": "Results", "figure_or_table": "Table 2"},
      "locator_detail": "row and column, supplementary field, or verbatim phrase",
      "uncertainty": null
    }
  ],
  "visuals": [{"file": "actual-figure.png", "source": "paper.pdf p.6 Fig. 3", "transform": "aspect-ratio preservation only"}],
  "speaker_notes_status": "written"
}
```

`kind` 可取 `source_observation`、`computed_from_supplied_data`、`interpretation`、`task_requirement`、`missing`。计算项另记录脚本、公式、输入字段及精度；解释项不得写成原文结果。未能定位的来源不能以 `page: 0`、虚构 DOI 或自行补全的标题代替。

## 平台结果契约

`result.json` 必须直接保留原案例 `output_contract` 要求的全部字段，增补 `case_id`、`status`、来源、输出路径、不确定性和修改记录时不得删除或改名原字段。审计器识别 `fields` 对象、JSON-Schema 风格的 `properties/required`、`required` 列表、字符串数组和“字段名—字符串说明”对象；其他结构返回失败并提醒人工映射，防止静默丢掉未知字段。

| 状态 | 必要条件 |
|---|---|
| `completed` | 可编辑 PPT、约定页数与备注、科学内容核对、证据映射、真实 PDF/PNG、目标修改、非目标页检查、要求的原生验证和人工目标页复核全部完成 |
| `partial` | 有可用的部分结果，但材料、模板、创建后端、字体、渲染或任一必需验证未完成；逐项说明影响 |
| `failed` | 不能生成有效主产物，或缺少事实来源导致主任务不可继续 |

视觉检查须写入 `run-log.md`：实际查看了哪些页，发现何种裁切、遮挡、字体替换或图注问题，如何修复，哪一版是最终稿。不得仅复制 `status: rendered` 作为目视检查结论。

## 差分判定与九项验证

`edit` 逐个复制原 PPTX 部件的未压缩内容。文本请求只序列化目标页和明确请求的备注页；图表请求只序列化实际图表 XML 及内嵌 XLSX 中的目标工作表，并重打包这个 XLSX。完整保存不依赖 Office 整册另存，避免其关系编号或嵌入部件重命名掩盖无关变化。包级报告列出新增、删除、变化及未变化部件。

纯文本/备注请求仍为 `pptx-guard-verification-v1` 的六项检查。图表请求为 `pptx-guard-verification-v2`，必须同时具备 `--native-before-chart-proof` 与 `--native-chart-proof`：

| 序号 | 检查名 | 判定范围 |
|---|---|---|
| 1 | `same_slide_count` | 页数不变 |
| 2 | `only_allowed_package_parts_changed` | 只允许实际 chart XML 与绑定 XLSX 改变，无新增/删除部件 |
| 3 | `requested_text_applied` | 文本选择器及替换检查；纯图表请求仅因空文本集合而成立 |
| 4 | `target_render_changed` | 目标页真实渲染发生变化 |
| 5 | `non_target_renders_pixel_identical` | 非目标页逐像素相同 |
| 6 | `all_render_dimensions_unchanged` | 各页图像尺寸不变 |
| 7 | `embedded_worksheet_and_value_cache_updated` | 选点前后重新绑定同一图表/工作簿，目标工作表和值缓存等于新值，包范围符合要求 |
| 8 | `native_reopen_display_label_and_workbook_verified` | BEFORE/FINAL 两份 v2 证明的模式、实际路径/哈希、应用元数据、目标值、标签和只读重开保全均有效 |
| 9 | `unselected_native_chartstate_unchanged` | 按原生集合顺序比较全部系列的名称、值、标签和分类；仅豁免选定点值/标签，并检查选定系列其他点及全部分类 |

九项全为 `true` 才能 `passed`。缺失或无效的第八/第九项证据会保留 `native_proof_validation` 和 `native_chartstate_comparison` 细节；当包及渲染项通过而原生项失败时，报告为 `partial` 并非零退出。观察证明单独使用、格式化数字比较无效或缺失快照都不得伪造 `completed`。第九项按集合顺序检查系列名称和数量，值采用有限十进制比较，标签/分类按捕获类型和字面值比较；不得用重排系列或吞掉缺失证据使比较通过。

包级白名单只能限定部件范围，不能证明目标部件内部所有对象或原生显示状态不变。文本整理须保留未选命名对象、表格、组合形状及备注占位符；图表还须依据原生 BEFORE/FINAL 快照检查同图表系列状态，并核对同页表格、独立工作簿控制图和工作簿其他内部条目。独立审计可做规范 XML 比较，只允许豁免一个工作表值、一个值缓存点及本就存在的该点标签缓存，禁止通配屏蔽整个系列、坐标轴或样式。原生快照覆盖其记录字段，不证明所有 XML 对象或所有 Office/查看器普遍未变。

渲染比较采用同一轮、同一应用及相同后端/导出参数的 PowerPoint 源稿控制和候选稿。非目标页保持零像素差异，目标页仍须人工查看裁切、重叠和科学内容。一个未改变且 SHA-256 不变的源 PPTX 在本机不同时段也曾出现像素差异；早期异常和失败报告须保留，重新取得匹配控制而不放宽阈值。原因未隔离时不得把差异归因于编辑器，也不得删除失败 diff。

## 依赖、环境与支持边界

- Python 3.10+：必需；本轮本地实际为 3.12.14。
- Pillow：真实像素 diff 必需；本轮为 12.3.0。缺失时明确失败，不以文件名或大小相似代替。
- Windows PowerPoint/Excel COM：`chart-check` 的原生工作表、系列和标签读回需要它。本轮使用 pywin32 312，COM 实际返回名称为 Microsoft PowerPoint / Microsoft Excel，版本均为 12.0；不据此推断未核实的具体发行版。
- `python-pptx` 1.0.x：非 Windows 创建和显式模板适配使用；本轮为 1.0.2。图表字面订正不通过该库重建全稿。
- LibreOffice 与 `pdftoppm`：保留为非 Windows 实际导出路径，但本轮未完成 LibreOffice 验证，也未完成 WPS 验证；任何导出器都不能代替兼容 Excel/PowerPoint 的原生图表读回。

PowerPoint 桥接负责原生标题、正文、证据文本框、备注及原图插入。`python-pptx` 路径按名称选择版式、按占位符 ID 填充并写入备注。缺少槽位时显式报错或选择有记录的替代槽位，不删除母版、不静默退回默认模板。显式模板中已经存在普通页面时，脚本要求调用者决定是否保留；局部改编应走 `edit` 工作流。

仅对已解析的引用形态和字面数字目标作能力主张，不推断所有 Office 版本、其他图表类型、自动工作簿重算、任意标题解析或压力工作簿均有相同行为。静态自定义标签、复杂扩展字段、外部链接、旧式工作簿、目标公式/共享公式、分散引用、共享工作簿及需要完整多级路径的分类不在当前完成范围内。

## 已知限制与失败处理

| 情况 | 处理 |
|---|---|
| 论文或数据缺失 | 不填造内容；保存可复用页面骨架与 `partial` 结果，列出缺失影响 |
| PDF 是扫描件或解析为空 | 渲染后 OCR/目视复核；无法识别的数值标为无法确认，不按印象补全 |
| 图源只有位图 | 优先引用原图；未提供原始数据时不声称精确重绘 |
| 模板槽位不足 | 记录缺槽位置，使用有依据的可编辑槽位或运行时 Office API，检查继承和版心后再导出 |
| 字体缺失 | 检查实际导出字体与替换情况；选择可用兼容字体重渲染，不空称“已嵌入” |
| 编辑旧文本/选择器不唯一或不匹配 | 不生成编辑稿；重新 `inspect`，修改锚点后再执行 |
| 新增/替换图片、改变表格结构或动画 | 精确文本编辑器不处理；在副本上明确实现并重新界定验证范围 |
| 图表标题、系列或分类歧义 | 不执行编辑；使用实际标题/`shape_name` 限定，不取相似标签或第一个对象 |
| 外链、旧式/缺失工作簿、非支持引用、非数字目标、目标公式、陈旧缓存、非法索引、`new == old` | 非零拒绝，无新 PPTX/编辑报告，源字节不变；不得把 `inspect.supported` 当作安全许可 |
| 直接其他系列范围重叠、自身标签源重叠或另一图表共享工作簿 | 写出前拒绝，无新 PPTX/编辑报告；本版不自动拆分共享数据 |
| 工作簿间接公式改变未选原生状态 | 可以有候选稿，但第九项失败，验证 `partial` 且非零；包白名单不能覆盖该失败 |
| BEFORE/FINAL 缺失、模式/路径/哈希/应用/值/标签不符 | 原生证据失败关闭，不能作为 `passed`；符合其余项时保留结构化 `partial` |
| 渲染不可用或控制不可重复 | 保留可编辑 PPT、失败 diff 和检查报告，状态降级，不声称渲染比较通过 |
| 非目标页有差异 | 回到初始稿定位原因，不删除 diff 或放宽零像素条件 |
| 目标页无明显像素变化 | 检查目标修改和渲染器；包级改值不能替代视觉变化证据 |

## 交付审计清单

1. **来源与请求**：指令来自实际材料，新旧值、分类类型和唯一选择器明确；若要求精确标签，指令与 FINAL CLI 的 `expected_label` 完全一致。
2. **BEFORE/FINAL**：两份均为独立生成的 v2 证明；BEFORE 用旧值且 `observation_only=true`，FINAL 用新值且 `observation_only=false`，路径、哈希和应用元数据对应各自实际 PPTX。
3. **结构写入**：PPTX 仅有目标 chart XML 与实际 XLSX 改变；XLSX 内只有目标工作表被编辑，目标单元格、值缓存和已有索引标签缓存之外无获准写入。
4. **原生非干扰**：第八、九项及另六项均为 `true`；未选系列、选定系列其他点和分类的证据完整，间接公式影响没有被包白名单掩盖。
5. **对象与包审计**：同页表格及未选 PPTX 部件保持原字节；独立工作簿控制图有相应包和原生证据。不得把系列快照扩张为所有 XML/软件的普遍保证。
6. **真实渲染**：源稿和候选稿来自同一轮匹配后端/参数，非目标页零像素差异，目标页前后图已人工检查；早期失败和源渲染波动记录仍保留。
7. **旧契约与交付**：文本/备注仍为 v1 六项检查，未与图表请求混合；原 `output_contract` 字段、证据台账、日志、不确定性和真实状态完整。
8. **支持声明**：按上述 v2 条件记录实际运行时与应用元数据，不推断未测试的 Office 版本、WPS、LibreOffice、图表类型或工作簿重算行为。
