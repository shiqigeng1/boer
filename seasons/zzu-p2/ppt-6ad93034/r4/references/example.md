# 最小调用示例（合成数据，非正式测试答案）

以下仅演示接口与完整流程，不是固定案例、白板或正式测评结果。所有数值均为合成软件夹具，不是科研数据。假设 `SKILL_DIR` 已指向技能目录，工作目录为 `/app/work/minimal`，输出目录为 `/app/output/minimal`。

## 1. 合成输入

`source-v1.json`：

```json
{
  "case_id": "synthetic-minimal",
  "fixture_notice": "Synthetic software test only; not empirical evidence.",
  "endpoint_percent": 10.0,
  "subjects": 12
}
```

`source-v2.json` 只将 `endpoint_percent` 改为 `12.5`，并保留同样的合成数据声明。`case.json` 示例：

```json
{
  "case_id": "synthetic-minimal",
  "output_contract": {
    "fields": {
      "status": "run state",
      "presentation_edited": "relative path",
      "evidence_map": "relative path",
      "render_verification": "relative path"
    }
  },
  "slide_count": 2,
  "task": "Generate 2 slides, then revise only slide 2 to source-v2."
}
```

`page-plan.json` 示例：

```json
{
  "case_id": "synthetic-minimal",
  "slides": [
    {
      "role": "title",
      "claim": "Synthetic intervention study",
      "bullets": ["Editable presentation fixture", "No empirical inference"],
      "evidence": "source-v1.json: case_id and fixture_notice",
      "speaker_notes": "All values are synthetic."
    },
    {
      "role": "result",
      "claim": "Synthetic endpoint: 10.0%",
      "bullets": ["n=12 simulated subjects"],
      "evidence": "source-v1.json: endpoint_percent and subjects",
      "speaker_notes": "Version 1 reports 10.0%; this is not a real finding."
    }
  ]
}
```

## 2. 创建、检查和真实导出

在 Linux 或 Windows 的 python-pptx 环境执行：

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" create \
  --plan /app/work/minimal/page-plan.json \
  --output /app/output/minimal/presentation.initial.pptx \
  --out /app/work/minimal/inspection.initial.json \
  --backend python-pptx
```

Windows 已安装 PowerPoint 和 pywin32 时，可选择 `--backend powerpoint` 新建空白稿。若案例提供真实模板，追加 `--template /actual/path/template.pptx`。

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" inspect \
  --pptx /app/output/minimal/presentation.initial.pptx \
  --out /app/work/minimal/inspection.detailed.json

python "$SKILL_DIR/scripts/pptx_guard.py" render \
  --pptx /app/output/minimal/presentation.initial.pptx \
  --outdir /app/output/minimal/renders/initial
```

从实际 `inspection.detailed.json` 中取目标标题的形状名称。本示例空白稿生成的名称为 `SlideClaim`，但其他模板不能沿用此假定。

## 3. 编辑指定页文本

`edit-instruction.json`：

```json
{
  "case_id": "synthetic-minimal",
  "slide": 2,
  "reason": "Apply explicitly supplied synthetic source revision 2.",
  "source": {"file": "source-v2.json", "locators": ["endpoint_percent"]},
  "changes": [
    {
      "shape_name": "SlideClaim",
      "old": "Synthetic endpoint: 10.0%",
      "new": "Synthetic endpoint: 12.5%",
      "expected_occurrences": 1
    }
  ]
}
```

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" edit \
  --before /app/output/minimal/presentation.initial.pptx \
  --after /app/output/minimal/presentation.edited.pptx \
  --instruction /app/work/minimal/edit-instruction.json \
  --out /app/output/minimal/change-records.json

python "$SKILL_DIR/scripts/pptx_guard.py" render \
  --pptx /app/output/minimal/presentation.edited.pptx \
  --outdir /app/output/minimal/renders/edited

python "$SKILL_DIR/scripts/pptx_guard.py" verify \
  --before /app/output/minimal/presentation.initial.pptx \
  --after /app/output/minimal/presentation.edited.pptx \
  --instruction /app/work/minimal/edit-instruction.json \
  --before-render-dir /app/output/minimal/renders/initial \
  --after-render-dir /app/output/minimal/renders/edited \
  --diff-dir /app/output/minimal/renders/diff \
  --out /app/output/minimal/render-verification.json
