# 六页科研 PDF 对照实验

本页保留第一轮实验及其版本指纹，对应公开提交 `aa73aef`。后续开发使用了当时已经开封的六页作回归；后续独立样本与结果见[第二轮复核](../round2/)。

本实验检验从公开出版 PDF 恢复正文阅读顺序、章节、数值表和公式的能力。三篇论文都有独立的作者或出版方源文件。开发期间前两篇向版式与表格开发者开放，第三篇在代码冻结前保留。三个输入都包含原生文字层。这组六页不能估计扫描 OCR、中文论文、任意跨页复杂表格或隐藏赛例的表现。

| 作者及出版物 | PDF 物理页 | 对照和版式 |
| --- | --- | --- |
| Wes McKinney, *Data Structures for Statistical Computing in Python*, SciPy 2010 | 1、2 | 作者 reStructuredText。双栏、有全宽标题、跨栏续读、代码和行情数据 |
| Skipper Seabold、Josef Perktold, *Statsmodels: Econometric and Statistical Modeling with Python*, SciPy 2010 | 2、4 | 作者 reStructuredText。双栏、代码、数值表、带有希腊字母及多个下标的编号公式 |
| Greg Wilson 等, *Best Practices for Scientific Computing*, PLOS Biology 2014 | 2、3 | 出版方 JATS XML。双栏、有色侧栏、项目列表，两个自然段跨越同页栏界 |

