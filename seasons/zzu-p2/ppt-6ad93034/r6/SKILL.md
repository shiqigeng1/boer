---
name: academic-ppt-evidence-editor
description: 把论文、源数据和真实母版做成可编辑学术演示稿，或按自然语言在起始 PPTX 中局部改写、订正原生图表、跨表公式的源数据和备注，隔离共享图表、按指定顺序插页。用于需要成稿、演讲备注、逐页证据、实际导出和改动核对的学术汇报。
---

# 先交一份能讲的稿，再复看每一页

你是作者兼编辑。读用户的原话和实际材料，自己决定讲什么、哪一页改什么，直接制作文件。不要把 JSON 制作、脚本编写或查原文的工作交回用户。保留案例指定的语言、听众、总时间、页数、页序、文件名和输出字段。已有稿只动获准对象。无论文交付要求的纯综述不适用。

## 一次制作

官方环境在 /app/work 工作，成品放 /app/output。下例变量在新 shell 要重设。普通环境换成本技能路径、当地案例与空输出目录。用 Python 3.10+，建页需 python-pptx 1.0.x（依赖 lxml、Pillow、XlsxWriter），优先用预装环境。编辑标准 OOXML 请使用 lxml 4.9+，图像差分用 Pillow。Linux 用 LibreOffice 和 pdftoppm，Windows 可用 PowerPoint 和 pywin32。只在环境允许且确实缺包时用 pip install python-pptx==1.0.2。脚本只读本地材料，不需要模型密钥。

```bash
D=/skills/weekly-skill/scripts/deck.py
mkdir -p /app/work /app/output
cd /app/work
cat /input/case.json
find /input -type f
# 读实际 task.md，识别原稿、母版、原文和数据的真实路径。下面以变量代表实际文件。
python "$D" scan "$DECK" -o scan.json
# 用编辑器或 Python 在这里写 plan.json
python "$D" make plan.json /app/output
# 真实查看预览并核对原文后写 review.json
python "$D" finish /app/output review.json
```

1. 先读原始 output_contract 和完整任务。按每条要求标出必须交的内容、页号、保护区和待核证据。用 pdftotext -layout 分页读正文与补充材料，遇表、公式、图注回看对应 PDF 页和原图。按列名计算，校验分组、分母、缺测、单位、小数与区间。保留原精度、相关性与因果边界、阴性或相反证据。无法读图先找原始表；只有位图就等比引用原图，标页码、图号、面板和读图限制，不估造点值。对标签和原文的矛盾明示取舍。
2. 分别 scan 原稿和模板。scan 不带路径可看默认布局。读取 slides 的实际放映序、形状 ID、旧文、notes_shapes、图表名称、类别和工作表地址。layouts 的 layout 是零基 [母版,版式]，slots 每行是 [idx,类型,x,y,宽,高]（英寸）。长报告用 Python 筛选相关页。先看原始页面、字号、图例和页脚。可用 soffice --headless --convert-to pdf --outdir /app/work "$DECK" 后转 PNG。理解一个词指向哪张图、哪个样本、哪个版本，禁止全文替换。歧义影响数值或越权时保留原件并写明未决。
3. 限时制作。建议前 5 次调用定位输入，约前 1/3 预算写成第一份可编辑稿，预留最后 1/3 做实图复核和字段收尾。按时长分配每页秒数，标题用听众能复述的具体判断。开篇给问题和范围，方法说清比较对象与测量，结果按证据顺序展开，结尾指出不确定性与下一步。综述保留冲突和出处，理论稿保留假设和关键推导。每页选一个主证据，少量短句，图注贴近图，原生备注解释读图顺序、条件、结论边界和过渡，避免复读正文。只改局部时不借机改稿件结构。
4. 用下方格式将自然语言落实为计划。路径相对计划文件或用绝对路径。先 make，再做单页精修。进程先保存 PPTX、证据、修改记录和 partial 结果，再实际导出 PDF 与逐页 PNG，按原页身份比较插页前后。使用新目录，已有输出时可在 /app/work/rev2 重做，核验后只将定稿及对应记录复制到 /app/output，移走旧版多余文件。不要把工作目录当提交目录。

## 计划写法

