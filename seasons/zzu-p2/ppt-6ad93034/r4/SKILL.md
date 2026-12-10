---
name: academic-ppt-evidence-editor
description: 从真实论文、研究记录、模板或起始 PPT 生成可编辑学术演示，按明确指令局部修改指定页面，或按来源只订正原生图表指定系列的一个数值点；保留逐页证据、嵌入数据一致性、未选原生图表状态、备注和真实差分。适用于论文转 PPT、模板适配、单页内容修订、图表数值订正与版本复核，不用于没有演示文件交付物的纯文稿润色或文献综述。
---

# 学术 PPT：证据链、局部编辑与真实渲染复核

## 目标与边界

将一个学术主张安排到正确页面，使关键数字、图注、来源和备注能够回到原始材料；生成后若要求修改某页，只改认可的对象，并以 PPTX 包级差分、必要的原生应用读回和真实页面渲染共同核对修改范围。

本技能不负责创造科研结果、按领域常识补数据、用生成式图像替代原始证据，或开发演示软件。脚本提供原生标题/正文/证据页生成、精确文本与备注局部替换、已绑定原生图表的单点数值订正、Office 重开与导出、逐页像素比较和结果契约审计。复杂矢量图重绘、任意形状几何重排及视频/动画编辑须显式另行实现并验证，不能声称本入口已覆盖。当前 Guard `VERSION` 为 **1.3.0**。

## 入口和运行条件

