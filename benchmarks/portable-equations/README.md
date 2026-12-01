# 用科研论文原排版核验公式

在仅安装 Python 与 Poppler 的条件下，按原 PDF 的物理页找到编号公式，核对上下标顺序、原文保留和位置。运行器使用同一个解释器的 `-S` 模式禁用第三方 Python 包，关闭 OCR，为每个测试页生成真实 PNG 预览。

| 物理页与检验对象 | 上一版 | 新版 |
| --- | ---: | ---: |
| Seabold、Perktold 第 3 页式 (1)，依序检查十个下标 | 0/10 | 10/10 |
| 同作者第 4 页式 (2)，依序检查七个下标 | 0/7 | 7/7 |
| Reikeras 等第 2 页式 (1)，检查六个下标和转置上标 T | 0/7 | 7/7 |
| Reikeras 等第 2 页式 (2)–(4)，堆叠求和式输出明确的原图复核范围 | 0/3 | 3/3 |
| Seabold 第 4 页 18 行 Python 交互代码被加上数学上下标的行数 | 0 | 0 |

三个一维公式的 24 个脚标均附源文本框。去掉标记后逐字符还原解析器记录的原始行及编号。三条有堆叠上下限的公式各自关联了 2、3 和 4 个原块。旧版把式 (4) 中错误映射的引号和井号当作上标；新版提示查看原图并保留原始词框。堆叠公式没有转换为完整 LaTeX 或 MathML。

## 复现

```sh
python check_math.py --skill ../../skills/parse-scholarly-pdf --inputs ./cache --out ./new-run
```

使用前确认 `pdfinfo`、`pdftotext`、`pdftohtml`、`pdftoppm` 在 PATH 上，选择一个新的输出目录。脚本从 SciPy 2010 会议论文集的固定修订版取回两份 PDF 和对应作者排版源，并核对 SHA-256。三条一维公式的上下标取自原始 reStructuredText 的 TeX 表达式。逐式结果、代码行计数与模块指纹在输出目录的 `report.json`。可用同一命令更换 `--skill` 和 `--out` 重测不同版本。

本实验覆盖两篇带有原生文字层的论文。公式字符损坏、二维分数、上下限、矩阵及重叠字形仍应回到原图复核。[Seabold 与 Perktold 的排版源及 PDF](https://github.com/scipy-conference/scipy_proceedings_archive/tree/d015f3f70567a517b23c1c3f559c31792e464dfa/scipy2010/papers/seabold) · [Reikeras 等的排版源及 PDF](https://github.com/scipy-conference/scipy_proceedings_archive/tree/d015f3f70567a517b23c1c3f559c31792e464dfa/scipy2010/papers/reikeras)

## 开封后补测分式

Bergstra 等的 Theano 论文第 2 页式 (1) 曾在留出测试中暴露缺口。开封后按真实矢量横线区分分子与分母，并按词框相对字号及高度核查两层上标。作者原式中四个 `(i)` 分别属于等号左侧两个量、分子和分母中的两个变量。启用 pdfplumber 以及仅用 Poppler 的两个运行都恢复四处归属，所有原词可按块 ID 和词框回查。若横线、分子或分母无法由这些证据验证，分式检测会跳过该候选；此时有可能漏检，应查看原图。复现该例时从下列固定来源下载 `bergstra.pdf` 和 `paper.rst`。[会议归档](https://github.com/scipy-conference/scipy_proceedings_archive/tree/d015f3f70567a517b23c1c3f559c31792e464dfa/scipy2010/papers/bergstra)

```sh
python check_fraction.py --skill ../../skills/parse-scholarly-pdf --pdf bergstra.pdf --rst paper.rst --out ./run-fraction
```
