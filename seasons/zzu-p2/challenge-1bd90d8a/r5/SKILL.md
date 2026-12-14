---
name: sourcebound-scientific-figures
description: 从科研原表、论文或既有图稿生成和修订可编辑科学图表。Use for source-value charts, line/scatter/bar plots, numeric or categorical heatmaps, uncertainty, time gaps, unit or point revisions and source-preserving SVG edits. Keep row-to-mark evidence, live labels, PNG/PDF and the case contract. Do not invent values or choose statistical tests.
---

# 从原表交付可编辑科研图

先看实际材料与工单。**第一版就交可打开的图、证据和 result.json**，最后一轮留给看图、改错和检查文件。图面科学结论由你回原文复核。工具通过只表示完成列出的机械检查。

## 先定范围

1. 读 `/input/case.json`、实际 task.md、附件与可用时的 environment/resources.yaml。确认 case_id，逐项抄下原 output_contract 的键、嵌套、类型、文件名、格式和数量。分清生成、重建、原位修改、前后对照与指定面板。领域标签不能代替原文。保留原件，工作文件在 `/app/work`，交付在 `/app/output`。开始就按原合同写有明确缺项的 partial result.json，持续补齐。**脚本不会替你写最终 result.json。** 先列出不可变项（数据、几何、未获授权的文字、分组、样式或版本），对照 source_value_chart 工单查原表和原图。输出目录只留成果和必要证据。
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
- 只指定一种误差模型。宽表为每个 y 依次指定一个对称误差列，如 `--y control treatment --errors control_sem treatment_sem --meaning SEM`。单个 y 时，`--error 幅度列` 表示正负距离，`--bounds 下界列 上界列` 表示绝对端点。配 `--meaning '原文定义'`，单 y 可分组。若只有上下界但未说明统计意义，照实称源上下界，不能擅称置信区间。独立核对两端和柱底。相同 x 上误差端点重合时，工具把先画的横帽加宽，保持端点坐标不动，见 shared_caps 和 cap_pt。密集或多组重合仍可能遮盖，检查 overlapping_intervals_first_100，必要时按组分面或附端点表。
- 缺测默认拒绝。确认后 `--gap --missing NA` 断线，--missing 可重复；没给完整采样网格时无法识别消失的行。ISO 日期用 `--dates 起日 末日 --step 1` 声明含首尾的日程。核对原文后可用 `--gap --flag 标志列 正则 说明` 将命中的非空记录移到轴下状态条，不作数值，核对命中数与图注。空单元、整行缺失、限定观测和数值零须分开。
- `--mm 180 110 --dpi 300 --size 9` 是默认毫米宽高、PNG 分辨率和基准字号。--font 指已安装字体家族，--transparent 透明底。--xlabel 写完整横轴，--ylabel 写量名，--unit 单独写纵轴单位。--title、--note 单行。--labels 1 表示逐点显示一位小数，仅用于稀疏图。--rotate 30 旋转横轴标签。--xlim、--ylim 各跟两数，--xticks、--yticks 各跟一串递增数值，--xscale log 或 --yscale log 只限正数，--zero 让纵轴含零。坐标刻度填显示单位的实际值，不要先取对数再用 log 轴。保留必要的单位倍率、语种和大小写。

对数值折线和散点，若横轴也要改单位，直接使用原列，例如 `--x duration --xlabel Duration --xunit s --xto min --xdivisor 60`。或用 --xfactor 乘一个正数。此时 --xlabel 只写量名，映射文件的 x_units 记乘除数，marks 的 x_raw 保留原值。使用显示单位指定 --xticks 和 --xlim。折线同时用点形、线型与颜色区分系列，仍要检查灰度和小尺寸。

## 矩阵、采样位置与缺测

热图从每行一格的原表出发，`--x` 给列，`--y` 给行，`--value` 给颜色。先判断轴代表编号、采样点还是区间。以下示例有意区分实测零、显式 NA 与未给记录。单位属于颜色。

```sh
printf 'time,lot,signal\n0,P,0\n2,P,4\n8,P,7\n0,Q,NA\n8,Q,6\n' > grid.csv
python "$S/draw.py" grid.csv --kind heatmap --x time --y lot --value signal \
  --grid numeric category --xlabel 'Time (h)' --ylabel Lot --quantity Signal \
  --unit mV --clim 0 8 --gap --missing NA --out grid-out
```