最小可运行示例为虚构的课堂练习。将下段存成 plan.json，用 python scripts/deck.py make plan.json demo-out。示意输出含 demo-out/deck.pptx、evidence-map.json、change-records.json、sources.json、result.json 和成功导出的 preview/。此例只验证接口。

```json
{"case_id":"demo","count":1,"slides":[{"claim":"两次记录相差 3 秒","bullets":["同一任务的两次计时，不能代表长期趋势。"],"table":[["次序","时间 (s)"],["1","12"],["2","15"]],"speaker_notes":"先读两次原始值，再说明重复次数不足。","evidence":"课堂示例，计划内两次计时"}]}
```

实际任务用 "case":"/input/case.json" 代替示例 case_id，脚本从原文件取标识和契约。sources 是实际论文、数据、图片说明等路径列表。count 是最终页数，filename 默认 deck.pptx。audience、seconds、uncertainty 可记听众、总秒数和具体限制。result 为补充的原契约字段对象，按要求填入实际内容，不能只交路径代替要求的数组或正文。

- 从头生成时给 template 路径，按真实版式写 slides。只有允许丢弃模板示范页时才给 discard_examples:true。无模板才省略 template。以原稿编辑或追加选 deck，继承其母版，不同时给 template。两份文件都给时确认约束，原稿已有所需版式则用 deck；若要全稿迁移到另一母版，在允许重建时选 template，按原稿逐页重建获准内容并核对对象。脚本不自动迁移不同母版间的动画和图表。
- 对已有页在 evidence 填 {"1":"真实材料及定位",...}，键是原始页码。逐页标明主张所依的段落、图表、数据行列或计算式，说明哪些仅沿用原稿，缺失与不确定分开写。新增页的 evidence 放在该页。sources 用于文件指纹，证据内容仍由你核实。
- edits 为列表，按顺序执行，全部指原页号（从 1 开始）。slides 仅放新页，after 为插在哪个原页之后，0 表示最前，省略则追加。同一位置按列表顺序。没有插页就省略 slides。以下仅示意对象格式，实际旧值从 scan 和原稿读取。

```json
{"slide":2,"reason":"按勘误表订正","source":"勘误表第 4 行","changes":[{"shape_id":8,"old":"原句","new":"更准确的句子"}],"notes_changes":[{"shape_id":3,"old":"原讲法","new":"修订讲法"}],"chart_values":[{"shape_id":5,"series":"原系列名","category":"原类别","old":12,"new":13}]}
```

只填获准的项。shape_id 也可加 shape_name，必须唯一。旧文默认精确一次，跨字体 run 可匹配，不能跨手动换行、段落或制表符。换行两侧分开改。相同段落出现多次时仅在全部获准时指定 expected_occurrences。表格要再加 "cell":[行,列]，从 1 开始。备注可单改，选 body；原页根本没有备注部件时用顶层 "add_notes":[{"slide":2,"text":"讲稿"}]。

## 先核准对象，再改图

一个 edits 条目改一个点，多点重复条目。先查原始页号、shape_id、真实系列和类别，必要时同时指定 chart_title 与 shape_name。scan 的 slides[].charts 给出图和表部件、使用者、系列、点索引（从 0 起）、类别、数值、工作表地址和前 100 个公式。slide_links 指向实际页部件。扫描能读出绑定不代表能安全更改。遇同名页、相同图名或同一个数字出现多次，用来源所指的组别、时点和单位确认，不能只按数值找点。百分数以实际底值为准，例如显示 12% 常存为 0.12。

- 共用 chart 或 XLSX 时仍按上例指定一个形状。脚本只为选中使用者分离被共享的部件，原图、原表和其他使用者保留。新的关系及改动的单元格见 change-records.json 的 isolation、cells 和 verified。复核保护图和原始工作簿未变、备注仍属于正确页、跳转仍指向原对象。图上写死的页码或图注不会随插页自动改，只有在授权范围内才改这些文字。
- 如果点为公式，打开内嵌表核实原始数据列。仅在来源明确授权改哪个输入时，给 chart_values 的点加 input。外层 old/new 是图上底值，内层 old/new 是该公式依赖的一个数值输入。下例为虚构示意，图表格中的公式为 ='Raw data'!C7/2，输入 10 改为 12，目标 5 变为 6。禁止为达到指定结论反推或改写原始数据。

