---
name: academic-ppt-evidence-editor
description: 从真实论文、研究记录、模板或起始 PPT 生成可编辑学术演示，并按明确指令局部修改指定页面，保留逐页证据映射、演讲备注、真实导出件和修改前后差分；适用于论文转 PPT、模板适配、单页内容修订与版本复核，不用于没有演示文件交付物的纯文稿润色或文献综述。
---

# 学术 PPT：证据链、局部编辑与真实渲染复核

## 目标与边界

将一个学术主张安排到正确页面，使关键数字、图注、来源和备注能够回到原始材料；生成后若要求修改某页，只改认可的对象，并以 PPTX 包级差分和真实页面渲染共同证明修改范围。

本技能不负责创造科研结果、按领域常识补数据、用生成式图像替代原始证据，或开发演示软件。脚本提供原生标题/正文/证据页生成、精确文本与备注局部替换、Office 导出、逐页像素比较和结果契约审计。复杂矢量图重绘、任意形状几何重排及视频/动画编辑须显式另行实现并验证，不能声称本入口已覆盖。

## 入口和运行条件

把包含本文件的目录记为 `SKILL_DIR`；官方周题中是 `/skills/weekly-skill`。脚本均从该目录定位，不依赖调用时工作目录。

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" --help
```

- `inspect`：按实际放映顺序列出页面、可编辑文本、形状选择器、备注形状和母版/版式/主题哈希。
- `create`：由页级 JSON 计划创建 PPTX。Linux 使用 `python-pptx` 1.0.x。Windows 也可用已安装的 PowerPoint 和 pywin32，经随附的 Python 后端生成。显式模板优先用 `python-pptx`，以便真实继承母版和版式。
- `render`：用 PowerPoint，或 LibreOffice + `pdftoppm` 导出真实 PDF 与逐页 PNG；成功退出不等于版式无误。
- `edit`：精确替换目标页指定形状的旧文本，可同步改已有备注正文；拒绝原地修改，默认不覆盖已有输出。
- `verify`：核对新文本、旧文本消失、只有目标 XML/备注 XML 变化、目标页图像实际变化、其余页逐像素相同。
- `audit-result`：核对 `case_id` 和可识别的原 `output_contract` 字段；不自动发明契约替代字段。

Python 3.10+。`inspect`、`edit` 和包级 diff 只用标准库；像素差分需要 Pillow。非 Windows 创建需要 `python-pptx`。优先使用题面 `environment/resources.yaml` 已声明的运行时工具；若依赖缺失且运行环境允许，在 `/app/work` 下的隔离环境中安装，不更改系统环境，并记录真实版本。无创建或渲染后端时仍可交付已生成的可编辑文件和结构化部分结果，但状态必须为 `partial` 或 `failed`，不得写渲染通过。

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

### 5. 用“旧文本 + 形状”锚定一页修改

先用 `inspect` 读取目标页及其 `notes_shapes`，根据实际 ID/名称建立编辑单。不要假定备注正文总是 ID 2；备注页也含幻灯片图像占位符。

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

跨段落/图表重建、截图更新或新增媒体不属于这个简单入口，须另行用可编辑对象完成，并重新界定 diff 白名单。

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" edit \
  --before /app/output/presentation.initial.pptx \
  --after /app/output/presentation.edited.pptx \
  --instruction /app/work/edit-instruction.json \
  --out /app/output/change-records.json
```

不得用 `--force` 绕过来源保护；“旧文本不匹配”、页号越界、选择器多匹配和目标备注不存在均须先纠正指令。编辑器按未压缩内容字节复制其他包部件，只重写目标页及指定的已有备注 XML，保留母版、版式、主题、媒体和其他页面。

### 6. 重新真实渲染并执行双重差分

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
  --out /app/output/render-verification.json
```

六项检查必须全部为 `true`：页数不变，PPTX 包变化仅限获准部件，指定文本与备注已改，目标页真实图像变化，非目标页逐像素相同，所有页图像尺寸不变。目标页存在重复名称、表格、组合形状或其他重要对象时，还要逐项比较修改前后的对象 ID、文本及未选对象的 XML 结构：只有指令选中的对象才可改变；另两个备注占位符等未选对象也应保持。此项针对获准范围内 XML 部件内部的对象隔离，不能被包级白名单替代。未请求修改的备注部件内容字节必须保持一致。

随后查看 `slide-XXX-before-after.png` 与全部修改页；自动 diff 通过不能证明目标页无裁切或科研表述正确。若修改器重新序列化了未授权页面、主题、页脚或媒体，验证失败，退回初始稿重做，不手工忽略差异。起始稿已有但本次未引入的问题，记录为预存问题而非本轮新增问题。

### 7. 交付可复核结果

按原 `output_contract` 的文件名与字段组织 `/app/output`，至少保留：

- `presentation.initial.pptx`、`presentation.edited.pptx`；
- 两版真实 PDF（在各渲染目录）及 `renders/initial`、`renders/edited` 的逐页 PNG；
- `renders/diff` 的目标页前后对比图与差分图；
- `evidence-map.json`、`change-records.json`、`render-verification.json`；
- `source-manifest.json`（输入哈希）、`run-log.md`（实际命令、异常、修复及人工渲染检查）、`environment.json`；
- `result.json`：原契约全部字段、`case_id`、真实状态、主结果相对路径、证据位置、来源、结构化不确定性和修改记录。

状态规则：可编辑源文件、证据映射、真实导出、目标修改和非目标页复核全部完成才用 `completed`；缺少必需材料、工具失败或验证未过时用 `partial`，并逐项说明缺失影响；不能产生有效演示文件或主任务无法继续才用 `failed`。不把测试结果、预算或评测分数写成平台成绩。

在原契约可识别时运行：

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" audit-result \
  --case /input/case.json \
  --result /app/output/result.json \
  --out /app/output/result-audit.json
```

无法识别的契约结构按原字段人工逐项映射，不能改名后运行审计冒充兼容。最后确认所有相对路径存在、输出可打开、无账号凭据，回复用户主文件、状态和明确限制。控制在 900 秒与模型请求预算内：初始可编辑稿、证据台账和部分结果须早于美化性迭代保存。
