# 低分辨率、倾斜重扫与旧 OCR 图层

选用 Edwin Hubble 于 1929 年在 PNAS 发表的六页论文。公开档案 PDF 含 600 dpi 二值扫描图和不可见旧 OCR。第 1 页混排上一篇文章末尾及本篇的标题、作者和开头；第 6 页为结论及引文。作者、数学数字和连续正文均可对照纸本图像。[论文出版记录](https://doi.org/10.1073/pnas.15.3.168) · [公开影印本](https://brianhill.github.io/physics90/resources_unit_5/Hubble1929Paper.pdf)

| 两页指定段落，共 852 个规范化字符 | 上一公开版的字符编辑数 | 本轮版本的字符编辑数 |
| --- | ---: | ---: |
| 从原影印 PDF 指定物理页，强制 OCR | 0 | 0 |
| 同两页转为 110 dpi 直立、纯图片 PDF | 0 | 0 |
| 110 dpi 重扫；第一页 +6.5°，第六页 −6.5° | 525 | 6 |

倾斜版的第一页旧引擎在指定段落无返回词，第六页返回 74 个词；新版两页分别返回 75 和 94 个词。采用校正的运行把每个词框逆变换回原扫描页坐标。比较相同页的自然段时，按原图人工圈定的范围选词、恢复行序，再按 NFKC、大小写折叠、只保留字母数字的口径计算 Levenshtein 编辑数。这项检查同时要求识别出文本并将其放回对应位置。它没有测量所有标点、空格或扫描全文的逐字正确率。

用原 PDF 的默认模式检查作者行时，不可见旧识别层读作 `By EDWIN HUBBLB`，重新从图像识别得到 `By Epwin HuBBLE`，原图印的是 Edwin Hubble。两份识别各有错字。解析器把页面标为需原图核查，并保留两个带框的读数。高置信度不足以决定专名或数值。

## 复现

使用 Python 3.9+、Pillow、ReportLab、Poppler、Tesseract 和 `eng` 语言包。从本目录运行，使用新的结果目录。缺少文件时脚本会下载公开档案并核对 SHA-256。两种版本分别使用同一解释器、OCR 工具、参数和源文件。

```sh
python check_scan.py --skill ../../skills/parse-scholarly-pdf --source hubble.pdf --out run
```

确认 `tesseract --list-langs` 包含 `eng`，`pdfinfo`、`pdftotext`、`pdftoppm`、`pdftohtml` 在 PATH 上。开发验证使用 Tesseract 5.5 和 Poppler 25.02。测试时直接按原页图人工抄录两段，共 382 和 470 个规范化字符，行框按原页 1400 像素高的等比预览测量。输出 `report.json` 含实际耗时、置信计数、重读选择和误差。原始扫描属于历史资料；110 dpi 和倾斜条件由代码从同一原稿生成。这批是两页英文开发样本。

剩余局限包括重度模糊、整页侧转、手写、不规则扭曲以及低置信度的名词。只在选定页需要 OCR 时才打分并考虑重读；正确直立样本无需第二次识别。Pillow 缺失时沿用原有 Tesseract 流程。
