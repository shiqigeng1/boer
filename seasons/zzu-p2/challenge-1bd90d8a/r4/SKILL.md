---
name: sourcebound-scientific-figures
description: 从科研原表、论文或既有图稿生成和修订可编辑科学图表。Use for source-value charts, line/scatter/bar plots, uncertainty, time gaps, unit or point revisions and source-preserving SVG edits. Keep row-to-mark evidence, live labels, PNG/PDF and the case contract. Do not invent values or choose statistical tests.
---

# 从原表交付可编辑科研图

先看实际材料与工单。**第一版就交可打开的图、证据和 result.json**，最后一轮留给看图、改错和检查文件。图面科学结论由你回原文复核。工具通过只表示完成列出的机械检查。

## 先定范围

1. 读 `/input/case.json`、实际 task.md、附件与可用时的 environment/resources.yaml。确认 case_id，逐项抄下原 output_contract 的键、嵌套、类型、文件名、格式和数量。分清生成、重建、原位修改、前后对照与指定面板。领域标签不能代替原文。保留原件，工作文件在 `/app/work`，交付在 `/app/output`。开始就按原合同写有明确缺项的 partial result.json，持续补齐。**脚本不会替你写最终 result.json。**
2. 核准实体拼写、变量定义、单位与倍率、分组、排序、误差语义、样本量、显著性、排除规则、源版本及页/表/行号。用原始表格，不用展示用四舍五入值。先查空值、哨兵码、质量旗标、重复键和长宽表结构。没有授权不做统计、补零、平滑、推断单位或解释误差。未指定图型时，连续趋势用线，独立观测用点，分类量比较用零基线柱。
3. 运行目录可任意，文件路径优先绝对路径。Harbor 下设置 `S=/skills/weekly-skill`。先用实际文件跑 `python "$S/draw.py" /input/table.csv --inspect` 看列和原行。**不要另填数值 JSON 或转宽表**。若已有可编辑原件且要求保留，直接看下方原件修订。

## 一条命令从源文件出图

以下为自造接口示例。可在空工作目录跑，不能作为评测答案。

```sh
S=/skills/weekly-skill
mkdir -p /app/work /app/output
cd /app/work
printf 'group,hour,mass,lo,hi\nA,0,0,0,1\nA,2,4,3,6\nB,0,1,0,2\nB,2,7,5,8\n' > demo.csv
python "$S/draw.py" demo.csv --x hour --group group --y mass --unit mg \
  --xlabel 'Time (h)' --ylabel Mass --bounds lo hi --meaning 'Observed range' \
  --title 'Illustrative measurements' --case-id demo --source 'Synthetic v1' \
  --out demo-out
python "$S/verify.py" demo-out/figure
```

示例会得到 4 点、2 条连线、4 对端点。实际使用把文件、字段、说明换成真实材料，`--out` 默认 /app/output，`--stem` 默认 figure。同名拒写，调试用独立目录。输出包括可编辑分组和原生文字的 .svg、真实 .png 和 .pdf、.map.json（来源 SHA256、原行/列、系列、原值、有效值、单位变换、刻度、标记 ID、连接顺序、修改、字体、命令 argv 和版本）、.check.json（实际回读）。复跑用同一原件和 argv、换新输出目录。必要时按要求一起交付脚本和原表副本，勿交无关材料。

- UTF-8 CSV/TSV 用 `--header N --end M` 指定表头和最后一条数据起始物理行，默认从 1 到末尾。XLSX 用 `--sheet 名`，公式须另行核实重算。JSON 支持对象数组或 `--array 顶层键`，也可同时输入同构文件。重复 `--where 字段 原值` 取交集，保留原始定位。检查过滤后计数。若输入是论文、复合表头或特殊格式，保留转换脚本、原件哈希和逐行回指表，以 ID 合并进交付证据，不能只给中间表行号。
- 默认 `--kind line`，也可 scatter 或 bar。长表选 `--group 分组列 --y 量值列`，宽表用 `--y 列1 列2 --ylabel 共有量名`，必须同量纲。系列键为原组值或宽表列名，`--legend 键 显示名 --color 键 '#14658C'` 可逐系列指定。独立重复点用 scatter，不要误连。折线 x 须递增，仅确认排序合理后加 --sort。分类柱按首次出现顺序，缺柱需解释。多于 8 系列或 5000 点请按科学分组分面。重合点不偏移，详见 coincident 和 marks，密集区域另交局部图或数值表。
- 只指定一种误差模型，`--error 幅度列` 表示正负距离，`--bounds 下界列 上界列` 表示绝对端点。配 `--meaning '原文定义'`，仅支持单 y，可分组。若只有上下界但未说明统计意义，照实称源上下界，不能擅称置信区间。独立核对两端和柱底。
- 缺测默认拒绝。确认后 `--gap --missing NA` 断线，--missing 可重复；没给完整采样网格时无法识别消失的行。ISO 日期用 `--dates 起日 末日 --step 1` 声明含首尾的日程。核对原文后可用 `--gap --flag 标志列 正则 说明` 将命中的非空记录移到轴下状态条，不作数值，核对命中数与图注。空单元、整行缺失、限定观测和数值零须分开。
- `--mm 180 110 --dpi 300 --size 9` 是默认毫米宽高、PNG 分辨率和基准字号。--font 指已安装字体家族，--transparent 透明底。--xlabel 写完整横轴，--ylabel 写量名，--unit 单独写纵轴单位。--title、--note 单行。--labels 1 表示逐点显示一位小数，仅用于稀疏图。--rotate 30 旋转横轴标签。--xlim、--ylim 各跟两数，--xticks、--yticks 各跟一串递增数值，--xscale log 或 --yscale log 只限正数，--zero 让纵轴含零。坐标刻度填显示单位的实际值，不要先取对数再用 log 轴。保留必要的单位倍率、语种和大小写。