把包含本文件的目录记为 `SKILL_DIR`；官方周题中是 `/skills/weekly-skill`。脚本均从该目录定位，不依赖调用时工作目录。

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" --help
```

- `inspect`：按实际放映顺序列出页面、可编辑文本、形状选择器、备注形状和母版/版式/主题哈希；列出原生图表标题、系列、分类、可解析的缓存点及嵌入工作簿绑定。`supported` 是基础解析结论，不保证工作簿可安全编辑，也不代替编辑时的单元格类型、旧值和直接共享范围检查。
- `create`：由页级 JSON 计划创建 PPTX。Linux 使用 `python-pptx` 1.0.x。Windows 也可用已安装的 PowerPoint 和 pywin32，经随附的 Python 后端生成。显式模板优先用 `python-pptx`，以便真实继承母版和版式。
- `render`：用 PowerPoint，或 LibreOffice + `pdftoppm` 导出真实 PDF 与逐页 PNG；成功退出不等于版式无误。
- `edit`：精确替换目标页指定形状的旧文本，可同步改已有备注正文；也可按图表标题、系列与分类只改一个数值点，并同步实际嵌入工作表和数值缓存。图表请求与文本/备注请求分开执行。拒绝原地修改，默认不覆盖已有输出。
- `verify`：核对所请求的局部变化、获准的 PPTX 包部件、目标页图像及其余页像素一致性。文本/备注保留六项检查和 v1 报告；图表使用 v2 报告及九项检查，必须同时提供源稿观察证明和候选稿最终证明。
- `audit-result`：核对 `case_id` 和可识别的原 `output_contract` 字段；不自动发明契约替代字段。

Python 3.10+。`inspect`、`edit`、图表绑定和包级 diff 只用标准库；像素差分需要 Pillow。非 Windows 创建需要 `python-pptx`。随附的 `windows_office.py chart-check` 需要 pywin32 与兼容的 PowerPoint/Excel COM 接口，**只供实际原生重开核验**，不以 LibreOffice 导出替代工作表和标签读回。优先使用题面 `environment/resources.yaml` 已声明的运行时工具；若依赖缺失且运行环境允许，在 `/app/work` 下的隔离环境中安装，不更改系统环境，并记录真实版本。无创建或渲染后端时仍可保存可编辑文件和结构化部分结果，但状态必须为 `partial` 或 `failed`，不得写渲染通过；图表任务缺少合格原生证据时必须保持 `partial`。

通用方法见 [references/method.md](references/method.md)，最小合成调用见 [references/example.md](references/example.md)。

## 执行流程

### 1. 先固定任务契约和事实来源

官方案例中，先读实际 `/input/case.json`、`task.md`、可获得的 `environment/resources.yaml` 及列出的原始论文/附件。记录：

- `case_id`、原始 `output_contract`、受众、语言、时长、页数、交付文件名与模板约束；
- 实际 PDF、数据表、图片、模板和起始 PPT 的相对路径与 SHA-256；
- 是新建、套用模板、在起始稿上改编，还是仅修改指定页；
- 明确指定修改的页号、原始内容、目标内容、引用版本及是否涉及备注。

以实际材料为准，不从文件名或错误的领域标签推断研究内容。源文件不存在、存在但无法解析、位置无法判断是三种不同问题，分别写入 `uncertainties`。先保存源清单与一份诚实的 `result.json` 部分结果，再开始耗时制作。

### 2. 建立证据台账和页序计划

论文 PDF 用可用的真实解析器读取；必要图页直接渲染并查看。每个关键结论至少记录来源文件、PDF 页、章节、图/表编号或数据字段，以及应保留的数值精度、区间、单位、组和条件。区分原文观察、基于原始数据的计算、解释和未知项。

页序服从受众和时长，而不是照搬论文目录。一般为研究问题与缺口、设计/数据、主要结果、机制或次要结果、局限与结论；综述按主题综合，理论稿保留假设与推导边界。每页写入页级计划：

| 字段 | 必须决定的内容 |
|---|---|
| `role` | 封面、问题、方法、结果、局限、结论等叙事角色 |
| `claim` | 本页唯一可被证据支持的中心主张；标题优先表达发现而非“结果” |
| `bullets` | 支撑主张的必要条件或 2–5 条短要点，禁止摘要式长段落 |
| `figure` | 原图、原始数据重绘图或其精确占位槽；无素材时明确缺图，不造曲线 |
| `evidence` | 当前页各主张对应的文件与页/节/图/表/字段 |
| `speaker_notes` | 按分配时间讲述的顺序、必要限定和图读法，加入页面未容纳的来源 |

只保留对照和结论所需的方法细节。数字与论文一致，不“美化”取整；不确定性和不理想结果一并保留。先保存页级证据映射 `evidence-map.json`，没有来源的页面明确标为结构页或任务声明页，不伪造引用。

### 3. 从真实模板/起始稿生成可编辑 PPT

若提供起始 PPT，复制为 `/app/output/presentation.initial.pptx` 并在副本上组织初稿；原始输入只读保留。若提供模板，使用真实母版/版式及占位符，不将整页栅格化为背景，不绕开模板重造主题。每页完成后应有可编辑文本、表格或原生图形；论文位图原图可以作为图片保留，但标题、主张、图注与来源必须可编辑。

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" create \
  --plan /app/work/page-plan.json \
  --output /app/output/presentation.initial.pptx \
  --out /app/work/initial-inspection.json \
  --template /path/only/when/case/provides/template.pptx \
  --backend python-pptx
```

无显式模板时省略 `--template`。Windows 空白稿可用 `--backend powerpoint`，使用 pywin32 的 Windows 后端会创建原生标题、正文、证据文本框与备注。复杂模板槽位不足、需要表格绑定或专门图形布局时，在当前页级计划下使用运行时的 Office 库编写明确槽位映射，不强行换用默认模板。所有新增文件保存到实际输出目录，不能只写制作说明。

图表处理遵守来源：原图等比缩放，不拉伸、不裁掉坐标轴、图例和误差线；从提供的数据重绘时，保存脚本、输入字段、单位和图注映射。图中无原始数据可核验时不“数字取点”补造精确值。

### 4. 在编辑前完成初始导出和自检

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" inspect \
  --pptx /app/output/presentation.initial.pptx \
  --out /app/work/initial-inspection.json

python "$SKILL_DIR/scripts/pptx_guard.py" render \
  --pptx /app/output/presentation.initial.pptx \
  --outdir /app/output/renders/initial
