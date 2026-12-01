---
name: parse-scholarly-pdf
description: 解析科研 PDF 的多栏正文、章节、图表题注、表格及公式位置，必要时对扫描页做 OCR。用于需要逐字提取、还原阅读顺序、交付可编辑结构并按原页区块核查的文献阅读任务。
---

# 科研 PDF 结构解析与原页定位

从给定 PDF 的文字层、绘图线条和原页渲染取证。按案例所问交付正文、字段或结构，保留物理页码、区块、坐标和未决项。原文使用哪种语言，就保留哪种语言的转录。需要译文时另设字段，并与原文使用同一证据定位。

## 读取案例，先留检查点

在 Harbor 中，Skill 安装于 `/skills/weekly-skill`。读取 `/input/case.json`、实际提供的 `task.md` 和附件。检查输入清单和文件类型，打开 PDF。若挂载了 `environment/resources.yaml`，优先使用其声明的运行路径。根据题意确定文件、页段、问题、语言、输出键、输出类型与指定文件名。同名文件分配不同的文档 ID。使用物理页序（从 1 开始），另记印刷页码或卷首罗马数字。标题、作者、领域和图表编号须回到版面核实。

```sh
S=/skills/weekly-skill
W=/app/work
O=/app/output
mkdir -p "$W" "$O"
python3 -B "$S/scripts/case_result.py" inspect --case /input/case.json
python3 -B "$S/scripts/case_result.py" start --case /input/case.json --result "$O/result.json"
```

`inspect` 显示案例的原始问题、输出约定和附件列表。将实际要回答的问题逐条对应到输出字段，记下要求使用的文档、语言、物理页和单位。若要求翻译或解释，把逐字引文和自己的译文、解释分开写。缺附件、需密码、原文未报告、两处相互矛盾、可见但无法辨认应分别记原因。已有结果可继续完善。每案例有 900 秒、64 次模型请求，每响应含推理共 16384 tokens。长文先解析所问页段，为原页校对和交付留出时间。

## 提取原文

把 `PDF` 设为上一步查实的路径。以下命令将每页单独落盘，单个文档可以指定 `--pages 1-3,8`。页段或参数改变时使用新的输出目录。文档 ID 使用 ASCII 字母、数字、下划线或短横线。

```sh
python3 -B "$S/scripts/parse_pdf.py" "$PDF" --id paper --out "$O/evidence/paper" --preview auto --seconds 540
```

- `document.json` 记录输入名、SHA-256、总页数、请求/完成页、工具、状态、异常、页文件和实际预览路径。用它逐页读取，避免把整本文献塞进上下文。
- `pages/pNNNN.json` 中 `blocks` 即候选阅读顺序。每个块有 `id`、`kind`、`text`、`bbox`、栏和区域。文字块保留原行、词及词框。坐标为显示方向 CropBox 左上原点的 PDF 点（72 点/英寸），顺序为左、上、右、下。字号、基线、表格提取器矩阵、OCR 置信度在可取得时保留。块 ID 在同一份解析结果中可直接回查。
- 先打开 `reading-guide.md`，从各页的章节、题注、编号公式、脚注或待核项跳到原文块和页面图。`document.md` 是可编辑转录，按页组织正文，恢复的表格嵌在原页位置，脚注在所属页末。重复页眉、页脚及页码保存在 `structure.json`。逐页 PNG 来自 Poppler 对输入 PDF 的实际渲染。`--preview all` 可渲染所选全部页。
- `structure.json` 的 `sections` 给出标题、层级、父节点与原页框；`pages[].reading_order` 给出块序。`continuations` 给出可能跨页续接的两行原文及两端坐标。当前自动提示适用于可由英文大小写判断的续句；断词、中文或含公式的续接，应结合原图两侧分别核实并引用。
- `pages/pNNNN.json` 的 `word_audit` 按“原始词形 + 坐标 + 出现次数”检查选定文字层进入正文块、页边块、表格原始行后的保留情况。有 `missing` 时逐项按框补核。字体映射失败、图片中未被 OCR 发现的字和次序错误都需原图或独立文本才能发现。

