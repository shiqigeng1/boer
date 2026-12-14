---
name: academic-slide-template-adapter
description: "Adapt a scientific presentation to an actual PPTX or POTX template, build editable slides from research materials, or repair a specific slide in place. Use for 学术 PPT 模板与格式适配、换母版、尺寸迁移、局部修改和导出复核."
---

# 学术 PPT 模板与格式适配

**先看交付边界。** 任务限交特定文件时，全部中间稿、检查与预览先在工作区的独立目录生成，再把要求的成品和补全的 result.json 复制到交付根，逐条从该根解析路径。优先用脚本运行，按实际输入只读需要的参考。请勿将工具自动生成的初稿当作最终说明。

**核实导出器。** PowerPoint.Application 是兼容接口，有时实际为 WPS。看 render.json 的 pdf_tools 或用 pdfinfo、PyMuPDF 读最终 PDF 的 Creator、Producer。按实记录，无法确认时仅写接口和未核实项，禁止从命令名推断软件品牌。以下示例均需用实际路径和原合同字段。

先读 /input/case.json、task.md、原稿、指定模板和研究材料，按原始 output_contract 交付。确认页数、语言、时长、受众、版心、讲稿、可改区域与文件名。模板示例提供样式，不能充当论文证据。依据实际材料纠正文件名或领域标签造成的误判。先交可打开的初稿和 partial 记录，再逐页修订。工作区 /app/work，交付区 /app/output，不修改输入与 Skill。

从真实加载目录调用脚本。以下是路径示例，按实际文件替换。Python 3.10+，局改与迁移只需标准库。新建使用 requirements.txt 中的 python-pptx 1.x 和 Pillow。确认 environment/resources.yaml（如有）与实际安装情况，允许安装且有网络时可用 pip --target 装到工作区。缺库时保留已完成的材料和具体失败原因。

~~~bash
S=/skills/weekly-skill/scripts
D=/app/output
W=/app/work
OLD=/input/starting.pptx
TPL=/input/template.pptx
mkdir -p "$W" "$D"
python "$S/finish.py" init
~~~

## 选择最小必要改动

| 需求 | 先做什么 | 避免的损失 |
|---|---|---|
| 只改某页文字、格式、位置或备注，其他区域不动 | 按 A 直接修改起始文件 | 重建导致的母版、链接、公式或动画变化 |
| 整册换母版、尺寸或版式，保留原内容 | 按 B 迁移原稿，检查图片及图层 | 换掉信息背景、拉伸图表、漏改尾页 |
| 论文加模板新建，或明确要求重新编排 | 按 C 写入实际模板 | 复制示例文字、重造数据、丢失限定条件 |

混合请求可先用 A 在工作区精确改文，再以该副本走 B。保留两次审计及原件哈希，另与原稿逐处核对。增删页、重排和图表改数需要明确授权，检查真实播放顺序、每页备注、缓存和内嵌工作簿。单改表格不会更新图表。用户只给样图时注明无法继承母版。旧 PPT 或新建用的 POTX 可用现有 Office 转副本，记录转换及字体替换。

## A　局部编辑

普通文字替换优先只写匹配文字的原始 XML 字节，交叉核对同一树的语义结果。local-audit 中 text nodes only 表示只改文本节点，样式或几何修改才通常需重写对象。无需为清理无关格式另存成品。

按 [references/local.md](references/local.md) inspect 取得真实形状 ID、文字、坐标与备注。把授权内容写成规则数组，先锁定页码、表格行列、精确原文和可变范围。只改局部字样须保留同段其他 run。使用点为单位。示例仅表达调用格式。

~~~bash
python "$S/local_edit.py" inspect --source "$OLD" --out "$W"
# edits.json 例如 [{"page":2,"id":"4","find":"Unit","replace":"Units"}]
python "$S/local_edit.py" run --source "$OLD" --rules "$W/edits.json" --out "$D" --name adapted.pptx
python "$S/local_edit.py" verify --source "$OLD" --rules "$W/edits.json" --out "$D" --name adapted.pptx
~~~

