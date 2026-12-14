---
name: evidence-led-talk
description: "Turn existing research material into a timed, audience-specific academic talk or adapt a starter deck. Use for editable PPTX with master layouts, source-linked claims, speaker notes, Q&A, previews and an original output contract. Excludes standalone summaries and new experiments."
---

# 从听众要做的判断倒推可讲页

## 先交首稿

1. 读 /input/case.json、实际 task.md 和全部原材料。以实际请求为准，列出听众、决策、精确页数、时长是否含问答、锁定内容、必须使用的图表与交付字段。先查整篇的结果、方法、图注、补充和反例。用 `pdftotext -layout -enc UTF-8 /input/实际论文.pdf /app/work/paper.txt`，按换页符定位物理页。双栏串行、公式、扫描件必须打开对应原页，必要时 OCR。不可用领域标签猜数据。
2. `B=/skills/weekly-skill/brief.py`。运行 `python "$B" inspect /input/实际模板.pptx`，有起始稿则在命令末尾加其路径。查看版式名、尺寸、标题和正文占位符、原页顺序与保留区。路径空格要加引号，shell 不持久时每次重设 B。
3. **只写一次紧凑的 /app/work/plan.json**，直接按下方结构覆盖全部页。表格用 grid 绑定记录，局改看 local，多版本用 core 和 cut（见下文），先保证实据、可编辑文字、演讲稿、限制和必需图表。立刻运行 `python /skills/weekly-skill/brief.py`。默认读取上述计划与 case，将 deck、嵌入备注、逐页映射、问答、result.json 写到 /app/output，再限时真实导出。不要先写另一套生成器、长篇分析或临时缩时方案。若总时长另含问答，务必区分 talk_seconds（主讲含翻页）与 total_seconds（含问答的总预算）。建议前 1/3 时间内拿到首版，余量用于补证、排版和验收。工具超时先看已落盘文件。
4. 看输出的 issues 和 check_pace，逐页核原文与实际 PNG，修计划后重跑。若通过，运行 `python /skills/weekly-skill/brief.py --review "写实际查过的页、证据与渲染结论"`。它只复核同一批文件及哈希，不重绘。未查完或有缺陷则保留 partial，指出具体页和影响。最后打开 result.json 按原 output_contract 逐字段核值、类型、路径、嵌套及文件名。原要求优先。

## 计划的最小完整调用示例

下列为合成示意。假设 case.json 为 `{"case_id":"demo","slide_count":1,"output_contract":{"required":["case_id","deck_file","status"]}}`，同目录有真实模板 theme.pptx（Title and Content 版式），和 note.txt，其第一行是 `Pilot: 4 of 10 samples passed. No control group.`。将以下 JSON 存为计划运行上一步命令。实际任务替换所有内容并严格按指定页数编排。

```json
{
 "template":"theme.pptx","layout":"Title and Content",
 "audience":"跨专业组会","goal":"判断能否宣称改进",
 "total_seconds":25,"qa_seconds":5,"buffer_seconds":2,
 "selection":"保留分母和对照缺口，操作流程留在问答。",
 "pages":[
   {"title":"试测中 10 份样本有 4 份通过",
    "body":["没有对照组，无法判断是否改进。","下一步建议在相同条件下加入对照。"],
    "refs":[["note.txt","第 1 行","4 of 10 samples passed. No control group."]],
    "pins":["4","10"],"seconds":18,
    "talk":"先看分母。我们只知道这十份样本的结果。原记录没有给出旧方法在同一组样本上的表现，因此没有差值可比较。",
    "next":"如果要继续试验，应该和谁比？"}
 ],
 "qa":[["能估计提升吗？","缺对照，只能报告通过数。",1]],
 "uncertainty":["抽样方式未提供"],"changes":["将效果判断限定为试测描述"],
 "fields":{"deck_file":"$presentation"}
}
```

示意输出为 `{"case_id":"demo","deck_file":"brief.pptx","status":"partial"}`（节选，待核查）。实际每次在输出目录写 brief.pptx、brief.pdf、slide-01.png 等、notes.md、evidence.json、qa.md、plan.json、render_record.json、result.json。脚本打印短摘要。脚本使用标准库 Python 3.9+，无需安装 python-pptx 或联网。真实预览使用环境已有 LibreOffice（soffice 或 libreoffice）、Poppler 的 pdftoppm、pdftotext。Windows 可选 PowerPoint 和 pywin32。离线复用可指定 `python brief.py PLAN --case CASE --out DIR`。每版单独目录，保留上个可用版本再改。此脚本及流程为随包源码，可在相同输入上重放。

## 让不同听众带走同一份有边界的证据

