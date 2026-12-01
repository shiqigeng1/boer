# 跨行分组与跨列表头同时存在的实验表

RoBERTa 论文物理第 9 页左栏的表 6 使用两层列标题。同名模型分别出现在开发集和测试集两个行组里，部分结果未印数值。留出检验首次暴露该表无法自动还原；开封后纳入开发诊断。[论文](https://arxiv.org/abs/1907.11692)

Poppler 对这一页导出的 SVG 将表格横线画为狭长实心矩形。解析器按页面变换恢复深色细条的位置，以成组边线、重复数值位置、父子表头及有来源的行组标题共同验证结构。开发集和测试集两行各四个值在两种依赖环境中都能按组定位。按 SQuAD 1.1 EM、F1 和 SQuAD 2.0 EM、F1 排列：

| 原始行组 | RoBERTa |
| --- | --- |
| Single models on dev, w/o data augmentation | 88.9、94.6、86.5、89.4 |
| Single models on test (as of July 25, 2019) | 空白、空白、86.8、89.8 |

两个空格均有物理页和推断区域。检查原页解析出的全部字词，两个区域均无词中心。若长行名伸入未使用的数值区域，工具会标为 `label_overhang_review`，发布器要求回看定位。标有 † 的四项数值保留标记。SQuAD 2.0 中测试行相对开发行的印刷数值差分别为 +0.3 和 +0.4。

精确组名或唯一的开头词能筛出一组，同时匹配两组的前缀返回零个确定答案。两种环境均拒绝将空白填零、将长行名占用的位置当作空格、引错组、漏掉 †，以及组名缺失或有歧义的发布。五类图形对照覆盖深色细条、白色细条、透明细条、厚色块和三角形。

准备 Python 3.9+、Poppler 和下载的原 PDF。增强环境可安装 pdfplumber。

```sh
python -B check_sectioned.py --pdf roberta.pdf --skill SKILL_DIR --out standard
python -B check_sectioned.py --pdf roberta.pdf --skill SKILL_DIR --out portable --portable
```

程序首先检查原 PDF 指纹，随后实际解析、查询、发布并运行拒错验证。`report.json` 记录字段与原始错误，`result.json` 保存源框和结果。此处只衡量已开封的公开论文。
