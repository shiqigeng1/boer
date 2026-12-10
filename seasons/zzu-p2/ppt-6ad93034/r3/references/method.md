# 方法、接口与完成标准

## 决策范围

本作品聚焦“证据可追踪的学术演示局部迭代”。生成阶段解决页面叙事与证据错配，编辑阶段解决指定页修改波及模板和其他页的问题。通用论文精读算法、科学绘图模型和 Office UI 自动化不是独立交付目标，可由运行时工具完成。

## 输入

1. 案例对象：`case_id`、原始 `output_contract`、受众、时长、语言、页数和明确的编辑要求。
2. 事实材料：实际 PDF、正文/研究记录、原始数据表、原始图像。先读内容再判断学科与结论。
3. 演示材料：模板、起始 PPT、可选的页面布局或槽位规则。
4. 页级计划：`slides[]` 中每项支持 `role`、`claim`、`bullets`、`evidence`、`speaker_notes`、`layout_name`、`body_placeholder_idx`、`evidence_placeholder_idx`。图片以 `figure={path,source,placeholder_idx}` 或 `figure={path,source,position_inches}` 指向真实材料。浮图位置依次为左、上、宽、高（英寸）；宽或高取 0 表示按比例由另一边确定。
5. 编辑单：`slide` 为从 1 开始的实际放映序号，`changes[]` 和可选 `notes_changes[]` 包含形状选择器、精确 `old`、`new`、`expected_occurrences`。`source` 与 `reason` 记录修改依据。

若计划中存在 `starting_deck` 或 `source_pptx`，创建入口拒绝把该路径用作输出。源 PPT 和输出的解析后绝对路径相同也会被拒绝。

### 连续文本与视觉换行的匹配边界

`old` 使用字面精确匹配，不启用空白归一化。一个 `a:p` 内的连续 `a:t` 节点按文档顺序拼接，因此同一词被不同字体的 `a:r` 拆分后仍能整体替换。遇到 `a:br` 或 `a:tab` 时停止当前连续片段；各片段分别计数，不把边界两侧拼起来形成原本不存在的词。不同段落同样不合并。

`inspect` 用 `\n` 表示手动换行、用 `\t` 表示制表符，与匹配的边界模型一致。若错误地搜索跨行拼成的词，编辑器报告实际匹配数为 0，不生成输出；此时应核对可见分行，并按所需行内文本分别修改，而不是通过删除换行绕过约束。中文、英文、数字或由字体变化产生的多个 run 都按这一规则处理。

形状名称不保证唯一。先 `inspect`，存在同名重复标签时使用形状 ID，必要时同时校验名称；只按名称得到多个匹配时拒绝执行。表格文字、组合形状中的文字与备注页正文都要使用各自实际对象选择器，不能通过整页拼接匹配来代替对象定位。

## 输出和可追溯性

运行期建议结构如下；实际文件名服从案例契约。二进制产物只在运行时生成，不属于文本 Skill 提交包。

```text
/app/output/
├── presentation.initial.pptx
├── presentation.edited.pptx
├── evidence-map.json
├── change-records.json
├── render-verification.json
├── source-manifest.json
├── environment.json
├── run-log.md
├── result.json
└── renders/
    ├── initial/  # actual PDF, slide-001.png ..., render.json
    ├── edited/   # actual PDF, slide-001.png ..., render.json
    └── diff/     # target before-after and pixel-difference images
```

`source-manifest.json` 记录每个真实输入的相对路径、字节数和 SHA-256；不要记录或上传凭据。`environment.json` 记录 Python、创建后端、渲染器、Pillow 与可用字体，不声称未检测的软件版本。

页级证据映射建议按 `slides[]` 组织：

```json
{
  "slide": 2,
  "role": "result",
  "claim": "source-supported claim",
  "content_items": [
    {
      "item": "exact value or statement used on slide",
      "kind": "source_observation",
      "source": {"file": "paper.pdf", "page": 6, "section": "Results", "figure_or_table": "Table 2"},
      "locator_detail": "row and column, supplementary field, or verbatim phrase",
      "uncertainty": null
    }
  ],
  "visuals": [{"file": "actual-figure.png", "source": "paper.pdf p.6 Fig. 3", "transform": "aspect-ratio preservation only"}],
  "speaker_notes_status": "written"
}
```

`kind` 可取 `source_observation`、`computed_from_supplied_data`、`interpretation`、`task_requirement`、`missing`。计算项另记录脚本、公式、输入字段及精度；解释项不得写成原文结果。未能定位的来源不能以 `page: 0`、虚构 DOI 或自行补全的标题代替。

## 平台结果契约

`result.json` 必须直接保留原案例 `output_contract` 要求的全部字段，增补 `case_id`、`status`、来源、输出路径、不确定性和修改记录时不得删除或改名原字段。审计器识别 `fields` 对象、JSON-Schema 风格的 `properties/required`、`required` 列表、字符串数组和“字段名—字符串说明”对象；其他结构返回失败并提醒人工映射，防止静默丢掉未知字段。

建议状态机器：

| 状态 | 必要条件 |
|---|---|
| `completed` | 可编辑 PPT、约定页数与备注、科学内容核对、证据映射、真实 PDF/PNG、目标修改及非目标页检查全部完成 |
| `partial` | 有可用的部分结果，但材料、模板、创建后端、字体、渲染或任一验证未完成；逐项说明影响 |
| `failed` | 不能生成有效主产物，或缺少事实来源导致主任务不可继续 |