- 先写一句听众离场后能回答的问题。跨专业先解释对象和读图方法，用日常语言说明单位、分母、好坏方向，再给数据和限制。组会先给进度瓶颈，再给实现、失败对照和下一步选择。答辩说明已有做法的缺口、创新操作及消融。评审把有条件的结论和最强对照提前，再查不确定性、偏倚与外推。用 selection 记录保留、合并和舍弃的具体内容及听众理由。
- 每页一个可检验的标题，body 是短句数组，首句给解释，其他行承载条件、量级或限制。数字、公式符号、单位、组别、样本量、时间窗、误差定义与阴性结果逐一核对。结论页在屏幕上写出实质边界。把建议、计算和作者原话分开，保留计算式。图表须有编号、面板、轴与读法。每页 refs 可多条，每条为 [相对 case 的文件或绝对路径, "p.5 Table 2 行列或章节", 连续短原文]。多页拆开，PDF 用从 1 开始的物理页。可用 cite 给出短可见出处，完整定位仍在备注和映射。每条主张对应哪个来源可在页内增加 bindings 对象。pins 选可直接在原页和屏幕找到的关键数字串，派生差值另写 calculation。自动摘录命中无法判断方向与因果。
- 备注 talk 解释为什么、怎么看、什么仍不确定，next 转向下一页或问答。按秒给主要结果留足解释时间，主讲合计 + qa_seconds + buffer_seconds = total_seconds。仅明确允许时加 backup 为 true 的零秒备用页。check_pace 是粗略估算提示，按实际语言、数字朗读和停顿检查；有真实计时则用实测。超时先压背景和枝节，保留比较及限制。qa 每行 [问题, 含证据和回答边界的口语答案, 对应实际页号]，优先准备方法、数据或对照、外推三类。未知就说材料未给出。
- 短长多版本共用核心证据，分别调整页序和解释深度。在各子目录运行，最终按原契约合并根 result.json、case_id 与各版真实相对路径。反查每版都能从主讲页复述关键比较、数值及不能推出的结论。

真实试讲或 TTS 后可在计划顶层加 rehearsal，包含 method（说话者或标明 TTS、声线和语速）及 seconds（按主讲页顺序的实测秒数数组，含过渡）。只录入对应本稿的实测，改口播后须重新测。逐页超时会被标出，先在固定总预算内从有余量页调秒，再考虑删减，核实缓冲够翻页。无实测则省略。

复述检查时遮住讲稿，只看主讲页。让非本领域读者指出每个缩写对应的对象、比较方向和分母，让评审批出改变数据集或对照后哪些推论失效。如果必须靠口头提醒才能区分两类比较，就在表题或过渡页直接写出“固定了什么，换了什么”。有限制的设计用它的具体名称作主语，避免把单个方案推广到整个方法族。

## 先锁定证据，再换听众或缩时

给自己画一条最短讲述路线。听众需要判断什么，改变了什么，与谁在什么条件下比，有多大差别，有什么不能推出，下一步选择是什么。为每一项在原文找最小可核实片段。先查全文中会改变决策的反例、次要终点、样本量、区间与缺失数据。按听众的疑问排顺序。长版多讲一条能改变判断的依据，短版优先合并背景或把操作细节移到问答。把删减了哪一条、为什么、留到哪一页写入 selection。保留问答时优先回答方法、对照与边界，每个回答能翻到具体证据页。用原文复算差值，百分率相减用百分点，不能把组间差当作因果或显著性。

**结构化数据**。看清文件头和筛选条件，用原始数据生成可编辑表，避免手抄。页级 `grid` 会自动补全 table 和逐行 refs，可直接配合正文和其他文献 refs。例（合成）：

```json
{"grid":{"file":"run.csv","records":[2,4],"columns":["site","arm","error"],"labels":["地点","方案","错误率"]},"cite":"run.csv · 记录 2、4，同一测试集"}
```

UTF-8 CSV/TSV，首条记录是列名，按解析后的记录编号，含引号的跨行字段只算一条。columns 和 labels 可省略，原列名精确匹配，改显示名时核单位，不改原值。多切片保留区分行的全部键，检查选中与跳过的原行。表格可直接写 table 加 refs，优先用原表头，locator 写 `row 2`、`rows 2-4`，摘录为对应记录。程序对照引用区间内的整行，允许按原列名调序。另起列名且列数一致则按原顺序，一页多表、转置、派生统计、单位变换请单独重组并人工复核。不要删引用来消除警告。自动核验不判断筛选理由、讲稿全部语义和因果方向。

**跨版本必做**。在初稿顶层填 core，指定主讲画面必须同时出现的短语、来源和可选的原表头及关键行。role 至少包括 result、limit。用同样方式锁住问题、关键方法和结论。来源对应 refs，excerpt 是其中一段。单版也建议使用。示意：

```json
{"core":[
 {"role":"result","source":"run.csv","tokens":["东区","8%","6%"],"header":["地点","方案","错误率"],"rows":[["东区","A","8%"],["东区","B","6%"]]},
 {"role":"limit","source":"notes.txt","excerpt":"one site","tokens":["仅一个站点"]}
]}
```