```

这是纯文本请求，保留 `pptx-guard-verification-v1` 和六项检查，不需要也不应混入图表证明。备注正文沿用同样的精确 `old`/`new` 合约，通过 `notes_changes` 单独指定已有备注形状。

## 4. 示意输出

下面是**示意 JSON**，其中尖括号须替换为真实结果；不能使用它冒充运行记录：

```json
{
  "case_id": "synthetic-minimal",
  "status": "<completed|partial|failed>",
  "presentation_edited": "presentation.edited.pptx",
  "evidence_map": "evidence-map.json",
  "render_verification": "render-verification.json",
  "sources": ["source-v1.json", "source-v2.json"],
  "uncertainties": ["<any unresolved source, software or visual-check issue>"],
  "change_records": ["change-records.json"]
}
```

完成 `result.json` 后运行 `audit-result`。只有在真实文件生成、目标文本变更、非目标页逐像素一致并经过目视复核后，状态才可写为 `completed`。

## 5. 原生图表单点数值订正

本例仍为合成软件夹具。假设已有一个真实可编辑 PPTX，其中包含原生图表、另一组系列、同页表格和独立绑定的控制图表；不假设任何图表/形状 ID、工作簿文件名、工作表名或缓存索引。修订来源 `synthetic-revision.csv` 的表头为 `chart_title, series, category, old, new, expected_label`，其中一行是 `ExampleGroup - primary, ExampleRate, 2025, 12, 15, 15%`。

先读取实际 PPTX：

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" inspect \
  --pptx /app/output/native-point/presentation.initial.pptx \
  --out /app/work/native-point/inspection.json
```

以实际 `inspection.json` 为准。这里假设它核实了第 2 页准确图表标题 `ExampleGroup - primary`、系列 `ExampleRate`、字符串分类 `2025`，对应缓存索引 1、`Sheet1!B3`，且工作表值和缓存旧值均为 12。派生信息只用于后续命令，不回填成作者必须知道的固定对象 ID。若同页存在同名图表，可在实际检查后增加 `shape_name` 消歧；表格等非图表 graphic frame 不参与标题命中。

`chart-edit-instruction.json`：

```json
{
  "case_id": "synthetic-native-chart-point",
  "slide": 2,
  "reason": "Apply exactly one explicitly supplied synthetic numeric revision.",
  "source": {"file": "synthetic-revision.csv", "locators": ["ExampleGroup - primary", "ExampleRate", "2025"]},
  "changes": [],
  "notes_changes": [],
  "chart_values": [
    {
      "chart_title": "ExampleGroup - primary",
      "series": "ExampleRate",
      "category": "2025",
      "old": 12,
      "new": 15,
      "expected_occurrences": 1,
      "expected_label": "15%"
    }
  ]
}
```

`expected_label` 是可选的非空精确显示字符串；本例要求字面后缀 `15%`，因此同时写入指令和稍后的 FINAL CLI。若实际显示标签只是 `15`，省略这两处精确标签参数，默认按有限十进制等价检查。不能只在命令末尾临时补一个期望值，也不能用数值等价绕过 `%` 或其他单位文本。

分类匹配跟随源类型：本例 `strRef/strCache` 中的 `2025` 是字面字符串，请求 `2025.0` 应退出 2 且无输出。只有另行存在真实 `numRef/numCache` 数字分类时，`2025.0` 才可按有限十进制等价命中数值 `2025`；不要为迁就请求而转换原分类。

### 5.1 编辑前采集 BEFORE 观察证明

以下定位参数来自刚才的实际检查。**第一条 `chart-check` 必须先于 `edit`**。CLI 为兼容旧接口仍把接收数值的参数命名为 `--new-value`，观察源稿时必须传入**旧值 12**，不能传新值 15，也不传 `--expected-label`：

```bash
python "$SKILL_DIR/scripts/windows_office.py" chart-check \
  /app/output/native-point/presentation.initial.pptx \
  /app/output/native-point/native-before-chart-proof.json \
  --slide 2 --chart-title "ExampleGroup - primary" --series "ExampleRate" \
  --worksheet Sheet1 --cell B3 --point-index 1 \
  --new-value 12 --observe-only
```

该调用生成 `pptx-guard-native-chart-proof-v2`，记录源稿的真实旧值、旧标签及所有系列的值/标签/分类；`observation_only=true`、`label_check=observed_only`、`expected_label=null`、`checks.display_label_matches=null`。`--observe-only` 和 `--expected-label` 同时使用会在启动 Office 前被拒绝。观察证明通过不等于最终标签通过，也不能单独交给 `verify` 充当 FINAL。

### 5.2 局部保存、候选渲染和 FINAL 证明