示例应有 6 格、4 个观测，另有 null 和 absent_cell 各 1。默认两轴 category，按首次出现顺序，类别行从上至下。numeric 按数值递增，纵向朝上。数字编号仍可用 category。数值轴按相邻采样点中点划界，两端外推半个间距，须在图注说明这个显示约定。若有真实边界，用 `--xedges -1 1 5 11` 或 --yedges 指定 n+1 个严格递增边界，包含每个对应采样点。值写在格内中央，刻度标采样位置。不能直接将区间边界当采样点。单个数值坐标必须给边界。矩阵宽表可先逐列展开，保留行号和原列名，合并回每个 cell ID。

`--clim 下限 上限` 使用转换后的单位，全体实测值必须在范围内。省略时取观测范围，常数两端扩展 0.5。跨面板统一设限，若零有意义，可用对称范围及 `--cmap RdBu_r`，默认 viridis。色条 256 段矢量，缺失采用灰底 NA 和独立色块图例。核对图例端点、负值、真正的零以及缺失计数。未提供整行或整列时，按外部工单核准完整网格，不能声称自动检出。用 --no-values 省略观测标签或 --labels 指定位数，保留逐格表。看 map 的 marks，row、field、x_raw、y_raw、extent、fraction 和 color 分别连接原行、值列、坐标、格边、归一化值与色值。缺格无原行，勿伪造行号。

定制网格可用以下开关。两轴均为 numeric 时，--equal 保持两轴每单位的显示长度相同，--edge-ticks 把刻度放在格边，默认刻度为测点。--signed 对正值加正号，零写 0。--na-color 设置缺测色。指定色锚时，用 `--clim -5 5 --anchors '#2454A3' '#FFFFFF' '#B72840'` 替代 --cmap。这会在下限、中点和上限之间对 sRGB 通道逐段线性插值，格色按 8 位量化，色条按 256 段中点采样。若颜色中心不在范围中点，另行定制归一化，核对端点、零和中间色。坐标轴刻度与图注仍按实际工单。

## 修改时保护原件

**数据修订**用同一原表和绘图命令，加 `--edit 'line:3' mass 4 5 --reason '示例工单第2项' --to g --factor 0.001 --stem revised`。这会先断言原单位旧值，改指定 y 或热图值单元，再将全体中心和绝对端点按 y′ = k y + b 转换（--offset 默认 0，误差距离只乘 k）。示例目标值为 0.005 g。单位换算必须有依据，工具不做量纲推理。定位从 map 的 row 复制，CSV 为起始物理行，XLSX 为 工作表!行，JSON 为指针，多文件再加文件名#。比较前后按 row + field 对齐，逆变换核实未获授权的每个单元、分组、颜色和区间都未变。原图有定制布局时不能把重新绘图冒充原位改图。

**原 SVG 局部修订**先查 XML 和原图，针对唯一文本叶或 ID，示例为
```sh
python "$S/edit.py" demo-out/figure.svg --id title --old 'Illustrative measurements' \
  --text 'Example only' --ref 'Demo request, item 1' --reason 'Replace title' --out demo-edit
```
可用 --match 精确旧文字代替 --id。可用 --style fill '#14658C' 代替 --text，可重复 --style 设置多个属性。整组改样式需要显式 --group。多组同文时先核对 ID 和上下文。优先选单个可见叶或 use，不直接更改 defs。默认 edited.svg/.pdf/.png/.json 记录原件哈希与节点差异。多处修改按不同 stem 在 work 逐步执行，串联变更日志并交最后一版。只处理可信、自包含、静态 SVG。

