# 版式、扫描与人工校核

命令中的 S 表示 Skill 安装目录，O 表示案例输出目录，W 表示工作目录。

可在自管 Debian/Ubuntu 环境安装 `poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim`，其他语种按需选择。可选的 Python 增强用 `python3 -m pip install 'pdfplumber>=0.10,<0.12' 'Pillow>=9.1'`。样张生成器另用 `python3 -m pip install 'reportlab>=4,<5'`。正式执行先用镜像已装的工具，缺件应记录并切到可用分支。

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