### 从具体问题找到可交付的答案

先把题面拆成实际要填的字段。例如问某组在某条件下的效果时，逐项记下组名、条件、指标、单位及所需页段。打开目录锁定相关方法、结果和附录。已知原词可用以下查询返回带坐标的短原文：

```sh
python3 -B "$S/scripts/find_evidence.py" "$O/evidence/paper/document.json" "$TERM" --limit 8
# 按表中实际行名和列名查数值，同时取得标题及数值的来源。名称重复时返回多个候选。
python3 -B "$S/scripts/find_evidence.py" "$O/evidence/paper/document.json" --row "$ROW_LABEL" --column "$COL_LABEL"
# 表中 Dev 和 Test 若都有 F1，依次给外层、内层列名。TABLE 为表号或逻辑表 ID。
python3 -B "$S/scripts/find_evidence.py" "$O/evidence/paper/document.json" --table "$TABLE" --row "$ROW_LABEL" --column "Test" --column "F1"
# 若行名也重复，加上同一行中实际印出的实验条件。多层条件列写成“外层>内层”。
python3 -B "$S/scripts/find_evidence.py" "$O/evidence/paper/document.json" --table "$TABLE" --row "$ROW_LABEL" --column "$COL_LABEL" --where "$CONDITION_COL=$CONDITION_VALUE"
# 问题涉及多篇文献或原句跨区块时，查找相邻行并保留各自原文。另一篇须采用不同的文档 ID。
python3 -B "$S/scripts/find_evidence.py" "$O/evidence/paper/document.json" "$TERM" --also "$O/evidence/other/document.json" --passages --limit 3 > "$W/candidates.jsonl"
```

多个检索词须在同一格或同一块相邻至多三行内出现。检索允许行末断词和连字归一化，返回引文保留原始文字与换行。词表、题注和正文分别查找；外文缩写、同义词、中文词组也要尝试。查询无命中时，检查原文页及缺字记录。回答数值时同时核对其行标题、列标题、单位、分母及表注；原文报道相关性、范围或不确定性时，结论要保留相同限定。任务若要求全文，按完整的页清单审读；检索用于查找证据，不能证明全文覆盖。

`--passages` 将窗口扩大至最多十二个相邻正文行，同一文档内可跨块、跨连续物理页。读取返回的 `parts`，在每一端的原页图上确认句序，再把实际支持回答的记录逐行写入 `$W/selected.jsonl`。每篇先独立形成“结论、限定条件、原文”三项，再按问题比较。两个文档中相同的术语或数字不能作为合并证据的理由。`--where` 可重复传入；空条件格只有在原表有明确纵向跨度时才归属同一值。多行仍匹配时保留候选并回表核对。

### 校对阅读顺序和结构

1. **多栏与跨栏。** 先看第一张缩略图，随后检查栏目变化、跨栏图表、摘要与附录的交界。脚本按同时出现的左右文字寻找栏间空白，并在贯穿全页的空白带或跨栏元素处重新分区。在同一区域内先读完一栏，再读下一栏。对照原页核查每栏首末句、跨栏标题前后及页末到下页的续句。把错序改在交付稿和其块序列表中，保留原块 ID、改动原因和原顺序。相邻栏同一高度的文本可能属于不同段。保留换行、连字符或连字的原始写法，另记经版面确认的合词。
2. **页边与层级。** 重复边缘文字保留为 `running_header/footer`，页号标为 `page_number`。将这些块从交付的正文流移到页面元数据。逐页检查脚注、边注和多栏页底的标号。用标题字号、编号、位置核实 `heading_candidate`，再建立父节与子节。按原页保存标题、作者、单位、摘要、正文、题注、参考文献和脚注；案例限定范围时记录覆盖边界。扫描页也须检查页边文字。
3. **表格与图。** 优先读取 `table.cells` 的 1 起始行列、跨度、框和逐字文本，用原图核对多层表头、单位、脚注、空单元格和多行单元格；矩阵可作交叉检查。无框线表的 `unruled_rows_candidate` 和 `target_candidate` 需视觉核实。图像框可能只是图的一块；矢量图也可能只有题注被识别。对照渲染补记整图/表框和图号，并注明人工核查方式。跨页续表保留两页页码与框，依据表号、列界、单位和重复表头确认后合并，记录省略了哪一行重复表头。空白、跨格覆盖、字迹不可辨分别表达。图片表可按行裁取、转录单元格；识别不清的值留空并给框。
4. **公式与特殊字符。** 核对原页的上下标、希腊字母、负号、乘号、上下限、分数结构和等式编号。检查 `lines[].glyphs`、`script_components` 或 `math_markup_candidate`；只有与裁图相符时才写入 LaTeX/MathML。复杂二维公式可交付原图定位、可辨部分和缺失符号。对结构解析题保持原式含义，不补推导。

