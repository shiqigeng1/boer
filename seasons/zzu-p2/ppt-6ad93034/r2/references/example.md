# 最小调用示例（合成数据，非正式测试答案）

以下仅演示接口与完整流程，不是固定案例、白板或正式测评结果。假设 `SKILL_DIR` 已指向技能目录，工作目录为 `/app/work/minimal`，输出目录为 `/app/output/minimal`。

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

## 3. 编辑指定页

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

完成 `result.json` 后运行 `audit-result`。只有在真实文件生成、目标值变更、非目标页逐像素一致并经过目视复核后，状态才可写为 `completed`。
