---
name: academic-slide-template-adapter
description: Adapt an existing scientific presentation or paper to a required PPTX/POTX master. Preserve editable charts, tables, speaker notes, claims and citations. Use for 学术 PPT 母版套用、原稿迁移、格式适配、图表重排、论文汇报和逐页渲染复核.
---

# 学术汇报模板适配 · 4.0

先交可重开的文件，再做逐页校正。命令从真实 Skill 目录调用。示意变量按题目替换，禁止把模板演示内容当作论文证据。

## 先辨认材料

读取 /input/case.json、task.md 和材料目录（含子目录），核对案例编号、原始 output_contract 的全部层级与类型、听众、时长、语言、页数、禁止改动项、交付文件名和模板要求。找到 resources.yaml 时核对环境。先把 case_id、原合同各键、暂缺理由和 partial 状态存入 /app/output/result.json。中间过程只放 /app/work。禁止修改 /input、Skill 或抓取外链内容。记录所有使用文件的相对路径、版本和 SHA-256。任何差异以原始文件和当前请求为准。

- 给了原稿且要求编辑或迁移，走 A。**直接处理原稿，保留整册**。只有用户允许改动的内容才可改。不要手抄幻灯片重建全稿。
- 只有研究材料或明确要求重新组织，走 B。即使要重组，也先读起始稿逐页确定保留、移动或合并的范围。不得用默认空稿代替指定模板。
- 先确认哪份是旧稿，哪份是目标模板。结合母版、示例渲染和正文判断。区分真正版式和仅画在示例页上的装饰。若证据不够，记录歧义，交付安全部分。旧 .ppt 先用已安装 Office 在工作区转副本并检查差异。A 可读标准 .potx。只给了参考图时明确无法继承真实母版。

## A · 整册直接迁移

Python 3.10+ 标准库即可迁移、验签和读清单，无需安装包。先用实际文件一次跑通。示例输入是一份组会旧稿和一份院系母版，路径仅示意。

```bash
S=/skills/weekly-skill/scripts
D=/app/output
W=/app/work
mkdir -p "$D" "$W"
OLD=/input/old.pptx
TPL=/input/faculty.pptx
python "$S/migrate.py" run --source "$OLD" --template "$TPL" --case /input/case.json --out "$D" --render
```

示意输出为 adapted.pptx、adapted.pdf、pages/slide-01.png 等、notes.md、inventory.json、changes.json、evidence.json、integrity.json、render.json 和 **partial 的 result.json**。先检查退出码和每页警告。脚本不生成科学结论，不会自动通过目视验收。可用 --name 指定 PPTX 文件名。每次 run 都重写初稿，先在工作区保存你的证据与合同补全内容。仅盘点用 inspect 替换 run 并去掉 --render。小预算下先生成，再查清单的相关页，避免把全部 XML 或长篇正文放入对话。

1. 核对 inventory.json 的页序、图表缓存、工作簿路径、表格和对象 ID。对照实际源文件核对单位、分组、样本量、时间窗、误差棒和分母。原图表与原始数据有冲突时保留原稿、准确标出冲突，不代替作者修改。原稿中的文本公式和 OMML 沿原对象保留，检查上下标、数学符号和字体。
2. changes.json 逐对象列出实际版式、源与目标 idx、位置（点）、继承方式和改动。按标题、副标题、正文、图、表、双栏等角色选位，先用专用插槽，再用通用对象槽。普通文字继承目标几何与字族，局部字号按容量控制。原生图表和表格在槽内明确写入尺寸，图片等比容纳。原有母版背景由目标替换。空源占位符可移除。多余内容分栏或保留自由对象，须查警告。整页纯色底图按实际主题 RGB 对比选前景，复杂底图须人工看。不得掩盖水印或实验数据。
3. 可按 **实际** layout 名或部件路径和形状 ID 调整。示例 `/app/work/rules.json` 为 `{"2":{"layout":"ppt/slideLayouts/slideLayout4.xml","roles":{"8":"body"},"slots":{"8":2,"9":1},"sizes":{"8":19}}}`。只填需改的项，交换槽时同时给出两端。可指定 `"ink":"tx1"`，或在缺槽或确有碰撞时用 `"boxes":{"8":[55,108,300,210]}`（点，左上宽高），显式定位会覆盖继承。带 --rules "$W/rules.json" 重跑。宁可换可用版式、增加文字区域，也不要减掉限定语。固定页数下不要擅自拆页。
4. integrity.json 将原稿的页序、文字片段、数学、表格网格、原生对象、媒体、外链、备注、图表及其嵌入文件与新稿比较，并沿 layout → master → theme 读取模板原件比对。看 issues、geometry_review 和目标索引。脚本检查的是文件结构，不能证明图文科学正确、动画正常或视觉可读。检查模板样例文字是否彻底消失、示例页特有的必需标志是否需另行迁入。自由组合、SmartArt、混合色块、多个母版、特殊字体、垂直文字、隐藏页和交互动作均需重点检查。

