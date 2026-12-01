# 在论文原页上检查 Markdown 阅读视图

## BERT 物理第 7 页

本页为已用于开发的 ACL 论文，印刷页码 4177。按列阅读原图并人工抄录全部 23 个系统行名和 78 个数据字段。正文中 Table 2、Table 3、Table 4 的三张 HTML 表依次有 15、11、8 个物理行；前两张的 Dev、Test 各跨两个子列。检查包含所有分组、短横线、数字和 Table 3 的 SLQA+ 行内真实空格。[论文与 PDF](https://aclanthology.org/N19-1423/)

首次阅读核查发现两处问题。编号与版本号中的数字使 “4.3 SQuAD v2.0” 失去章节类型，且按字形拼接的上下标候选把同一行里的英语单词合并。改动后，增强和仅 Poppler 两种环境都恢复了三条章节索引、两行含数学下标的原文字边界。程序检查 16 个正文、脚注和题注地标的唯一性与顺序，三个表的所有行标签和数值字段，以及索引中的每个相对路径和页内目标。脚注 12 从左栏正文标号延伸到页面末尾的脚注段。Table 4 两个 Human 行的 † 和题注解释保留。正文里的 Table 3、Table 4 文字引用可读，阅读索引提供相应题注的链接。

```sh
python -B ../../skills/parse-scholarly-pdf/scripts/parse_pdf.py N19-1423.pdf --id review --pages 7 --out review --preview all --ocr off
python -B check_reading.py review
```

本轮两种环境均得到 23 个系统行、78 个字段、16 个地标、3 个索引章节、2 个保留上下标的逐字行，测试当时的 10 个索引链接全部可解析。脚注与表格上的字形标记保真没有覆盖字重和全部字体细节。表内 BERT 的小型大写后缀在显示文本中可能有分词间隔，检查对模型名允许这一种空格差异。

## GloVe 分段式回看

物理第 6 页的式 (22) 在本轮留出检验中首先暴露整式包围框缺失；该题随即解封为开发诊断。基于编号、同栏左侧等号、邻近且水平对齐的上下两行条件标记建立回看范围，区域内继续保留原块。本例的 5 个块与两个 `if` 词框可回查，增强和仅 Poppler 环境的区域均为 `[112.13, 523.95, 290.27, 560.2]` PDF 点。实际裁出的图像包括左边变量和花括号、两行分支、上下两个不等号、上标、右侧编号。复杂分支的语义及指数归属仍由读者通过原图确认。[论文与 PDF](https://aclanthology.org/D14-1162/)

```sh
python -B ../../skills/parse-scholarly-pdf/scripts/parse_pdf.py D14-1162.pdf --id a --pages 6 --out cases/a --preview all --ocr off
python -B ../../skills/parse-scholarly-pdf/scripts/region.py cases/a/document.json a:p0006:b0032 --pdf D14-1162.pdf --png cases/eq22.png
```

六页公开回归在两种环境均保持 55/55 个定位锚点、49/49 对顺序、747/747 个正文窗口、15/15 个章节。另对照两篇论文校验 24 个脚标、三处二维表达式的回看提示及 18 行代码；源码中带横线的分式在两种环境均恢复分子、分母和四个嵌套上标位置。以上均为本地诊断。