local-audit.json 逐部件与原件和授权修改回放比较。规则必须独立回到任务核准。按下文同设置渲染原稿到工作区，另外保存原稿清单 before.json。用原稿中获准改变的矩形生成 areas.json，格式如 {"2":[[45,21,400,72]]}，左、上、宽、高均为点。给 finish.py index 和 check 同加 --before "$W/before.json" --areas "$W/areas.json"，用 Pillow 查 scope.json。阈值为任一通道差大于 12，边界余量 2 像素。只改备注应当无画面差异。检查区域内是否误伤别的对象，区域外差异须解释或修复。

## B　整册迁移

迁移会将与旧设计共享的备注母版主题关系指向新主题。独立备注主题保留原件。复核备注内容、版式和印记，不为改元数据手工重建整册。

~~~bash
python "$S/migrate.py" inspect --source "$OLD" --template "$TPL" --out "$W"
python "$S/migrate.py" run --source "$OLD" --template "$TPL" --out "$D" --rules "$W/rules.json" --render
python "$S/migrate.py" verify --source "$OLD" --template "$TPL" --out "$D" --rules "$W/rules.json"
~~~

无额外规则时写空对象 {}。run 会重置 result.json 为 partial。--render 已导出时不用重复渲染。inventory.json 记录图层来源、可能的透明度、布局框、实际 idx、图表缓存和表格。先导出或阅读原稿，打开媒体确认内容，再决定每页如何迁移。

- 目标母版和布局的图形随设计部件继承。旧母版标识随旧设计移除。若有科学内容嵌在旧母版或布局，先提取到授权副本，记录来源，否则明确缺口。模板示例页上的独立装饰不会自动继承，要求保留时按原件另行放置。
- 本地图片背景默认转为底层独立图片，未知用途先保留并复核。信息图用 "background":"content"。纯装饰仅在有依据时用 "background":"decoration" 或 "decorations":["9"] 指定普通图片 ID，必须写 reason。不得凭透明度、重复或尺寸删图。图片连同透明标注、比例尺、箭头须共同等比定位。全幅重合图片尝试自动配准，其他情况显式写 overlays，键为上层 ID，值为底图 ID 或 background。
- changes.json 给出每页映射，按真实设计选版式，用标题、正文、专用占位符及通用内容槽。图表、表格与图片仍是原生对象。必要时按布局部件路径指定 layout、用 slots 指定 idx、用 sizes 指定字号，缺槽或显著碰撞时用 boxes 设点坐标。下列规则仅为语法示例。

~~~json
{
  "1":{"background":"decoration","reason":"brief explicitly retires cover pattern"},
  "2":{"background":"content","overlays":{"7":"background"}},
  "3":{"layout":"ppt/slideLayouts/slideLayout4.xml","slots":{"4":2,"5":1},"sizes":{"2":28},"boxes":{"5":[54,122,250,205]}}
}
~~~

integrity.json 比对真实页面对象、图片引用与配准、表格、公式、图表、工作簿、链接、备注、版式、母版、主题及设计媒体。审查几何警告和所有遮挡，尤其是旋转、组合、内部跳转、隐藏页和深色图表。主题键 dk1 未必较暗，使用实际色值。复杂叠层、动画、语义和可见性仍需看图或播放。实际丢失内容时不能报完整。

## C　新建和授权重组

读 [references/slide-spec.md](references/slide-spec.md)，先完成逐页证据定位，再写 plan.json。用实际布局名称或从 0 开始的 layout_index。此路线框用英寸，字用点。注意正文、脚注和页码不可侵入模板边饰。

~~~bash
python "$S/pptx_adapter.py" inspect --deck "$TPL" --report "$D/template-report.json"
python "$S/pptx_adapter.py" build --spec "$W/plan.json" --output "$D/adapted.pptx" --report "$D/changes.json" --evidence-map "$D/evidence-map.json" --notes-output "$D/speaker-notes.md"
python "$S/pptx_adapter.py" audit --spec "$W/plan.json" --deck "$D/adapted.pptx" --report "$D/layout-audit.json"
~~~