换受众可重排主张，改写解释与问题，保留经核定的行、分母、单位和限制。不给非专业听众留未解释的行话。解释比较前先讲清高低好坏和一次观测的含义。评审版可先给决定性比较，再讲偏倚和待补证据。用同一 core 检查两稿；译文需另核含义。结果中的 supports、cell_sources、route 和 timing 可用于交接。

**现场要求少讲一页**。只在原任务允许改版时运行 `python brief.py cut 原计划.json 取舍.json 新计划.json`，然后用对应的新约束照常生成和 review。原计划显式写全时间字段。取舍文件示例（原有四页，第 2 页是可省的铺垫）：

```json
{"order":[1,3,4],"seconds":[15,30,20],"total_seconds":80,"qa_seconds":10,"buffer_seconds":5,"live":true,
 "selection":"略去第二页术语史，直接比较方案，边界留在末页。",
 "edit":{"1":{"next":"请看同一地点两种方案的错误率。"}}}
```

order 与 edit 的键用原页号，只有跨页处强制重写 next。若改变听众，同时提供 audience、goal、改写页和 qa。问答中的原页号会自动转为新页号，若删了对应页，在取舍文件重写完整 qa，仍用原页号。live 为 true 保留实体页数，跳过页标 backup，备注零预算，照 route 手动跳转（不自动放映）；false 会移除被略页并重排，仅用于新建。保留页码以外的正文中手写的页码、嵌套 fields 和话语连接仍需人工核准。使用 grid 时把原计划放在案例目录的工作副本旁并保持相对路径。每版复测朗读，不继承旧录音；不能缩时则指出冲突。

## 只修改授权部分

按 inspect 返回的形状名，在 starter 副本用 keep 锁非目标页，准确转录 title、body、refs、seconds，原备注逐行保留，无原备注时把新增口播作为外置说明，明确限制。只改原页某个文字框、表或备注时在那页设置 `"local":true`。只写获准替换的单段单 run 文字框，例如 `"replace":{"Heading":"新标题"}`。原生表按 `"table_shape":"对象名"` 配合同尺寸 table 或 grid 原位改单元格。填好修改后的实际 title、body、cite 与 refs 用于映射。默认重写该页备注，禁止改备注则加 `"keep_notes":true`。local 不新增来源框，需可见引文时用 replace 改原出处。多 run、组合对象、已有复杂图和无法定位的形状需在副本上另作精确编辑。不要对锁定页或必须保留的母版做整体重绘。另存实测，核未改页及备注、对象数量和表格可再编辑。

## 模板与契约

- 输入文件相对 case.json，工具不改原件。新建用 template，layout 可写实际版式名或 slideLayout2.xml，页级同名键可覆盖。改稿加 starter，沿用原文件和原版式，pages 与原顺序一一对应。仅替换允许改动的标题、正文和讲者备注，按需加来源、表或图。无占位符时明确指定原文字框 title_shape、body_shape 的名称；未指定会新建。原页需完全保留时用 keep 为 true 并如实转录原页及原备注到映射，人工核对。脚本不自动跨母版移植、拆并原页或修复复杂动画；模板不同、只准局部修改、已有复杂图表须原位更新时，按任务额外编辑副本并重新渲染、更新哈希和映射。不得用重建整套幻灯片规避保留义务。
- 每页可加 `"table":[["组别","结果"],["试测","4/10"]]` 生成原生表格，或 `"image":"绝对路径.png"` 等比嵌入真实图裁剪。二选一，图不能代替整页文字。可设 split 为正文占比（默认 0.37）。图缺失时注明原因，保留经核实的数据和文字。图小或字体替换须回看原图和预览。全局 font 默认主题，ink、title_ink、accent 用主题色名或六位 RGB，title_pt、body_pt、cell_pt、cite_pt 控字号。title_rect、body_rect 为 [左,上,宽,高]，单位磅，可逐页覆盖。检查横竖比、边距、页脚、重叠、溢出和公式。无可用模板时只在允许时改用环境提供的默认 PPTX，并记录。
- 脚本支持常见必需字段列表、属性对象和直接字段字典。内建 case_id、status、main_result、presentation、page_evidence、speaker_notes、qa、preview、sources、uncertainty、change_log、timing、render_record、artifacts、issues。契约含 delivery、discussion、verification 时自动组合交付清单、带页码和回查位置的问答、版本与复核信息，按实际字段类型检查，可覆盖。顶层 versions 写版本与冲突取舍，qa_sources 写和 qa 同序的答复定位数组，省略则引对应页来源。额外字段用 fields 填写真实值或 "$内建键" 引用，支持在 fields 的对象和数组内引用内建键，复杂嵌套按原契约核实。例如指定深层路径可写 `"fields":{"files":{"deck":"$presentation","preview":"$preview"},"order":"$route"}`。缺项会以 null 列出。状态或格式要求不同则按原契约最终校正。输出路径须与实物一致。
- 缺材料、无法判断、工具报错分别说明。优先保住真实证据与可用文件。无渲染器时可 --no-render 存首稿，后续补导出；不要用画出来的缩略图替代。仅在可复核内容和预览齐全时报告完成。
