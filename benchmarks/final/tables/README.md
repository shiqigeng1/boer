# 复核同名方法列与带误差的实测值

用两篇已公开的机器学习论文作开发复核。源 PDF 由读者从出版方下载；脚本校验源文件的 SHA-256、物理页、表号、父指标和方法列。实验不使用比赛案例。

Gal 与 Ghahramani 的物理第 7 页表 1 有两组同名方法列。表体上边线印在两层表头的下方。上一公开版本在普通和基础环境都需要看图划格才能找到三项完整带限定的值；本版用两组题头的实际中心、边线、重复实验记录和数值/误差词框复原。两种环境均能自动查询这三项。十行六列的 60 对估计值与误差和此前依原页固定边界生成的转录逐格一致；该对照对空白差异作归一。两个单词表示一个印刷值时，保留原词，并对估计值、分隔符、误差提供结构化读数。标准误的含义来自表头。Year 数据的离差为 NA，一个划分的限定来自同页正文。[论文及 PDF](https://proceedings.mlr.press/v48/gal16.html)

| 原表行名 | 父表头 | 方法 | 印刷值 |
| --- | --- | --- | --- |
| Yacht Hydrodynamics | Avg. Test RMSE and Std. Errors | PBP | 1.02 ±0.05 |
| Yacht Hydrodynamics | Avg. Test RMSE and Std. Errors | Dropout | 1.11 ±0.38 |
| Year Prediction MSD | Avg. Test LL and Std. Errors | Dropout | −3.588 ±NA |

在 Gehring 等人的物理第 7 页，表 5 的行名由参与计算的层号组成。保留逗号分隔的层号作为一格时，可以用原行名 `1,2,3,4` 和列名 `BLEU` 查到 21.54。[论文及 PDF](https://proceedings.mlr.press/v70/gehring17a.html)

## 复现

在包含本说明和 `check_grouped.py` 的目录，将 `SKILL` 设为实际 Skill 路径，提供出版方的两份 PDF。

```sh
python -B check_grouped.py --skill "$SKILL" --gal gal16.pdf --gehring gehring17a.pdf --out grouped-results
python -B "$SKILL/scripts/find_evidence.py" grouped-results/gal/document.json --table 1 --row 'Yacht Hydrodynamics' --column 'Avg. Test RMSE and Std. Errors' --column PBP
```

`checked.json` 记录实际 CLI 查询和负例。仅输入 Dropout 会命中两个父组。输入不存在的父名时返回零格。在源页副本中删去父表头或移动其位置，恢复器也会拒绝归属。在保留同一文字坐标、移除横线的受控变体上，仍可凭题注和反复出现的误差字段提出表格。测试只覆盖已印出、单行对齐的实验记录；多行嵌套表头、跨多页缺失行等情况仍需核对原图。