```

核对页数、页序、每页中心主张、备注、模板继承和证据映射。逐页查看真实 PNG，检查字号可读性、中文/希腊字母/上下标、文字溢出、图片裁切、页脚遮挡、重叠和字体替换。保留 PDF 与 PNG；记录实际渲染器、字体发现及替代信息。自动几何检查只作提示，不能替代视觉检查。

### 5. 用实际对象锚定一页修改

文本/备注请求先用 `inspect` 读取目标页及其 `notes_shapes`，根据实际 ID/名称建立编辑单。不要假定备注正文总是 ID 2；备注页也含幻灯片图像占位符。原生图表请求则按下方第 5.1 节，由标题、系列、分类和数值来源定位，不要求作者预提供对象 ID。

```json
{
  "case_id": "actual-case-id",
  "slide": 2,
  "reason": "用户指定修改及本次采用的新源版本",
  "source": {"file": "actual-source.pdf", "page": 7, "locators": ["Table 2"]},
  "changes": [
    {
      "shape_id": 3,
      "shape_name": "SupportingPoints",
      "old": "source-verified original text",
      "new": "reviewed replacement text",
      "expected_occurrences": 1
    }
  ],
  "notes_changes": []
}
```

形状 ID 和名称可同时给出以加强约束，也可只给其一；选择器必须恰好命中一个形状。名称在重复标签中不唯一时，按实际 ID 消歧，不能默认取第一个；同页另一个同名对象、表格单元格和组合形状子对象都必须保持原状。

`old` 只在选定形状的一个段落的连续文本片段内匹配约定次数。同一词仅因字体变化拆成多个 `a:r` 时，仍可以跨 run 替换，其他 run 的样式保持不变。手动换行 `a:br`、制表符 `a:tab` 和段落边界都不能吞并：例如 `Annual` + 字体 A + `Rate` + 字体 B 可匹配 `AnnualRate`，而 `Annual` + `a:br` + `Rate` 是两行文本，不得匹配。`inspect` 将手动换行和制表符分别显示为 `\n` 和 `\t`，应先据此确认可见边界。若确实需要分别修改两行，逐行指定可见文本，不用空格归一化或删除换行来放宽匹配。

跨段落文本重写、图表重建、截图更新或新增媒体不属于这个入口。图表数值订正按第 5.1 节处理，不能用整页替换或全局数字替换实现；其他结构操作须另行用可编辑对象完成，并重新界定 diff 白名单。

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" edit \
  --before /app/output/presentation.initial.pptx \
  --after /app/output/presentation.edited.pptx \
  --instruction /app/work/edit-instruction.json \
  --out /app/output/change-records.json
```

不得用 `--force` 绕过来源保护；“旧文本不匹配”、页号越界、选择器多匹配和目标备注不存在均须先纠正指令。编辑器按未压缩内容字节复制其他包部件，只重写目标页及指定的已有备注 XML，保留母版、版式、主题、媒体和其他页面。

### 5.1 原生图表指定系列的单点数值订正

作者可只给准确图表标题、系列名、分类名、旧值、新值及修订来源。先运行第 4 节的 `inspect`，确认实际命中关系和原生图表类型；同名/相似标题、系列或分类不得由编辑者擅自近似匹配。缓存点索引、工作表和单元格是定位结果，不作为作者先验输入，也不预填图表 ID、工作簿文件名或缓存索引。

```json
{
  "case_id": "actual-case-id",
  "slide": 2,
  "reason": "按给定修订表校正一个数值点",
  "source": {"file": "source-revision.csv", "locators": ["实际图表标题", "实际系列", "实际分类"]},
  "changes": [],
  "notes_changes": [],
  "chart_values": [
    {
      "chart_title": "实际图表标题",
      "series": "实际系列名",
      "category": "实际分类",
      "old": 12,
      "new": 15,
      "expected_occurrences": 1
    }
  ]
}
```