视觉检查须写入 `run-log.md`：实际查看了哪些页，发现何种裁切、遮挡、字体替换或图注问题，如何修复，哪一版是最终稿。不得仅复制 `status: rendered` 作为目视检查结论。

## 差分判定

`edit` 对原 PPTX 的 ZIP 部件逐个复制未压缩数据，只序列化目标页 XML 和请求的目标备注页 XML。它不依赖 Office 二次保存，因此可以避免整册序列化造成的额外变化。复制并保存修改后，包级报告列出新增、删除、变化和未变化部件。

`verify` 的严格条件是：

1. 实际放映页数不变；
2. 包级变化集合为目标幻灯片及明确请求的备注页，无额外新增、删除或修改；
3. 每个形状选择器只命中一个对象，新文本存在且应移除的旧文本不存在；
4. 两版都由 Office 渲染器导出相同数量、相同尺寸的页面 PNG；
5. 目标页有实际像素变化，每个非目标页与初始稿逐像素完全相同；
6. 人工查看目标页前后对比图，并回归初始稿已有的科学内容和模板要求。

像素相同不证明初始稿正确；像素变化也不证明修改科学上正确。这两种判断分别由逐项证据核验与视觉审查完成。

包级白名单不能发现获准的目标 XML 内部对其他对象的连带修改。存在重复标签、表格或组合形状时，应对目标页及请求修改的备注页另做对象级比较，报告实际对象键、每个对象的 XML 哈希和变化集合：仅指令选中的对象允许变化，未选的同页形状、表格框、组合形状及其子对象必须保持结构、坐标、样式和内容；备注页未选的幻灯片图像/页码占位符也应保持。随后逐页目视检查真实渲染，并分别统计误改对象与需要依据原稿返工的对象。该方法针对本入口不新增/删除对象的文本编辑，其他结构操作应另行扩充验证契约。

## 依赖与降级

- Python 3.10+：必需。
- Pillow：真实像素 diff 必需；缺失时明确失败，不以文件名或文件大小相似代替。
- Windows PowerPoint COM：可选创建后端与实际 PDF/PNG 渲染器；需要 pywin32 和已安装的 PowerPoint。首轮样例曾使用 PowerPoint 12.0。
- `python-pptx` 1.0.x：非 Windows 创建和显式模板适配使用。优先用运行时预装包；无此包时不虚称模板适配已完成。
- LibreOffice 与 `pdftoppm`：非 Windows 实际导出路径；导出 PDF 后再栅格化，避免用自制图片声称 Office 渲染。

PowerPoint 桥接负责原生标题、正文、证据文本框、备注及原图插入。`python-pptx` 路径按名称选择版式、按占位符 ID 填充并写入备注。缺少槽位时显式报错或选择有记录的替代槽位，不删除母版、不静默退回默认模板。显式模板中已经存在普通页面时，脚本要求调用者决定是否保留；局部改编应走 `edit` 工作流。

## 已知限制与失败处理

| 情况 | 处理 |
|---|---|
| 论文或数据缺失 | 不填造内容；保存可复用的页面骨架与 `partial` 结果，列出缺失对结论的具体影响 |
| PDF 是扫描件或解析为空 | 渲染后 OCR/目视复核；无法识别的数值标为无法确认，不按印象补全 |
| 图源只有位图 | 优先引用原图；未提供原始数据时不声称精确重绘 |
| 模板槽位不足 | 记录缺槽位置，使用相邻可编辑文本框或运行时 Office API，检查继承和版心后再导出 |
| 字体缺失 | 检查实际导出字体与替换情况；选择可用兼容字体重渲染，不用“已嵌入”空口保证 |
| 编辑旧文本/选择器不唯一或不匹配 | 不生成编辑稿；重新 `inspect`，修改锚点后再执行 |
| 需要新增/替换图片、改变表格结构或动画 | 精确文本编辑器不处理；在副本上明确实现，按实际涉及部件扩展白名单并重复全部验证 |
| 渲染不可用 | 保留可编辑 PPT 与检查报告，状态降级，不声称渲染比较通过 |
| 非目标页有差异 | 整体验证失败，回到保留的初始稿定位原因；不删除 diff 以制造通过 |
| 目标页无明显像素变化 | 视为修改未生效或导出失效，检查文本和渲染器，而不是接受包级修改作为视觉证据 |

本轮本地试跑覆盖了 python-pptx 1.0.2 创建可编辑四页稿、Open XML 文本边界修正、同页对象级检查、兼容 Office COM 的真实 PDF/PNG 导出与 Pillow 像素差分。COM 应用返回名称为 `Microsoft PowerPoint`、版本 12.0，PDF 元数据的 `Creator` 为 `WPS 演示`；只记录这些实测字段。

本机未安装 pywin32，因此本轮没有执行依赖它的 `windows_office.py`，而是通过测试目录中的兼容 COM 调用完成实际渲染；随附后端及无后端时的失败处理未删除。LibreOffice 路径本轮未运行，不从 Windows 渲染结果推断其页面效果。新文字的换行匹配、原来正确的字体拆 run 替换、重复名称消歧和另一份留出材料均须在相应实际运行时再次复核。