若 A 或其祖先被 B 的 use 引用，edit.py 先将未改的定义单独复制并为 B 改写本地引用。若要仅改实例 B，选 B 的 ID，将其引用模型独立出来。**只改某个 use 中的一个子图元**时用 `--id 实例ID --part 原定义内子图元ID`，如 `--id specimen --part contour --style stroke '#8A421E' --style stroke-width 2`。此操作保留同组其他子项，不能用 --group 代替。再编辑使用日志中对应的新子 ID。重命名和引用关系见 isolated_references。渲染器对照原图、隔离版、修订版，再分别隐藏目标比较两次剩余画面。要求隔离外观及隐藏目标后的像素差为零，实际修改必须可见。查看 changed_bbox_px 和前后图，确认变化只在获准区域。**像素相等无法证明遮挡、样式语义或科学含义正确**。例如改长标题可能盖住邻近标签。CSS 按 ID 选取、嵌套实例、tspan 排列、共享裁剪及复杂滤镜应仔细核对，检查不通过则回到原图，按实际依赖关系手工隔离并重复渲染、留证。缺预览引擎时仅保留未验证的 SVG 和 partial 记录。比较原图与实际渲染，确认 CSS 生效、字体正确、版心未变、无新遮挡。修订过的图另给新证据，不再套用旧版哈希检查。单位或数值变化必须核对全部相关标记、图例、注释、坐标与源值，不能只换文字。

## 复杂材料与最后核验

- 论文与机制图先提取正文、图注和对应页渲染，逐实体记录来源版本、页/区域、原名、证据与图元 ID。核对关系方向、促进/抑制、复合物、区室、物种、上下标、线型及多面板对应。针对示意图、箱线图、多面板等用实际可用的 SVG 或 Matplotlib 自定义分层实现，保留文本和可编辑路径。不要从图片像素虚构精确值，注明读数精度。多面板明确 A/B、共享单位、坐标对齐、统一颜色和各自的数据范围。原生 Office 要求则编辑副本的真实对象和嵌入数据，再渲染。位图或扁平 PDF 重建需明确标为重建，不伪称原位编辑。
- 在执行绘图命令的原目录运行 `python "$S/verify.py" /app/output/figure`。它重读原表，按 SVG 实际刻度位置校验点、柱、误差、连线、图例、热图格边与颜色、色标和文件哈希，不能判断选错列、漏选样本、错误单位系数或错误科学含义。另从源随机挑点、首尾、零/缺值和修订点，按可见刻度独立反算，核对轴尺度、误差和图例。必要时在副本中改一个文字确认可编辑。
- **实际打开** PNG、SVG，另用 pdftoppm 或可用渲染器打开 PDF 页，用 pdfinfo、pdffonts 或等价工具核对物理尺寸、嵌入字体、文本与页数。按目标尺寸检查中文、希腊字、遮挡、重合、过密、裁切、色差与透明度。脚本为 RGB 路径，不宣称 CMYK。布局警告会保留预览并非零退出，改字号、宽度、字体或分面后重跑。不要为通过检查删除必需标注。若缺工具，保留可用文件并说明限制。
- 完成 /app/output/result.json，逐项填原合同与 case_id。关联真实相对路径、源版本及定位、修改理由、实际检查、未确认项与状态，说明材料缺失、证据歧义或操作失败。用 `python "$S/contract.py"` 辅助查常见字典及简单 schema 的缺项，描述型、复杂和条件合同仍须人工逐键检查。若合同有相对路径字段，可按实际键执行 `python "$S/contract.py" --case /input/case.json --result /app/output/result.json --files figure_svg figure_pdf figure_png evidence/0/path`。逐项打开结果文件，确认无临时件。区分输入定位与输出相对路径，如用 sources 引原件，应给出输入根、文件名、版本与摘要。若合同要求所有引用从交付根解析，要随附允许交付的源文件副本并逐个检查链接。
- 交付前把文件对应关系写入原合同。来源包含文件名、版本、定位范围和哈希，变更逐条列出旧值、新值、理由与受影响 ID。标注无数据支持的误差类型、样本量或人审结论时应明确未知。用 JSON 解析器最后读回一次，确认每个必需键和实际产物相符。未完成必需项如实 partial。避免在最后才导出，保留复核时间。

普通绘图、回读与检查只需 Python 3.10+、Matplotlib 3.6+、Pillow。XLSX 另需 openpyxl。已有 SVG 的编辑预览另选 CairoSVG 2.x，或 Playwright Python 与 Chromium。仅在允许时用 pip install matplotlib pillow openpyxl cairosvg 或安装 playwright 及匹配浏览器。使用已有合规字体，缺字时用 fc-list :lang=zh 等核实。脚本使用 Matplotlib 自带色图和字体或系统字体，导出会记录所选字体，未随附第三方字体。无需在线数据和私有资源。
