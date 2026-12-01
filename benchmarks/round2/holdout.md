# 两批独立科研文献检查

隔离范围以页面和检验项为准。在寻找公式开发样本时，公式开发者用程序扫过天气论文的 RST 数学指令，命中零条，未查看该文正文、PDF、页面版式或本实验的题目和答案。ResNet 的测试表格和全部最终预期值均在开发冻结后才披露。

每批先对作者排版源文件和 PDF 原页人工核对，锁定问题、真值和它们的 SHA-256，再运行解析器。对应的 freeze.json 文件记录了锁定时间和输入指纹。第一批在首次测试后向开发者披露，随后用来诊断和回归。第二批只在最后一轮代码冻结后向开发人员披露。实验所用的 CPU、双栏版式、论文领域或电子版样本均无法代表全部使用场景。

## 第一批，先盲测后诊断

Ioannidis 论文物理页 5 有三栏正文，Table 4 占两栏，独立的期刊 JATS 确认两个小节和两处跨栏拼接。表体在 JATS 中是图，三个期望值直接以原页确认。Bergstra 等物理页 2 的双栏正文、脚注和编号公式与作者排版 RST 核对。[PLOS Medicine 论文](https://doi.org/10.1371/journal.pmed.0020124) · [SciPy 归档原稿](https://github.com/scipy-conference/scipy_proceedings_archive/tree/d015f3f70567a517b23c1c3f559c31792e464dfa/scipy2010/papers/bergstra)

| 检验 | 上一公开版 | 新版首次盲测 | 披露后修复及回归 |
| --- | ---: | ---: | ---: |
| 三个独立小节命中 | 1/3 | 1/3 | 3/3 |
| 小节误报数 | 5 | 6 | 0 |
| 正文跨栏续接 | 2/2 | 2/2 | 2/2 |
| 按行列查询三个小数并校验物理页与来源 | 0/3 | 0/3 | 3/3 |
| 脚注与标号 | 1/1 | 1/1 | 1/1 |
| 编号公式中四个索引上标 | 2/4 | 2/4 | 4/4 |
| 分子、分母和分数线 | 缺失 | 缺失 | 已给出候选结构及审校提示 |
| 自动案例交付状态 | partial | partial | success |

首次运行后另执行了一次人工救援。审阅者在原图选定三行与列，读取相应词框，逐字验证后恢复了 3/3 个数值。此结果单独记录，与自动查询分别计数。

## 第二批，最终盲测

He 等论文物理页 6 并排出现图示、正文和多张表；表 3、4 对同一个模型有不同的结果，题注明确两者对应的测试条件。以作者 LaTeX 及渲染原页独立核验。Floehr 论文物理页 1 的正文从左栏跨到右栏，与作者 RST 核验。运行用两套依赖环境，包括 pdfplumber 的 Python 和同一解释器以 -S 关闭第三方包的环境。[He 等原文与下载入口](https://arxiv.org/abs/1512.03385) · [Floehr 原稿](https://github.com/scipy-conference/scipy_proceedings_archive/tree/d015f3f70567a517b23c1c3f559c31792e464dfa/scipy2010/papers/floehr)

| 检验 | 上一公开版 | 新版 | 上一版 -S | 新版 -S |
| --- | ---: | ---: | ---: | ---: |
| 表号、行名、列名共同定位到值，三方均有原页证据 | 0/5 | 5/5 | 0/5 | 5/5 |
| 独立小节 | 2/2 | 2/2 | 2/2 | 2/2 |
| 正文连续跨栏 | 0/1 | 1/1 | 0/1 | 1/1 |
| 案例交付状态 | partial | success | partial | success |

五格中包括一处印刷缺失符和一处末尾带零的小数。判据要求保留原样。交付文件实际经 inspect、start、publish 生成，成功版本包含五组、共十五条关联到行名、列名和值的来源记录。

## 复现

从本目录运行，要求 Python、Poppler 及可选 pdfplumber。首次运行可从作者或出版方下载文件；输入内容与冻结的摘要不一致时脚本会停止。原始整篇 PDF、源码归档、图片和全文提取均保存在复现者本地。

~~~sh
python fetch.py first
python evaluate.py ../../skills/parse-scholarly-pdf ./first-run --parse
python visual_rescue.py ../../skills/parse-scholarly-pdf ./first-run
python fetch.py reserve
python reserve/evaluate.py ../../skills/parse-scholarly-pdf ./holdout-run
python reserve/evaluate.py ../../skills/parse-scholarly-pdf ./holdout-portable --portable
~~~

第一批脚本生成 comparison.json，第二批生成 report.json；正常交付文件为 result.json。已测版本、聚合计数和解析程序摘要见 [results.json](results.json)。页眉、复杂表、公式及阅读顺序仍需针对具体任务回看原图，正式比赛成绩由主办方生成。