保留正式标题和否定限定。研究问题、方法、结果、局限和结论按听众安排讲解秒数和过渡。标题、正文、图表、脚注、备注逐项回到原文页节、图号、表格行列或数据键。读完整来源和附录。用 pdftotext -layout 取文，遇公式和乱码用原 PDF 渲染复核。重算派生量，写明单位、组别、比较方向、时间窗、分母、样本量与不确定性。分别标注观察、计算、推断和未知。无原始数据时等比插入原图，注明只能移动图像。不能从像素猜测数据重画。

有槽先用槽。无兼容槽时沿版心显式定位并记下偏差。长标题先换行或扩大标题区，正文溢出先精简重复信息或分栏。优先标题 28、正文 18、坐标 14、脚注 11 pt，按任务覆盖。不要擅增页或极端缩字。默认按明确实色处理文字对比，强制固定颜色时可在 defaults 设 auto_contrast 为 false。检查表格自身底色。静态 audit 比对原始图片字节与模板链，Office 再保存可能重写 XML，在副本做后续测试。

## 导出、判读和交付

~~~bash
python "$S/render_slides.py" --deck "$D/adapted.pptx" --pdf "$D/adapted.pdf" --output-dir "$D/pages" --manifest "$D/render.json" --dpi 120
# 下例为迁移。局改用 --route local --source "$OLD"，新建用 --route build --template "$TPL"
python "$S/finish.py" index --route migrate --source "$OLD" --template "$TPL" --material /input/task.md
~~~

默认寻找 LibreOffice 或 Windows PowerPoint，PDF 转 PNG 需 pdftoppm。可用 --native-png 另导 PowerPoint 页面作比较。无工具时保留 PPTX 及具体失败记录。不要用重绘缩略图冒充预览。检查 PDF 页数、字体替换、每张 PNG 的标题截断、图例、数值换行、遮挡、比例、对比和页脚。核对每页备注与实际论文，不以计划或自检代替原文。在副本里选一个非科学文字改动、保存、重开，复查母版、可编辑数据、图片和链接。每次修改交付件后重做审计、导出和受影响页复核。

index 生成部分结果、页级回读和文件哈希，可重复 --material 纳入实际来源。补齐 case_id 与原合同所有字段及类型，包括主文件、证据、讲稿、变更和未解决项。路径相对交付根。evidence 每页含 page 或 slide_number 和来源定位，保留原合同指定的映射文件。按实际核对写 review.json，示意结构如下。逐页填实际观察，禁止预填。render.json 是导出时快照，最终目视结论以 review.json 为准。可同步更新清单及清理导出时的待审占位文本。

~~~json
{"deck_sha256":"<final file SHA256>","pages":[{"page":1,"visible":false,"source_checked":false,"observation":"pending"}]}
~~~

完成核源与看图后才可填 true，并在 result.json 里清除已解决的不确定项、按合同标状态。将上面 index 命令改为 check 重跑，核对实际文件与目标哈希。无法判定、缺件和运行失败分别说明，保留能用的文件与 partial 或 failed。辅助检查器按通用字段工作，若合同有不同字段或类型，遵循原合同并另做等效验证。旧版 check_delivery.py 仅用于含 layout-audit、render-manifest、render-review、source-manifest 等完整旧格式的新建目录。

## 合成调用示例

~~~bash
python "$S/../examples/minimal/make_fixture.py" --output-dir "$W/example"
python "$S/pptx_adapter.py" build --spec "$W/example/slide-plan.json" --output "$W/example/demo.pptx" --report "$W/example/build.json"
~~~

示意输出为可编辑四页 demo.pptx 和 build.json。按 C 可继续审计、导出。合成值仅说明接口。