无框线候选表按观测到的列起点对齐。逐格检查 `row`、`col` 和 `source_block`。当 `status` 为 `no_observed_text` 时，原页该位置仍待核查。需要用数值计算时，先辨明该格为空白、合并或无法识别。对应的可编辑表格在 `document.md` 的题注处。

可复用表格以 `tables/index.json` 与 `tables/tables.html` 为准。表头跨度、逐格原文、各物理页的来源、重复表头和待确认的续表均可回查。针对带连续行号的无框数据字典，先据行号还原记录，再按列的位置归属内容，检查末列换行与跨页片段。同号续表要有相邻物理页、明确的续表题注和一致的表头；带连续编号的记录还须核对前后行号。未能匹配的部分独立保留，在 `unlinked_continuations` 列出原因。查询任一数据格时，同时读取其表头、对应行与 `sources`，以两页原图核对跨页格。

### 扫描页和局部复核

遇到一页并列多张表，先检查 `tables/index.json` 中的 `parts[].bbox` 和所属题注。用 `region.py INDEX TABLE_ID --table-page N --pdf SOURCE --png table.png` 裁出该页整张表。只有横线的成绩表通过上下边线、重复数值列和多层表头重建；有横线表头、行标签换行的表则用各字段起点续接同一条记录。若框线把多条记录圈在同一大格中，通过页内词框核对恢复的细分行列。遇到星号、短横线、空白或零，查看 `parts[].marker_notes` 及原页表注，随值一起交付逐字符号、释义与位置；未报告的值不能参与平均。

自动表格缺失时，先打开真实的页面 PNG，与 PDF 物理页对应。对可目视划界的矩形子表，可按其实际横纵边界提取，包括表头与行名。像素换算成 PDF 点时分别乘以 `size_pt[0]/pixels[0]` 和 `size_pt[1]/pixels[1]`。把从左至右的列边界填入 XS，从上至下的行边界填入 YS，两个列表均包含外边缘、用逗号分隔。在工作区执行：

```sh
python3 -B "$S/scripts/region_grid.py" "$O/evidence/paper/document.json" --page "$N" --xs "$XS" --ys "$YS" --out "$W/review-grid.json"
```

若表体每个记录恰好占一个印刷行，可在原页只圈定不含表头和表注的表体，再数出列数（含行名），运行 `region_grid.py INDEX --page N --box 左,上,右,下 --columns 列数 --out body-grid.json`。程序按共享的栏间空白和基线提出切分。对着原页核对首行、末行、空格与各列标题，把确认的标题与表体分别引用。出现多种可行切法时工具会要求明确边界；有换行、合并格的区域请用上一条命令或分区核查。

结果记录操作者指定的边界、逐格原词与原始块。检查 `check_boundary` 和空白格，回图修正穿字的边界。合并格或斜线表头可选取可确定的子区域分次处理；在最终结果注明哪些归属经过看图校订。若为图片型表，先对该页执行 OCR。

`--ocr auto` 在文字层缺失、明显乱码或检测到只有少量页边文本的整页扫描时，对该页单独运行 Tesseract TSV 并映射像素到 PDF 点。检查 `text_method`、低置信词、单位与形近字符。混合页中有可选正文和图片型小表时，只复核该区域，以保留已正确提取的正文。默认语言取已安装的英/简中/繁中；材料为其他语言时从 `tesseract --list-langs` 选择并显式传 `--lang`。