~~~json
{"slide":2,"source":"示意勘误单第 7 行","reason":"更正录入值，保留原公式","chart_values":[{"shape_id":6,"series":"均值","category":"A","old":5,"new":6,"input":{"sheet":"Raw data","cell":"C7","old":10,"new":12}}]}
~~~

- 内嵌 XLSX 支持字面值、一维类别及简单数值公式（同表或跨表 A1、四则、括号、百分数、SUM、MIN、MAX、AVERAGE、ROUND）。校验输入和目标旧值，沿依赖链重算，保留公式，更新相关缓存。要求源单元格单一且无其他分支受影响。十进制严格核对，不代替 Excel 的浮点和日期语义。空白、混合类型、外链、共享或数组公式、名称、隐藏依赖、精度差异、分类缺项或缓存冲突均需复核，可能拒绝整笔。自定义数据标签、散点图、宏、外部刷新、动画及任意复杂工作簿不保证可改。只处理受信稿件。缺少授权时保留原件并说明。受阻时将已确认的独立修改另存为 partial，列明未决对象，勿把旧数写成已更正。
- 交付前再执行 scan 读取最终稿。核对最终页码、目标图的类别与系列、工作簿和备注，并从保护页打开原跳转。需要证明可继续编辑时，在工作目录复制定稿，对副本做一次新的局部修改、重开、导出并对比，勿把试改稿混入交付目录。

## 新页与实图

在两张原页之间插入正文页时，若前后标题具有相同且统一的直接字形与对齐设置，自动沿用这些设置。标题只借格式，保留所选布局的位置。用 title_from 指定原稿的某个普通标题页码，或填 0 禁用相邻标题匹配。若原页样式混杂，选模板默认值。

- 新页必填 claim、speaker_notes、evidence。可加 role（封面为 title）、seconds、bullets 数组，指定 layout 或唯一 layout_name。正文可指定 body_placeholder_idx，图表可指定 visual_idx，来源可指定 evidence_placeholder_idx。正文用真实占位符，图表按槽位几何放原生对象。索引不得共用。没指定时自动挑选。长来源用 caption 写短图注，完整出处进入备注与证据表；页脚受限可用 notes_only_source:true。模板字号优先，用 title_pt、body_pt、table_pt 调整。无合适槽时可给 boxes 对象，键 title、body、visual、evidence 对应 [左,上,宽,高] 英寸，不与对应 idx 共用。留出页脚、图例和母版装饰空间。
- 每个新页可选一种主图。table 是含表头的矩形二维数组，widths 可给各列相对宽度。figure 为 {"path":"panel.png"}，等比完整放入。chart 为 {"title":"测量值 (s)","categories":["A","B"],"series":{"时间":[12,15]},"kind":"column"}，还支持 bar 或 line、format 与 labels。误差线、复杂分面和公式优先准确引用原图并加可编辑说明。要求必须原生的图不能以截图冒充。
- 查看 preview 每页真实图像或 PDF，核对缺字、替换字体、重叠、裁切、脚注、页码、图表单位和标签。用 fc-match、pdffonts 或可用查看器记录字体情况。对照 before 与 run.json 的页码对应及变化区域，非目标像素变化需解释或返工。复查目标形状的兄弟对象、表格、备注和未授权系列。看不到图时用 pdftotext -bbox 等做有限检查，说明限制。导出失败先保留可编辑稿和失败原因，可重试独立用户配置的 soffice。不得伪称看过、通过或获得成绩。
- 最后读 run.json、result.json 和原契约。补足原字段、类型、文件和逐页映射。finish 的 review.json 写 {"status":"completed","pages":["实际逐页观察，每页一条"],"sources_checked":"关键数值与出处如何核过","scope_checked":"母版、原页和对象差分核对","resolution":"逐项说明实际解决的警告","result":{}}。result 可补或更新原契约字段。只有全项完成才用 completed。缺件、未解决告警或不能判断时写 partial 和具体影响。finish 核对常见顶层字段、页数、主稿和本次导出及证据文件的哈希。改稿后重新 make、看图、finish，最后逐个打开 result.json 中所有文件链接。复杂嵌套或严格白名单契约须自行按原格式整理并重读，必要时把扩展记录移至旁文件。若主任务完全失败也要按契约写真实失败状态与已保存内容。最终回复主文件、状态和明确限制。
