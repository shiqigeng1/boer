# 用论文回答一道有计算、翻译和缺项限定的问题

Gehring 等人的表 3 报告了不同硬件和 beam 的翻译实验。测试从两张 PDF 原页开始，要求回答 M40 上的绝对时间、差值和相对变化，判断另一种显卡的配置是否在表中出现，并将 CPU 对照限制译成中文。案例题目、评价条件和中文译文由本地复核者编写。[论文及 PDF](https://proceedings.mlr.press/v70/gehring17a.html)

用同一语句进行文字查询时，上一版要求各词在同一短片段出现，得到零条结果。新版按问题词排序，首条返回了物理第 7 页表注中 88 核与 48 核的限制。翻译由读者根据该引文完成。脚本枚举表中全部 11 行，确认 GTX-1080ti 只列出 beam 1 和 5，beam 3 在该表的时间交付为 null。对 M40，221 秒与 406 秒导出增加 185 秒、相对增加 83.71%。

普通 Python 环境和禁用第三方包的环境均从 PDF 解析、问题检索、表内筛查经过 `inspect/start/publish` 交付结果及原图。两种环境分别用时 8.94 秒和 8.53 秒，包含本地 CLI 进程启动及有意提交错误草稿的检查时间。该例为已有公开论文开发回归。

十一项反例涉及差值颠倒、把差秒数写作百分比、漏列或编造配置、证据错页、源框偏移、把一个数字的子串当作原数、空译文、附件不存在、文本文件冒充 PNG，以及把缺失运行时间填作零。原已发布结果在十一种错误下均保持相同字节。上一版在使用同一页索引时实际允许了嵌入答案的错页引文。本例只验证一段准确信息的检索、结构化转录和算术，译文的科研含义仍需读者审阅。

从出版方取得 `gehring17a.pdf`。把以下命令中的 `SKILL_DIR` 与 `PREVIOUS_DIR` 替换为实际路径。后一项可省略，指定时应使用仓库提交 `4c53eae` 的 Skill。生成的测试中间件都写入所选输出目录。

```sh
python -B check_workflow.py --pdf gehring17a.pdf --skill SKILL_DIR --old PREVIOUS_DIR --out run
python -B check_workflow.py --pdf gehring17a.pdf --skill SKILL_DIR --old PREVIOUS_DIR --out run-portable --portable
```

复现依赖 Python、Poppler，增强模式可用 pdfplumber。在每次运行的 `result.json` 查看真实问题答案，在 `report.json` 查看每条反例的实际错误信息，`evidence/previews/` 保存根据输入 PDF 渲染的原页。