```sh
# N 为实际物理页号。在新的目录重读一页，可按原页版式改 --psm（3 自动，6 单文本块）。
python3 -B "$S/scripts/parse_pdf.py" "$PDF" --id paper-review --pages "$N" --ocr-pages "$N" --lang chi_sim+eng --preview all --out "$W/ocr-review"
# BLOCK 取自页 JSON；核对源文件摘要后从原 PDF 渲染带边缘的高分辨率定位图。
python3 -B "$S/scripts/region.py" "$O/evidence/paper/document.json" "$BLOCK" --pdf "$PDF" --png "$W/region.png" --dpi 240
```

在查看器中打开 PNG。若页面提示 `hidden_text_layer_verify_against_scan`，表示扫描图后存在不可见文字层，姓名或小数可能看似完整却读错。`--ocr auto` 会独立重读本次选定范围内前两张此类页并在 `alternate_visual_ocr_lines` 保存字词和原页框。对其余关键页使用 `--ocr-pages`；强制重读时旧层保存在 `alternate_native_lines`。有冲突逐字看原图，记录两种读法；证据不足的字仍标记待核。

安装 Pillow 9.1+ 后，低置信或明显倾斜的页会在时间预算内试一次增强，并把采纳结果的坐标映回原页。`ocr.quality_check` 记录角度、哪次读取被采用以及重试问题。无 Pillow 时仍使用第一次 Tesseract 结果。小区域可运行 `tesseract "$W/region.png" stdout -l eng --psm 6 tsv`（替换语言），对照真实预览保留识别方式和不确定字词。

## 交付并核验

在 `/app/work/answer.json` 编写真正回答该案例的字段，严格沿用原 `case_id` 和 `output_contract` 的键、类型、范围及计量单位。仅给出解析器索引不足以回答具体问题。可将证据写成文档 ID、物理页、块 ID、框、短原文；表格另给行列和跨度，公式给原编号。材料未报告须说明已核查哪几页或哪一节。来源冲突时列出双方定位和原文。推断、原始提取及人工修正要能区分。状态用案例所规定的词；案例没有自定枚举时可用 `success`、`partial`、`undetermined` 或 `refused` 并写原因。解析进程成功只代表生成过提取文件。

```sh
python3 -B "$S/scripts/case_result.py" publish --case /input/case.json --draft "$W/answer.json" --document "$O/evidence/paper/document.json" --result "$O/result.json"
```

多个文档可重复传 `--document`。工具检查案例号、已识别必需字段、常见 JSON 类型/枚举和文中出现的块 ID；有 `jsonschema` 时按提供的 schema 再验证。自然语言约定及无块 ID 的页、段或图表引用仍需逐项核实。若原 schema 禁止扩展字段，将附加来源、不确定性、修订记录与文件清单放入随结果交付的证据文件，使用约定允许的关联方式。若个案明确另要可编辑 Office 文档或幻灯片，交付原生可编辑对象，把块证据与讲稿写入对应页备注，再用环境中的 Office 渲染器从成品导出 PDF/PNG，打开检查页数与可读性。常规解析交付使用案例指定的 Markdown、HTML 或 JSON。

当答案直接采用表中印出的数值，可为 `publish` 增加 `--claims "$W/claims.json"`。示意结构为 `[{"field":"/answers/score","table":"表的实际块ID","row":"实际行名","columns":["外层列名","内层列名"],"physical_page":1}]`。替换每个示意值。工具从草稿指定字段取值，通过完整表头路径查到唯一单元格再比对，答错数、引错页、命中多格均拒绝发布。单位换算或由多格计算的答案需另附运算过程与原始值。对于分式、大型求和及上下限，优先查看 `equation_review`，`region.py` 读取该编号时采用包含相关块的完整框。将确认的原文、结构和仍需核查的符号分别交付。

若字段依赖多项条件，在同一条 claim 加 `"where":["条件列=原值","另一列=原值"]`。逐字引文可将检索出的 `block`、`physical_page`、`quote` 整理成 JSON 数组，或直接使用选中的 passage 原始 JSONL。多个文档示例：