## 修改时保护原件

**数据修订**用同一原表和绘图命令，加 `--edit 'line:3' mass 4 5 --reason '示例工单第2项' --to g --factor 0.001 --stem revised`。这会先断言原单位旧值，改指定 y 单元，再将全体中心和绝对端点按 y′ = k y + b 转换（--offset 默认 0，误差距离只乘 k）。示例目标值为 0.005 g。单位换算必须有依据，工具不做量纲推理。定位从 map 的 row 复制，CSV 为起始物理行，XLSX 为 工作表!行，JSON 为指针，多文件再加文件名#。比较前后按 row + field 对齐，逆变换核实未获授权的每个单元、分组、颜色和区间都未变。原图有定制布局时不能把重新绘图冒充原位改图。

**原 SVG 局部修订**先查 XML 和原图，针对唯一文本叶或 ID，示例为
```sh
python "$S/edit.py" demo-out/figure.svg --id title --old 'Illustrative measurements' \
  --text 'Example only' --ref 'Demo request, item 1' --reason 'Replace title' --out demo-edit
```
可用 --match 精确旧文字代替 --id。可用 --style fill '#14658C' 代替 --text，选单个可见叶，不要修改共享定义。默认 edited.svg/.pdf/.png/.json 记录原件哈希与节点差异。多处修改按不同 stem 在 work 逐步执行，串联变更日志并交最后一版。只处理可信、自包含、静态 SVG。比较原图与实际渲染，确认 CSS 生效、字体正确、版心未变、无新遮挡。修订过的图另给新证据，不再套用旧版哈希检查。单位或数值变化必须核对全部相关标记、图例、注释、坐标与源值，不能只换文字。

## 复杂材料与最后核验

- 论文与机制图先提取正文、图注和对应页渲染，逐实体记录来源版本、页/区域、原名、证据与图元 ID。核对关系方向、促进/抑制、复合物、区室、物种、上下标、线型及多面板对应。针对示意图、箱线图、热图、多面板等用实际可用的 SVG 或 Matplotlib 自定义分层实现，保留文本和可编辑路径；热图用向量矩形、固定色标、逐格记录原行列、数值、色值与缺测。原生 Office 要求则编辑副本的真实对象和嵌入数据，再渲染。位图或扁平 PDF 重建需明确标为重建，不伪称原位编辑。
- 在相同目录运行 `python "$S/verify.py" /app/output/figure`。它重读原表，按 SVG 实际刻度位置校验点、柱、误差、连线、图例和文件哈希，不能判断选错列、漏选样本、错误单位系数或错误科学含义。另从源随机挑点、首尾、零/缺值和修订点，按可见刻度独立反算，核对轴尺度、误差和图例。必要时在副本中改一个文字确认可编辑。
- **实际打开** PNG、SVG，另用 pdftoppm 或可用渲染器打开 PDF 页，用 pdfinfo、pdffonts 或等价工具核对物理尺寸、嵌入字体、文本与页数。按目标尺寸检查中文、希腊字、遮挡、重合、过密、裁切、色差与透明度。脚本为 RGB 路径，不宣称 CMYK。布局警告会保留预览并非零退出，改字号、宽度、字体或分面后重跑。不要为通过检查删除必需标注。若缺工具，保留可用文件并说明限制。
- 完成 /app/output/result.json，逐项填原合同与 case_id。关联真实相对路径、源版本及定位、修改理由、实际检查、未确认项与状态，说明材料缺失、证据歧义或操作失败。用 `python "$S/contract.py"` 辅助查常见字典及简单 schema 的缺项，描述型、复杂和条件合同仍须人工逐键检查。最后确认引用文件存在、能打开，无临时件。未完成必需项如实 partial。避免在最后才导出，保留复核时间。

运行环境为 Python 3.10+、Matplotlib 3.6+、Pillow。XLSX 另需 openpyxl。SVG 导出优先 CairoSVG 2.x，其次 Playwright Python 与 Chromium。仅在允许时用 pip install matplotlib pillow openpyxl cairosvg 或安装 playwright 及匹配浏览器。使用已有合规字体，缺字时用 fc-list :lang=zh 等核实。无需在线数据和私有资源。
