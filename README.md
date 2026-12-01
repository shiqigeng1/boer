# 文献文档解析

这个仓库收录玻尔产品周赛「阅读01｜文献文档解析」作品。一份科研 PDF 即可运行。适合从双栏论文提取有序正文，或从多层、跨页表格中按行列查询数据，并回看原文位置。

**[打开本题 Skill](skills/parse-scholarly-pdf/SKILL.md)** · **[本轮独立盲测与复核](benchmarks/round2/)** · **[早期六页对照](benchmarks/real-papers/)**

## 运行

依赖 Python 3.9+ 与 Poppler，扫描件另需 Tesseract 和相应语言包。可选的 pdfplumber 能提供字体和框线信息。解析在本机完成。

```sh
S=skills/parse-scholarly-pdf
python3 -B "$S/scripts/parse_pdf.py" paper.pdf --id paper --out evidence --preview all
python3 -B "$S/scripts/find_evidence.py" evidence/document.json "关键词"
```

先在 `evidence/document.md` 阅读正文，再打开 `structure.json` 检查章节、脚注和阅读顺序。`tables/tables.html` 可查看恢复的表头和单元格。`tables/index.json` 提供每格的页码、区块和位置，能追溯重复表头以及跨页行。实际渲染在 `previews/`。

## 验证方法

公开对照使用论文原 PDF 与作者排版源文件或期刊 JATS XML，并保留原页人工标注的阅读顺序。在同一环境内比较两个版本的正文片段、标题类型、行列查询、公式符号与上下标。另用真实论文的跨页目录表以及自建的合并表头、单位变化和图像型页面检查边界。评测方法、分母和未通过项见复现目录。玻尔正式案例与对照由平台提供。

本轮先修复三篇已经公开的开发论文，六页中的 15 个独立小节全部识别，55 个锚点页栏正确，49 对相邻锚点顺序正确，26 段的 747 个规范化字符窗全部命中。随后用未向开发人员披露的论文验证。在最后保留的 ResNet 论文物理页 6，按表号、行名、列名取值由上一公开版的 0/5 提升为 5/5；在天气预报论文第一页，正文恢复跨栏衔接，同页两个章节保持正确。五个表格检查只有一页，适用范围见[实验记录](benchmarks/round2/)。

专项开发中，XRBcats 第 10–11 页从零张已识别表变为一张四列表，恢复 66 条连续记录。第 45 行的说明跨越物理页边界，每段保留各自的页与框。另一个开发样本中，19 个字体映射异常曾使六页原生提取失败；修复后这些页保留了 4,326 个有坐标的词及异常字占位。[XRBcats 原文](https://arxiv.org/abs/2303.16137) · [Attention is not Explanation 原文](https://aclanthology.org/N19-1357/)

对于扫描件，系统保存 OCR 的原词、坐标、置信度和原图。手写、深度嵌套公式和缺少明确列界的无框表仍需视觉复核。跨页关联保留原始片段及其物理页。当前的逐词自检以选定文字层为基准，无法单独发现原 PDF 字体映射错误或扫描漏字。

本实现参考了本地 LiteParse 技能对词框和页面渲染的使用方式，以及 Docling 与 Table Transformer 对版面、文字及表格结构分别检查的思路。[Docling 技术报告](https://arxiv.org/abs/2408.09869) · [Table Transformer](https://github.com/microsoft/table-transformer)