`chart_values` 必须且只能包含一个数值请求；本调用不再混合 `changes` 或 `notes_changes`。可用实际 `shape_name` 对同名图表作额外消歧。若要求精确显示文本，另给非空 `expected_label`，例如 `15%`；该字段必须与最终 `chart-check --expected-label` 完全一致。编辑前先按第 5.2 节取得 BEFORE 观察证明，再使用同一个 `edit` 命令保存到新的 `--after` 文件。

定位、验证和写入遵守以下边界：

1. **唯一定位**：图表标题、系列标签和分类均须按各自类型精确命中。标题选择会跳过同页不含图表关系的表格等 graphic frame，不会把表格当作同名图表。字符串及可唯一解析的单级 multilevel 字符串分类是字面标识，`01` 不匹配 `1`；只有实际 `numRef/numCache` 分类允许有限十进制等价。因此真实数字源可让 `2025.0` 命中数值 `2025`，原主用例的 `strRef/strCache` 分类 `2025` 却不能由 `2025.0` 命中。
2. **实际绑定**：沿原生图表关系及 `externalData` 找到实际内嵌工作簿，不假定工作簿名、工作表名或固定 Chart 1。数值须为 `numRef/numCache` 的字面矩形引用；分类支持 `strRef/strCache`、`numRef/numCache` 或可唯一解析的单级 multilevel 字符串缓存。公式可含带引号且有空格的工作表名；外部链接、旧式或缺失工作簿、分散区域和无法映射的引用均拒绝。
3. **原值与类型**：只订正字面值数字单元格。目标值单元格不得含公式或共享公式标记，类型须为 `n` 或省略；工作表、缓存和请求旧值按有限 `Decimal` 比较一致。布尔/字符串/错误单元格、非有限值、布尔或负点索引、越界索引、陈旧缓存和 `new == old` 均拒绝，不生成候选稿或编辑报告。
4. **直接范围隔离**：在解析目标工作表、缓存和分类一致性之后、写入之前，拒绝其他系列的直接公式范围覆盖目标单元格（值或分类），也拒绝选定系列自身的值/分类或系列名共用目标源而导致标签被改。另一个原生图表关系若指向同一工作簿，同样拒绝；本版不编辑共享工作簿。此类直接范围拒绝发生时源字节不变，且无新 PPTX 或编辑报告。使用各自独立工作簿的相关图表则可保留，但仍须包级和原生证据。
5. **有限写入**：只替换选定工作表字面单元格、对应值缓存点，以及该点已有的索引型 `c:dLbls/c:numCache`。不把静态自定义文本改成数值数据，不用 Office `SaveAs` 重建图表或工作簿，不更新其他单元格、样式或关系。PPTX 中只允许选中的 chart XML 和实际 XLSX 改变；XLSX 内除目标工作表这一项 XML 编辑外，其余内部条目按未压缩内容字节保留。
6. **新目标和路径保护**：通过临时文件写到新目标，不原地编辑 PPTX。`edit --after` 与 `create --output` 均在保存或创建分派前通过解析路径及 `Path.samefile` 检查实际文件身份：`edit` 保护源 PPTX 和作者编辑指令，`create` 保护计划、模板、`starting_deck`/`source_pptx` 及实际有路径值的 `slide.figure.path` 素材。`--force` 只允许有意识地替换与来源、证明和指令均不同的普通既有目标，永远不能覆盖这些受保护输入的别名；报告及 `.tmp` 临时报告路径仍受保护，既有报告预检仍在候选写入前完成，最终原生证明路径及其已存在别名也不得指向源 PPTX。

工作簿中的间接公式依赖不一定在编辑前被发现，候选稿可能已经写出；这不能视为完整通过。BEFORE/FINAL 原生快照必须比较同图表的未选系列、选定系列非目标点和全部分类，发现连带的值或标签变化时，第九项检查失败，验证为 `partial` 且非零。包级白名单和原生系列快照都不等于对所有 XML 对象、所有 Office/查看器或所有工作簿重算模型的普遍保证。

### 5.2 图表订正的 BEFORE/FINAL 原生证明（两次独立调用）