作者源文件与作者发布终稿 PDF 的下载地址、字节数和 SHA-256 在 [sources.json](sources.json)。两篇 SciPy 论文使用会议归档提交 `d015f3f70567a517b23c1c3f559c31792e464dfa`，两篇 PDF 首页声明采用 Creative Commons Attribution 许可。Wilson 等采用 CC BY 4.0。短文本锚点源于相应作者。完整论文和全文抽取产物由复现者按需从出版方下载。[SciPy 归档](https://github.com/scipy-conference/scipy_proceedings_archive/tree/d015f3f70567a517b23c1c3f559c31792e464dfa/scipy2010/papers) · [PLOS 原文](https://doi.org/10.1371/journal.pbio.1001745)

## 本机对照结果

原提交版本和候选版本用同一个 Python 3.12.14 解释器和 Poppler 25.02.0 运行。启用扩展的环境含 pdfplumber 0.11.9、pypdf 6.21.4。另用 `python -S` 关闭 site-packages 后各复跑一遍，Poppler 仍在 PATH 中。数值是本地抽样计数。实现脚本的 SHA-256 和分论文结果见 [results.json](results.json)。

| 六页检查项 | 原提交 | 候选 | 原提交 `-S` | 候选 `-S` |
| --- | ---: | ---: | ---: | ---: |
| 规范化连续文字窗，在 26 段原文中命中 | 745/747 | 742/747 | 745/747 | 742/747 |
| 55 处指定文本能匹配且指回正确原页和栏 | 55/55 | 55/55 | 55/55 | 55/55 |
| 同页相邻锚点相对顺序正确 | 49/49 | 49/49 | 49/49 | 49/49 |
| 六页全部 15 个独立小节，正确识别 | 2/15 | 10/15 | 2/15 | 10/15 |
| 预测为小节的块，实际为对应独立标题 | 2/16 | 10/10 | 2/16 | 10/10 |
| 按行名和列名查得数值且保留来源的单元格 | 0/4 | 4/4 | 0/4 | 4/4 |
| 公式 (2) 作为编号块，四个希腊字母顺序正确 | 1/1 | 1/1 | 1/1 | 1/1 |
| 同一公式全部七个下标均有正确结构标记 | 1/1 | 1/1 | 0/1 | 0/1 |

在 McKinney 的两页上，候选版识别了 4/4 个小节，消除了原版的 11 个标题误报，其中有数字开头的行情记录。在 Seabold 和 Perktold 的两页上，候选版识别了 6/6 个小节，消除了剩余 3 个误报，还原了横线字符分隔的统计表。四个数值均通过同一行的行名、同一列上方的列名和单元格来源框联合核验。例如第 4 页的 `Real GDP × Mean` 为 `7221.17`，命中的原始块和坐标见汇总。

保留的 PLOS 论文中，候选版正确识别了 0/5 个小节，输出 0 个伪小节。10 个完整段落中的连续文字窗由 261/261 变为 258/261。新增三处不连续位于第 2 页正文首段和第 3 页讨论多人同时编辑文件的一段，两段都跨越栏界。锚点仍按预期排序，这个差异说明局部连续性需要独立测量。无 Python 扩展时，这条公式的编号与字符仍可核对，但七个下标的显式结构没有恢复。

## 复现

在本目录打开终端，选择含 `scripts/parse_pdf.py` 的 Skill 目录。以下按仓库内 `benchmarks/reading01/` 和 `skills/parse-scholarly-pdf/` 的布局给出路径。

```sh
python reproduce.py --skill ../../skills/parse-scholarly-pdf --inputs ./cache --out ./run
python reproduce.py --skill ../../skills/parse-scholarly-pdf --inputs ./cache --out ./run-no-site --stdlib-only
python public_summary.py comparison.json candidate=./run candidate_no_site=./run-no-site
```

程序在首次运行时下载六个源文件，校验 SHA-256 后才调用 Skill。输出目录必须新建或为空。对历史版本运行同一命令、更换 `--skill` 与 `--out` 即可做同输入比较。每次产生三篇论文的页级 JSON、真实渲染预览、逐项 `report.json` 和 `parser-sha256.json`。重复计算已有输出可运行 `python evaluate.py ./run ./recheck.json --inputs ./cache`。依赖安装和异常说明见作品的 `SKILL.md`。

底层的三次解析调用分别选择六张物理页，等价命令如下。

```sh
python ../../skills/parse-scholarly-pdf/scripts/parse_pdf.py cache/mckinney.pdf --pages 1,2 --id mckinney --preview all --seconds 120 --out run/mckinney
python ../../skills/parse-scholarly-pdf/scripts/parse_pdf.py cache/seabold.pdf --pages 2,4 --id seabold --preview all --seconds 120 --out run/seabold
python ../../skills/parse-scholarly-pdf/scripts/parse_pdf.py cache/wilson.pdf --pages 2,3 --id wilson --preview all --seconds 120 --out run/wilson
```

## 核验方法与局限

* 用作者源选定短锚点，并对照六页渲染图标注物理页、左右栏及顺序。55 个锚点提供 49 个同页相邻关系。定位要求命中原页的一个或多个有 ID 的块，并且各块均位于指定栏。位置范围是页和栏，未逐字标注真值框。主要锚点及顺序先于运行历史版本固定。[gold.tsv](gold.tsv)
* 从完整作者段落经 Unicode NFKC、大小写折叠、去除空白标点后，每 16 个字符取 24 个连续字符的窗口，并覆盖段尾。计数反映局部连续性，省略了标点和大小写，也不测多余内容。提取页的行内引文位置、排版差异和 PDF 连字均可能影响读数。原版与候选使用完全相同的文本窗。[fulltext.tsv](fulltext.tsv)
* 两栏内的 14 个标题用作阅读顺序锚点。统计章节召回和精确率时，加上 Seabold 第 4 页的 References，构成六页完整的 15 个小节清单。输出块须独立、角色为 heading、文字精确匹配，且所在栏正确。预测中额外的标题单独计数。文章总标题和箱体标题单独处理。
* 表格的每个数值须在自己的单元格内，与同一行的行名、对应列上方的列名匹配。页级表或逻辑表均可计入，后者的单元格证据须有实际原页块 ID 和局部框。公式按同一编号块内希腊符号的顺序及七个下标逐个检查。四项表格数据和一条公式均来自 Seabold 原始排版。[structures.json](structures.json)