执行局部保存，不将文本/备注请求混合进来：

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" edit \
  --before /app/output/native-point/presentation.initial.pptx \
  --after /app/output/native-point/presentation.edited.pptx \
  --instruction /app/work/native-point/chart-edit-instruction.json \
  --out /app/output/native-point/change-records.json
```

若实际检查派生了不同工作表名、单元格或索引，后续命令必须使用真实值。例如实际绑定可能是带空格的 `Review Data` 和 `Workbook1.xlsx`，不能沿用上例假定。直接范围重叠、共享工作簿或旧值/缓存不一致的拒绝应发生在写出前，源文件不变且无新 PPTX/编辑报告；间接公式影响则可能在写出候选后才由原生快照发现，不能据此宣称完成。

在同一轮、同一后端及相同参数下导出源稿和候选稿；源稿渲染可放在 BEFORE 后、编辑前完成：

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" render \
  --pptx /app/output/native-point/presentation.initial.pptx \
  --outdir /app/output/native-point/renders/initial

python "$SKILL_DIR/scripts/pptx_guard.py" render \
  --pptx /app/output/native-point/presentation.edited.pptx \
  --outdir /app/output/native-point/renders/edited
```

关闭保存后的候选稿，再用**新的独立 CLI 调用**生成 FINAL。这里的值是新值 15，且 `--expected-label` 与指令完全一致：

```bash
python "$SKILL_DIR/scripts/windows_office.py" chart-check \
  /app/output/native-point/presentation.edited.pptx \
  /app/output/native-point/native-chart-proof.json \
  --slide 2 --chart-title "ExampleGroup - primary" --series "ExampleRate" \
  --worksheet Sheet1 --cell B3 --point-index 1 \
  --new-value 15 --expected-label "15%"
```

FINAL 必须 `observation_only=false`、`status=passed`，其 `source` 和两组 SHA-256 对应该候选稿；`presentation_application` 与 `workbook_application` 均须含非空字符串 `name` 和不超过 64 字符、由 2–4 个数字点分组件组成的字符串 `version`（实际后端返回 Microsoft PowerPoint / Microsoft Excel 与 12.0，但校验不要求 Microsoft 或固定 12.0，兼容实际提供者的其他合格值也可接受），上述字段缺失、为 `null`/空白/整数，或版本为单组件 `12`、`bogus`、其他畸形/超长字符串时均失败关闭，默认形成结构化 `partial` 并非零退出，不能九项全通过。`fresh_process_readonly_reopen` 指新 CLI 调用，不保证新的 Office 主进程；激活工作簿可能报告 `workbook_read_only=false`，文件未改动由不保存关闭及候选稿读写前后哈希一致证明。

### 5.3 九项验证和人工复核

使用下述完整 `verify`，两个证明参数都必须提供：

```bash
python "$SKILL_DIR/scripts/pptx_guard.py" verify \
  --before /app/output/native-point/presentation.initial.pptx \
  --after /app/output/native-point/presentation.edited.pptx \
  --instruction /app/work/native-point/chart-edit-instruction.json \
  --before-render-dir /app/output/native-point/renders/initial \
  --after-render-dir /app/output/native-point/renders/edited \
  --diff-dir /app/output/native-point/renders/diff \
  --native-before-chart-proof /app/output/native-point/native-before-chart-proof.json \
  --native-chart-proof /app/output/native-point/native-chart-proof.json \
  --out /app/output/native-point/render-verification.json
```

图表报告使用 `pptx-guard-verification-v2` 和九项检查：既有六项、`embedded_worksheet_and_value_cache_updated`、`native_reopen_display_label_and_workbook_verified`、`unselected_native_chartstate_unchanged`。第八项同时验证 BEFORE/FINAL 的路径、哈希、应用和值/标签；第九项比较未选系列及选定系列非目标点的原生状态。只有九项全为 `true` 才是 `passed`。缺少 FINAL、把观察证明当 FINAL、指令/CLI 精确标签缺失或不一致、间接公式改变未选点，均不得通过；候选稿已存在并不改变这一判定。

纯图表请求的 `requested_text_applied=true` 仅表示空文本集合没有失败。还须核对只改变实际 chart XML 与 XLSX、XLSX 内只有目标工作表被编辑，同页表格及无关包部件保持原字节，并实际查看目标页柱形、线端点和 `15%` 标签是否裁切或重叠。非目标页必须零像素差异，目标页的目视检查不可由自动检查替代。原生系列快照和包白名单不构成对所有 XML 对象、所有 Office/查看器或未支持工作簿的普遍保证。
