# 未参与开发的科研阅读用例

先阅读原论文、核对出版页图和原文，确定两张表格六个值、四个章节、四条用于作答的正文或表注线索。把较难表格的行列分界按页图像素事先锁定。随后保存输入和真值指纹并测试上一公开版本，待新版冻结后运行同样流程。固定标准见 [gold.json](gold.json) 和 [freeze.json](freeze.json)。

Pennington、Socher、Manning 的 GloVe 论文第 6 张物理页包含双栏、合并边线表和同名模型。两行维度都为 300，但语料规模不同，需要同时核对尺寸、规模和准确率。Pedregosa 等的论文在物理页 3、4 说明设计与速度实验。同一张表包含数字、未实现符号和未在一小时内收敛的符号，正文另外给出实验数据集规模。[GloVe 原论文](https://aclanthology.org/D14-1162/) · [Scikit-learn 原论文](https://www.jmlr.org/papers/v12/pedregosa11a.html)

自动结构查询通过表号选择逻辑表，按行名查找，并在同一行核对所有附加条件与列名；判定时每个标题、条件和值都需要物理页与可解析的原词块位置。看图处理另计：审核者先从真实原页抄录几何边界，交给 Skill 的通用 `region_grid.py`。每次使用同一套边界，不能据此评价自动发现边界的能力。发布脚本根据实际输出值和引用写入案例答案，并运行 `case_result.py inspect/start/publish`，以逐字引用验证拒绝错引。表格真值只用于评分。

第四张受测页取自 Scikit-learn 物理第 5 页，专用于额外的扫描检验。研究页先以 110 dpi 光栅化并加 3.8 度偏斜、轻度模糊和低对比度，再生成无文字层的 PDF。四段连续原文共 177 个规范化字母数字字符。将每段与 OCR 输出的最佳局部子串比较，累加最少插入、删除和替换数。结果只衡量四段文字，无法估计整页 OCR 错误率或历史扫描质量。模拟与评分标准另存 [scan-freeze.json](scan-freeze.json)。

## 盲测、开封与复验

| 实测项目 | 旧版 d19156a | 首次冻结的候选 | 两篇论文开封并用于修复后 |
|---|---:|---:|---:|
| 两张表六个带行列限定的值，自动 | 0/6 | 0/6 | 6/6 |
| 从原页人工指定几何边界，六格 | 6/6 | 6/6 | 6/6 |
| 正文与表注线索、章节 | 4/4、4/4 | 4/4、4/4 | 4/4、4/4 |
| GloVe 第 22 式人工审核矩形覆盖上下两个分支 | 未通过 | 未通过 | 通过 |
| 第 22 式的两个分支、条件和指数自动还原 | 未通过 | 未通过 | 未通过 |
| 模拟扫描四段，共 177 字符 | 1 次编辑 | 1 次编辑 | 此轮未重测 |

以上电子版结果在安装 pdfplumber 和禁用 Python 可选包时一致。首次本地案例与修复后的案例都通过发布入口的 34 条逐字引用检查。公式附加项在基线表格与正文测试后、首次检查公式输出前另行登记，具体几何判据见 [formula-freeze.json](formula-freeze.json)。开封后的结果属于定向修复回归。

另选 Gehring 等 2017 年 ICML 论文，只读原出版页，在得知第二次冻结候选的输出前登记新真值和源码指纹。物理第 7 页要求按显卡与 beam 查秒数、证明特定组合在该表未报告，并保留 CPU 核数的可比性限制。物理第 8 页要求区分数据集、RG-2 指标的 R/F 后缀与模型，并计算组内差值。输入、格线和判据见 [新题真值](final-gold.json)、[登记指纹](final-freeze.json)、[候选代码指纹](third-code-freeze.json) 和 [原论文](https://proceedings.mlr.press/v70/gehring17a.html)。

| 此文保留题 | 旧版，常规 | 候选，常规 | 旧版，无可选包 | 候选，无可选包 |
|---|---:|---:|---:|---:|
| 显卡与 beam 均匹配的自动回收 | 2/2 | 2/2 | 2/2 | 2/2 |
| 模型、父数据集与 R/F 叶指标均匹配的自动回收 | 0/4 | 0/4 | 4/4 | 4/4 |
| 看图划格后的带限定值 | 6/6 | 6/6 | 6/6 | 6/6 |
| 特定 beam 缺失、CPU 不可比两条限定 | 2/2 | 2/2 | 2/2 | 2/2 |
| 发布入口校验的逐字证据条数 | 39 | 39 | 25 | 25 |

实际查询给出从 221 秒到 406 秒，增加 185 秒。两个系统分别使用 88 核与 48 核，作者明确提醒 CPU 速度不能直接比较。GTX-1080ti 在该表仅报告 beam 1、5。DUC-2004 和 Gigaword 的 ConvS2S 相对 RNN MRT 的 RG-2 差分别为 −0.03 和 +0.89。无可选包配置在这份独立材料上满足两种表均自动回收、全部字段可核的预登记门槛。常规配置把图中无字网格识别成逻辑表，需原页协助；其首次结果保留在记录中。这批测试未测得相对旧版的独立提升。所有发布均由本地显式问题、标签查找与来源校验驱动。测试中的预置提问、查找标签和原页人工划线没有随 Skill 提交。[实测记录](results.json)

Gehring 论文在上述保留题开封后成为回归材料。最终版修正了空图格抢占表题的问题，这时它在两种配置下均能自动提取 6/6 个限定单元格。相应记录保留了首次表现，后续回归另列。

**最后一项独立验收**在全部修复后选定首篇合格的新论文 Gal 与 Ghahramani，只看原页并冻结问题，随后在常规和无可选包两种环境分别测试物理第 7 页。Table 1 在两组指标下重复使用 PBP 和 Dropout 等方法名。两种环境的全自动均为 **0/3**。从原图分别圈定父表头和数据行列后，两者均为 **3/3**。Yacht Hydrodynamics 的 PBP 和 Dropout 平均 RMSE 分别为 1.02 ±0.05 和 1.11 ±0.38。Year Prediction MSD 的 Dropout 平均 LL 为 −3.588，标准误栏印为 NA，正文说明 Year 只用了一个随机划分。两项科研问答均通过逐字验证，35 处证据均能回查。此页未参与修复。[原论文](https://proceedings.mlr.press/v48/gal16.html) · [预登记](last-gold.json) · [输入、原图与代码指纹](last-freeze.json)

## 本地复现

```sh
python fetch.py
python evaluate.py ../../skills/parse-scholarly-pdf run --parse
python publish.py ../../skills/parse-scholarly-pdf run
python evaluate.py ../../skills/parse-scholarly-pdf run-portable --parse --portable
python publish.py ../../skills/parse-scholarly-pdf run-portable
python formula_probe.py run
python final_probe.py ../../skills/parse-scholarly-pdf run-third --parse
python final_publish.py ../../skills/parse-scholarly-pdf run-third
python final_probe.py ../../skills/parse-scholarly-pdf run-third-portable --parse --portable
python final_publish.py ../../skills/parse-scholarly-pdf run-third-portable
python last_probe.py ../../skills/parse-scholarly-pdf run-last --parse
python last_probe.py ../../skills/parse-scholarly-pdf run-last-portable --parse --portable
```

可从原仓库检出上一版本，替换 `--skill` 对应的路径或上述第一个位置参数后用新目录比较。模拟扫描另依赖 Pillow、ReportLab、Poppler 的 pdftoppm、Tesseract 和 eng 语言包；相同渲染器和字体环境下生成输入后核验冻结的像素 PDF 指纹。不同平台可能生成不同字节，此时应单独报告新输入，禁止沿用已冻结指纹。

```sh
python scan_probe.py --simulate
python scan_probe.py --skill ../../skills/parse-scholarly-pdf --out run-scan
```

实测环境为 Python 3.12.14、Poppler 25.02.0、pdfplumber 0.11.9、Tesseract 5.5.5、Pillow 13.0.0、ReportLab 4.4.9。