`pptx-guard-native-chart-proof-v2` 需要两份分别生成的证明。`point_index`、工作表和单元格从实际 `inspect`/`edit` 报告取得，不要求作者提供对象 ID。以下第一条在**编辑前**对源稿执行；为兼容旧 CLI，值参数仍名为 `--new-value`，此处必须显式传**旧值 12**，不是未来新值：

```bash
python "$SKILL_DIR/scripts/windows_office.py" chart-check \
  /app/output/presentation.initial.pptx \
  /app/output/native-before-chart-proof.json \
  --slide 2 --chart-title "实际图表标题" --series "实际系列名" \
  --worksheet "实际工作表名" --cell B3 --point-index 1 \
  --new-value 12 --observe-only
```

BEFORE 是一次新的 CLI 调用，对源稿执行 PowerPoint 只读重开，记录 `observation_only=true`、`label_check=observed_only`、`expected_label=null`、`checks.display_label_matches=null`，以及实际旧工作表值、旧目标标签、全部系列的值/标签/分类。`--observe-only` 与 `--expected-label` 会在启动 Office 前被参数检查拒绝；不要把未来新标签传给 BEFORE，也不要把观察证明冒充 FINAL。

编辑完成并关闭已保存候选稿后，第二次独立调用读取**新值 15**：

```bash
python "$SKILL_DIR/scripts/windows_office.py" chart-check \
  /app/output/presentation.edited.pptx \
  /app/output/native-chart-proof.json \
  --slide 2 --chart-title "实际图表标题" --series "实际系列名" \
  --worksheet "实际工作表名" --cell B3 --point-index 1 \
  --new-value 15
```

FINAL 必须是 `observation_only=false`、`status=passed` 的新证明，源路径及读写前后 SHA-256 都对应本次候选文件；目标工作表值、原生系列点和显示标签均须满足请求。默认标签按有限十进制与新值等价。若指令含 `expected_label: "15%"`，只在 FINAL 命令末尾追加完全相同的 `--expected-label "15%"`，并要求实际 `DataLabel.Text` 逐字符等于 `15%`；格式化百分号或单位文本不会被静默当作普通数值通过。

两次调用均通过实际兼容 COM 应用读取 `Series.Values`、`Series.XValues` 和 `DataLabel.Text`。每份 BEFORE/FINAL v2 证明的 `presentation_application` 与 `workbook_application` 都必须包含非空字符串 `name`，以及不超过 64 字符且由 2–4 个数字点分组件组成的字符串 `version`；本轮实际后端返回 Microsoft PowerPoint / Microsoft Excel 与 12.0，但校验不要求 Microsoft 或固定 12.0，也接受兼容实际提供者返回的其他合格值。上述字段缺失、为 `null`/空白/整数，或版本为单组件 `12`、`bogus`、其他畸形/超长字符串时均失败关闭，默认形成结构化 `partial` 并非零退出，绝不能因此九项全通过。`fresh_process_readonly_reopen` 指新的 CLI 调用，不保证新建 Office 主进程。内嵌工作簿在内存中激活时 `workbook_read_only` 可为 `false`；文件保全由不保存关闭和 PPTX 读写前后相同哈希证明，而非断言 Excel 文件处于只读模式。缺失、格式错误、定位或哈希不一致的证明都不能算通过。

### 6. 重新真实渲染并执行差分

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" render \
  --pptx /app/output/presentation.edited.pptx \
  --outdir /app/output/renders/edited

python "$SKILL_DIR/scripts/pptx_guard.py" verify \
  --before /app/output/presentation.initial.pptx \
  --after /app/output/presentation.edited.pptx \
  --instruction /app/work/edit-instruction.json \
  --before-render-dir /app/output/renders/initial \
  --after-render-dir /app/output/renders/edited \
  --diff-dir /app/output/renders/diff \
  --native-before-chart-proof /app/output/native-before-chart-proof.json \
  --native-chart-proof /app/output/native-chart-proof.json \
  --out /app/output/render-verification.json