```sh
python3 -B "$S/scripts/case_result.py" publish --case /input/case.json --draft "$W/answer.json" --document "$O/evidence/paper/document.json" --document "$O/evidence/other/document.json" --quotes "$W/selected.jsonl" --result "$O/result.json"
```

页内原始表格可加 `row`、`col` 与表格块 ID 校验具体格；跨页逻辑表引用对应的原始块和片段。程序逐项检查页和原文字面，保留符号大小写，只折叠空白。有行范围的引文还核对源行、坐标及片段次序。引文错页、错格或与文字不符时原有检查点会保留。科学解释与翻译仍需由执行案例的 Agent 核对。

编号分段式若识别到对齐的条件词，`equation_review.condition_markers` 保存其原文和所在块。用 `region.py` 按公式编号所在的块 ID 打开整式，对照每行左侧表达式、右侧条件、上下标及端点开闭。共享框能确定回看范围，精确转写仍须核对每一行。

交付前对照每个所问字段检查覆盖；看所引页及关键裁图，复核易串栏、易错单位、合并格和上下标。确认每条文件路径可打开，最终结果位于 `/app/output/result.json`。遇到加密、损坏、工具缺失、超时或剩余页未处理，保留已完成的证据，写明具体页、错误和人工接管位置。不得把 OCR 空输出解释成作者未报告。相同文件与参数可在同一目录重跑；结果以当前索引所列页为准。

## 依赖与最小示例

主流程使用 Python 3.9+ 标准库和 Poppler 的 `pdfinfo`、`pdftotext`、`pdftoppm`。可选 `pdftocairo` 提供带题注的矢量表格网格回退。Tesseract 5 和对应语言模型用于扫描页；无 OCR 时文字层仍可用。可选 `pdfplumber>=0.10,<0.12` 用于表格及字形几何，也支持已安装的 PyMuPDF 1.23+。几何库缺失时仍输出词框和版面次序。手写、竖排、严重透印、无框线多层表头和复杂公式需要查看裁图后校对。

在仅有 Poppler 的环境中，若能调用 `pdftohtml`，可用其 XML 字体信息辅助识别同字号的粗体标题。只有页尺寸、文字和行框同时匹配才采纳。每页的 `observations` 会记录实际匹配数。不匹配的行继续使用原始词框与版面分析。

图中密集网格可能被几何引擎当成表格。至少三行三列且只有零或一个含文字格的候选保存为 `pages/*.json` 中的 `sparse_vector_grids`，保留单元格和坐标供核查，题注可继续匹配有印刷数据的表。若索引所关联的区域仍与原图不符，用 `python3 -B -S "$S/scripts/parse_pdf.py" "$PDF" --id paper-alt --pages "$N" --ocr off --out "$W/alternate" --preview all` 对电子页独立重读，比较表头和实际数据行，再选用有图像证据支持的一份。

在自管 Debian/Ubuntu 环境可从发行版安装 `poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim`；按语言选包。Python 几何增强可用 `python3 -m pip install 'pdfplumber>=0.10,<0.12'`。示例生成器另用开源 ReportLab 4.x，可用 `python3 -m pip install 'reportlab>=4,<5'`。评测时先探测镜像已有工具，使用可用分支；运行无需外部 API 或在线模型。

以下是本地排版示例。从 Skill 目录执行。样张由代码在调用时生成，用交替绘制的双栏、合并表头和独立上标检验工具安装。

```sh
python3 -B examples/make_sample.py /tmp/layout-demo.pdf
python3 -B scripts/parse_pdf.py /tmp/layout-demo.pdf --id sample --out /tmp/layout-demo-evidence --preview all
```

打开 `/tmp/layout-demo-evidence/document.md` 和 `previews/p0001.png`（相对于该证据目录），检查是否先读完左栏再进入右栏。示意输出结构为 `document.json → pages/p0001.json → blocks[] → id、kind、bbox、text`；运行后的页数、块 ID、坐标及状态以本次输入为准。维护时可用同一生成器重做该检查，并用实际出现问题的页段验证变更。
