# 最小调用示例（合成数据，非正式案例结果）

## 输入与目标

- `source.md`：明确标注的合成材料；不代表真实实验。
- `plan.json`：同一证据账本生成 `short-review`（评审，300 秒总额含 60 秒问答，4 页主讲 + 1 页备用）和 `long-group`（组会，900 秒总额含 180 秒问答，7 页主讲）。
- 短版保留 12 个模拟样本、20.0/15.0/5.0 分钟、25.0%、限制与源结论；次要中位数移到备用页，并记录 `compression_changes`。
- 核心主要结果与限制在 `plan.json` 中声明 `page_tokens`，因此只删页面数字而保留证据 ID 的短版会失败；长版也必须比短版增加至少一条主讲证据。

## 调用

以下命令只使用 Python 标准库；路径按实际 Skill 安装目录调整：

```bash
python scripts/talk_guard.py check-plan \
  --plan examples/synthetic-two-version/plan.json \
  --report /tmp/synthetic-plan-check.json --strict
python scripts/talk_guard.py export \
  --plan examples/synthetic-two-version/plan.json \
  --outdir /tmp/synthetic-export
```

由 Agent 用可用演示工具按 `plan.json` 生成 `short-review.pptx` 与 `long-group.pptx`，再运行：

```bash
python scripts/talk_guard.py check-deck \
  --plan examples/synthetic-two-version/plan.json --version short-review \
  --deck /tmp/synthetic-output/short-review.pptx \
  --report /tmp/synthetic-output/short-review.deck_check.json
python scripts/talk_guard.py render \
  --deck /tmp/synthetic-output/short-review.pptx \
  --outdir /tmp/synthetic-output/short-review-render \
  --expected-slides 5 --backend auto
```

长版将 `--version`、deck 名和预期页数改为 `long-group`、对应文件与 7。每版都须检查实际 PNG，而非仅依赖退出码。

若有人工秒表或真实朗读生成的逐页记录，保存为 `short-review.rehearsal.json` 后运行：

```bash
python scripts/talk_guard.py check-rehearsal \
  --plan examples/synthetic-two-version/plan.json --version short-review \
  --timings /tmp/synthetic-output/short-review.rehearsal.json \
  --report /tmp/synthetic-output/short-review.rehearsal_check.json
```

`[Time]` 按标签精确匹配，计划 30 秒而备注写 130 秒会返回 `NOTES_TIME_MISMATCH`。

进行中减少时间的调用形状如下（断点 ID 必须来自实际计划；只有在存在合法整页路线时才会生成恢复计划）：

```bash
python scripts/talk_guard.py recover-plan \
  --plan /path/to/presentation_plan.json --version VERSION_ID \
  --at BREAKPOINT_SLIDE_ID --cut-seconds 120 \
  --switch-seconds MEASURED_JUMP_SECONDS \
  --out /path/to/recovered_plan.json --report /path/to/recovery_report.json
```

恢复只重用断点后的既有页面、备注和备用页；核心 token、结论或限制无法保留时会失败，而不是把备注时间改小。`switch_seconds` 与 TTS/真人朗读时长分开报告。

## 示意输出

下面只展示接口形状，数值来自上述合成计划，不冒充平台正式运行结果：

```json
{
  "schema_version": "evidence-led-talk-validation/v1",
  "case_id": "synthetic-two-version-001",
  "status": "passed",
  "summary": {
    "errors": 0,
    "warnings": 0,
    "versions": 2,
    "core_evidence_records": 5
  },
  "scientific_content_certified": false
}
```

实际导出包含两版页级 `evidence_map.json`、`qa.md` 和验证记录。`scientific_content_certified` 始终为 `false`，提醒使用者机械检查不替代源文科学复核。