**内容改动授权**。若明确要求补讲稿、重排页序或修改指定原文，在工作区复制起始稿后对副本逐处编辑，保留原始和副本哈希、页码映射、原句和修改理由，再以副本作为 OLD。对未授权区另与原件比较。缺备注时只在允许添加的情况下写入 notesSlide，不用无依据的解说填空。原稿只作格式迁移时，缺失信息在旁注标明。不得以修改后的副本自证没有越界。

## B · 论文建稿或授权重组

查阅 references/slide-spec.md。此路径额外使用 requirements.txt 中 python-pptx 1.x 与 Pillow，优先用现有环境。安装获准且确有网络时才装到工作区。缺包且无法安装，使用可用 Office 工具或已有真稿走 A，明确未完成项。先读原论文全文，包括附录、图注、表注和限制。用 pdftotext -layout 和按页栅格化核对乱码、公式、误差棒与编号。只从真实材料取图；OCR 逐项回看。以一页一条有边界的主张安排研究问题、方法、证据、限制和结论，为听众分配秒数，讲稿含自然过渡。给每页标题、正文、图表和备注分别保留页码、章节、图表号或数据行列。区分直接观察、算式与输入、推断和未知。保留否定与置信范围。

```bash
python "$S/pptx_adapter.py" inspect --deck "$TPL" --report "$W/template.json"
# 写入真实 plan.json，layout_index 从 0 开始，框的单位是英寸
python "$S/pptx_adapter.py" build --spec "$W/plan.json" --output "$D/adapted.pptx" --report "$D/changes.json" --evidence-map "$D/evidence.json" --notes-output "$D/notes.md"
python "$S/pptx_adapter.py" audit --spec "$W/plan.json" --deck "$D/adapted.pptx" --report "$D/audit.json"
python "$S/render_slides.py" --deck "$D/adapted.pptx" --pdf "$D/adapted.pdf" --output-dir "$D/pages" --manifest "$D/render.json"
```

指定实际版式，不臆测第一张就是封面。优先保留主题字体和颜色，按占位符区域放置正文与证据。无原始数值时保留原图及引用并说明只能移动、裁切。不可推测数据重画。不要把静态图称为可编辑图表。检查实际嵌入图片、引用及遗漏，计划对照无法发现计划本身缺失的内容。

## 两条路径都要完成

- 优先用已有 soffice/libreoffice 和 pdftoppm。Windows 可用 PowerPoint。无渲染器或导出失败，保留实际 PPTX、错误和 partial。缺 pdftoppm 可用现有 PDF 栅格工具另行逐页导出并如实记录哈希和工具，禁止用重画预览替代。用 fc-match、pdffonts 或等效工具检查字体回退。必要时记录替代、重排再导。
- 打开每页 PNG 和 PDF，核对页数、字形、对比、边界、行尾、页脚、图例、标注、长标题、数字换行、图片比例和备注。不要从清单通过推定图片通过。不要用无关背景色遮盖碰撞。复查所有报警，改后重渲染。换主题与修改文字只在测试副本做，重开检查，不把测试字样交付。
- 补全原合同。按真实字段与类型整理 result.json，保留 case_id、主结果、实际相对文件路径、逐页主张到原文的证据、变更、来源版本、时长分配、限制与状态。若合同封闭，把额外信息放在单独文件。缺材料、无法判断、执行失败分别说明。A 自动提供的是旧稿定位，必须继续映射到随附论文或原始数据。原稿有误也须记录。明确哪些判断仍待人工确认。
- 在 render.json 所指复核表以逐页实看记录替换 PENDING。另写 review.json，含 render.json 的 deck_sha256、pdf_sha256 和 pages 数组。每行含 page（1 起整数）、source（具体证据）、visual（实际观察及偏差）、notes（备注核对）、decision（通过才填 pass）。若使用其他字典组织原合同，保留这份独立记录。清除过时的预览或草稿。只在核对后声明 complete。
- 复验时执行下列命令。B 仅用第二条并去掉 --source。验收失败保留可用文件和准确限制。核对状态、字段类型、闭合的 JSON Schema 及文件名仍由你负责。

```bash
python "$S/migrate.py" verify --source "$OLD" --template "$TPL" --out "$D"
python "$S/check_delivery.py" --case /input/case.json --out "$D" --source "$OLD" --template "$TPL" --report "$W/check.json"
```

不要推断隐藏案例、伪造评测、用纯文字交付代替可保存的文件。遇到超时优先保住实际文件、证据链和诚实的未完成说明。
