---
name: parse-scholarly-pdf
description: 读取科研 PDF 或 Harbor 阅读案例，恢复多栏正文、章节、参考文献、复杂表格、图、公式及扫描文字，按原页证据回答、翻译、提取数据或交付结构化文档。
---

# 科研 PDF 结构解析与原页定位

从案例中的真实附件出发，按实际问题写出答案。证据用 PDF 物理页（从 1 开始）、区块 ID、原话或单元格和框。区分论文印刷的数值、依据原值计算的结果、译文和读图判断。

## 开始一个案例

先打开 `/input/case.json` 和提供的 `task.md`，核对每个问题、附件、输出语言、文件名和 `output_contract`。路径以本案例挂载为准。Harbor 的 Skill 安装在 `/skills/weekly-skill`，有 900 秒、64 次模型请求。先留一个诚实的部分结果，再处理最影响正确性的页。

```sh
S=/skills/weekly-skill
W=/app/work
O=/app/output
python3 -B "$S/scripts/run_case.py" --case /input/case.json --work "$W" --out "$O"
```

这一条命令保留已有答案检查点、发现 PDF、按文档分别解析，打印问题、输出约定和索引路径。默认覆盖全文。若题目指明物理页，直接在上述命令加 `--pages 3,7-9`，可省去一次全文解析。长文只问某个表或概念时，第一次调用即可加 `--term 'Table 3.' --near 1` 或实际原文术语；多个术语取并集。只需浏览目录可加 `--inventory-only`，工作区 `case-run.json` 会列出页首、匹配摘要和文字稀少页。不同附件需要不同页段时，用 `--pdf 实际路径` 分开执行。扫描页应指定物理页交给 OCR。字面未命中仍需检查同义表述和可能含扫描图的页。按单篇文件直接调用：

```sh
python3 -B "$S/scripts/parse_pdf.py" "$PDF" --id paper --out "$O/evidence/paper" --preview all
```

以下令 `I` 为本次打印的 `document.json` 路径。与它同目录的 `reading-guide.md` 链接章节、页图、图表及异常；`document.md` 提供可编辑正文和表格。先查看所问页的真实 PNG，再确定表头、图例、单位、栏序和印刷页码。坐标采用显示方向 CropBox 左上角为原点，单位 PDF 点，顺序为左、上、右、下。

## 按问题选择证据

| 所问内容 | 操作与交付 |
| --- | --- |
| 正文问答、翻译、比较 | 用原文术语、同义词或作者用语检索。读完整上下文，保留比较对象、否定词、实验条件、误差与例外。多篇文章分配不同 ID，逐篇取得原话后再比较。用原话核查译文的主语、数值、单位及语气。 |
| 表格、数值和差异 | 先打开 `tables/tables.html` 或查询整表，再同时指定表号、行、完整父子列、同一行的实验条件。表注和单位可能在正文。将 `±` 的两部分连同表头定义保留。计算时列出操作数、公式、方向、单位和舍入。 |
| 标题、作者、单位、摘要、参考文献 | 先看 `paper-objects.json` 的 `front_matter` 与 `bibliography`，按 `parts` 看原行和框。将首页大标题、署名与 `document.json` 的 `metadata.title/author` 交叉核对。缺项或冲突时在首页原图辨认署名区，逐人排除编辑、通信地址和期刊侧栏，以印刷页为准。引文逐条核对编号、第一处作者或题名以及下一条起点；只有编号、或同一条内出现多个条目时，回到该栏和相邻页重取原行并说明边界。 |
| 图、公式与版面 | `paper-objects.json` 列出完整题注候选和编号公式；`structure.json` 给出章节、父级、脚注、原阅读序和可能跨页的续接。图题的 `figure_review.graphic_bbox` 是图区候选，`bbox` 还含题注。按题注块 ID 裁原页，辨认坐标轴、面板、图例和标注。分段式、分式、上下标核对 `equation_review` 和裁图。 |
| 不可判定或原文未报告 | 区分附件缺失、文字不可辨、条件不兼容和在明确范围内未列出。缺数据写 `null` 或案例指定枚举，列所查表、实际条件行与相邻说明。遇冲突逐一列出两方引文；没有依据时不填零、不换算。 |