```

上列两个原生证明参数仅用于含 `chart_values` 的请求，而且**两者都必需**。纯文本/备注仍为 `pptx-guard-verification-v1` 和原六项检查；图表为 `pptx-guard-verification-v2`，九项依次为：

1. `same_slide_count`；
2. `only_allowed_package_parts_changed`；
3. `requested_text_applied`；
4. `target_render_changed`；
5. `non_target_renders_pixel_identical`；
6. `all_render_dimensions_unchanged`；
7. `embedded_worksheet_and_value_cache_updated`；
8. `native_reopen_display_label_and_workbook_verified`；
9. `unselected_native_chartstate_unchanged`。

九项必须全部为 `true` 才能 `passed`。第八项独立校验 BEFORE 与 FINAL 的 v2 模式、实际源路径/哈希、应用元数据、值和标签语义；第九项按原生集合顺序比较每个系列的名称、值、标签、分类，仅豁免选定点的新值和新标签。纯图表请求的 `requested_text_applied=true` 只表示空文本集合没有失败，不表示显示标签已验证。无效格式数字或缺失证据应形成结构化部分结果，不能产生未捕获异常后伪称通过；候选稿已写出但第九项失败时仍是 `partial`，不是 `completed`。

包部件范围不能证明目标 chart XML 内所有对象均未受影响，原生快照也只覆盖其记录的系列状态。仍需核对实际工作簿范围、其他图表的独立工作簿、同页表格/文本字节和获准的缓存点，不得宣称所有 XML、所有 Office/查看器或未支持图表类型普遍不变。

随后查看 `slide-XXX-before-after.png` 与全部修改页；自动 diff 通过不能证明目标页无裁切或科研表述正确。若修改器重新序列化了未授权页面、主题、页脚或媒体，验证失败，退回初始稿重做，不手工忽略差异。起始稿已有但本次未引入的问题，记录为预存问题而非本轮新增问题。

在同一轮、同一应用及导出参数下分别导出原稿控制和候选稿。本机曾观察到**同一个哈希不变的源 PPTX**在不同时段渲染也有像素差异；保留原失败的 diff，并以同一轮重新导出的未修改源稿作对照，不放宽非目标页零像素差异条件。若无法获得可重复的匹配控制，如实记录渲染差异，不把未排除的差异解释为无误改。

### 7. 交付可复核结果

按原 `output_contract` 的文件名与字段组织 `/app/output`，至少保留：

- `presentation.initial.pptx`、`presentation.edited.pptx`；
- 两版真实 PDF（在各渲染目录）及 `renders/initial`、`renders/edited` 的逐页 PNG；
- `renders/diff` 的目标页前后对比图与差分图；
- `evidence-map.json`、`change-records.json`、`render-verification.json`；图表订正另保存实际生成的 `native-before-chart-proof.json` 与 `native-chart-proof.json`；
- `source-manifest.json`（输入哈希）、`run-log.md`（实际命令、异常、修复及人工渲染检查）、`environment.json`；
- `result.json`：原契约全部字段、`case_id`、真实状态、主结果相对路径、证据位置、来源、结构化不确定性和修改记录。

状态规则：可编辑源文件、证据映射、真实导出、目标修改、必需的九项图表检查和人工目标页复核全部完成才用 `completed`；缺少必需材料、工具失败或验证未过时用 `partial`，并逐项说明缺失影响；不能产生有效演示文件或主任务无法继续才用 `failed`。不把本地测试结果、预算或评测分数写成平台成绩。

在原契约可识别时运行：

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" audit-result \
  --case /input/case.json \
  --result /app/output/result.json \
  --out /app/output/result-audit.json
```

无法识别的契约结构按原字段人工逐项映射，不能改名后运行审计冒充兼容。最后确认所有相对路径存在、输出可打开、无账号凭据，回复用户主文件、状态和明确限制。控制在 900 秒与模型请求预算内：初始可编辑稿、证据台账和部分结果须早于美化性迭代保存。