```sh
# 自然语言查询按关键词排序，保留上下文；另一文档用 --also INDEX
python3 -B "$S/scripts/find_evidence.py" "$I" "$QUERY" --rank --limit 4
# 同一句跨块或跨页时，逐段保留行号和原话
python3 -B "$S/scripts/find_evidence.py" "$I" "$TERM" --passages --limit 3
# 查看表头路径、所有行名和表注，然后填实际项目
python3 -B "$S/scripts/find_evidence.py" "$I" --table "$TABLE" --limit 100
python3 -B "$S/scripts/find_evidence.py" "$I" --table "$TABLE" --row "$ROW" --column "$GROUP" --column "$METRIC"
# 同名行用 --where '条件列=原值'，可重复；整行分组标题用 --row-group '组名'。
# 多层条件列用“外层>内层”。先查询整表可看到实际拼写及空白位置。
python3 -B "$S/scripts/region.py" "$I" "$BLOCK" --pdf "$PDF" --png "$W/source.png" --dpi 180
```

一页多表或自动索引无结果时，直接在原图圈定表头与表体，`region_grid.py` 可按用户指定的矩形与列数推断单行记录的格线；需要时明确给行列边界。从原页图像读出的数据应说明方法。复杂表、跨页续表、扫描件双文字层、字体缺失、两套几何结果冲突等处理见 [版式与扫描细节](references/layout.md)。

## 形成并核验答案

把问题拆成可验收的小项，逐项在工作区 `answer.json` 填写结果和定位。使用原 `case_id`、约定的字段、类型、单位、语言与交付文件路径。按约定保留主结果、状态、来源、未决项及修订记录。条件允许时，给每条关键结论直接配证据，列出它支持的结果字段、物理页、块或表格 ID、原话或框。若只完成一部分，指出缺哪一项和可接手的位置。需要全文或可编辑稿时同时提供实际生成的 Markdown、HTML、JSON 或案例指定文件。个案要求可编辑 Office 成品时使用原生文字/表格，按要求逐页附证据与备注，通过安装的 Office 渲染器对实际文件渲染并查看。用相对路径关联产物。案例禁止增加字段时将附加的证据与不确定性放入允许的独立文件。

```sh
python3 -B "$S/scripts/case_result.py" publish --case /input/case.json --draft "$W/answer.json" --document "$I" --result "$O/result.json"
```

多个证据索引重复传 `--document`。从搜索结果里选择实际支持答案的记录，给 `--quotes 文件.jsonl`；用 `--claims 文件.json` 把真实输出字段与原格、操作数、完整条件行逐项比对。个案要求交付附件时可加 `--artifact /实际路径字段`。例子及错误处理见 [数值与交付核验](references/verification.md)。最后回读 `result.json` 和每个附件，确认比较结论、范围、无结果项均有对应回答。解析器的成功状态只描述提取过程。

## 依赖与最小示例

Python 3.9+、Poppler（`pdfinfo pdftotext pdftoppm`）；`pdftocairo pdftohtml` 提供矢量线条、辅助字体和隐藏文字层检查。可选 pdfplumber 0.10–0.11 或 PyMuPDF 1.23+ 提供额外几何；Tesseract 5 及对应语言包用于扫描，Pillow 9.1+ 支持倾斜/对比度重读。先用本机实际工具，运行无需网络或外部 API。工具缺失、密码保护、超时、无文字或乱码时，索引写入涉及页、错误与未处理范围，保留已经完成的答案。详细安装方式见 [版式与扫描细节](references/layout.md)。

以下是本地双栏排版示例，生成器另需 ReportLab 4.x。从 Skill 目录运行：

```sh
python3 -B examples/make_sample.py /tmp/layout-sample.pdf
python3 -B scripts/parse_pdf.py /tmp/layout-sample.pdf --id sample --out /tmp/layout-evidence --preview all
python3 -B scripts/find_evidence.py /tmp/layout-evidence/document.json 'Left passage'
```

示例输出包含 `physical_page`、区块 ID、框与逐字原行；`previews/p0001.png` 可核查左栏的 L1.1 至 L1.6 是否先于右栏 R1.1 至 R1.6。实际题目与正式答案由平台提供。
