---
name: run-lightflows-zh
description: 通过 CLI（lightflow 或等效的 python3 -m lightflow）执行、检查和恢复现有的 Lightflow DAG 工作流。适用于运行、预演、查询状态、可视化、处理 operator_action 人工关卡（EXIT_CODE=2）或恢复失败的运行。启动时直接执行 start，无需预读清单或 actions.py。
---

# 运行和恢复 Lightflow 工作流（`run-lightflows-zh`）

> 要编写新工作流，请参阅[创建 Lightflow 工作流](../create-lightflows-zh/SKILL.md)。

## 快速执行规则

1. **只读 `SKILL.md`，然后直接执行 `start`**。启动前无需读取 `lightflow.yaml`、`actions.py` 或 `README.md`。CLI 会编译清单，并打印关卡的 `Instructions`、`Payload Schema` 和 `Resume with:` 后的确切恢复命令。`--lightflow=<path>` 接受清单文件或其所在目录。
2. **成功时省略 `status`，按要求衔接清理**。`start` 或 `resume` 以 `0` 退出并显示 `Lightflow completed successfully!` 时，直接报告结果。如果用户要求在运行后清理，可使用 `start ... && cleanup ...`。遇到关卡并以 `EXIT_CODE=2` 退出时，`&&` 后的清理不会执行。

## 1. 命令

如果 `PATH` 中没有 `lightflow`，可使用等效的 `python3 -m lightflow`。运行会记住清单位置，因此 `status`、`resume`、`visualize` 和 `cleanup` 只需传入 `--log_id`。如果清单已移动，传入一次 `--lightflow=<new path>` 即可更新记录。

```bash
lightflow start --lightflow=<dir_or_manifest> --log_id=<run_id> [--payload='{...}' | --payload=@file.json]
lightflow start ... --dry_run      # 仅在用户要求预演时使用。末尾会输出 Summary: 行和 💡 --payload 初始值提示

# 按 Instructions 完成关卡要求后恢复运行（APPROVE 自动设置 approved=true）
lightflow resume --log_id=<id> --stage=<gate_stage> --resolution=APPROVE --payload='{...}'
lightflow resume --log_id=<id> --stage=<gate_stage> --resolution=REJECT --comment="..."   # 执行 rollback_action，阻止依赖阶段运行

# 修复失败后恢复运行，只重新激活失败阶段，保留已完成阶段
lightflow resume --log_id=<id> [--payload='{...}']

lightflow status --log_id=<id>     # 每个阶段一行，并显示暂停关卡的说明、schema 和恢复命令。--verbose 额外显示载荷和状态记录
lightflow list                     # 列出已保存运行的日志 ID、工作流、状态、最近活动和清单
lightflow visualize --log_id=<id> --output=/tmp/viz.html
lightflow cleanup --log_id=<id>    # 仅删除运行状态，保留磁盘上的工作流产物
```

## 2. 退出码和关卡处理

- **`0`（`COMPLETED`）**。运行完成，报告输出到 `stdout` 的阶段结果。
- **`2`（`SUSPENDED`，停在 `operator_action`）**。按输出的 `Instructions` 完成关卡要求，再用符合 `Payload Schema` 的载荷执行 `resume`。`--resolution=APPROVE` 会根据关卡的 `json_schema` 验证 `--payload`。验证失败时关卡仍会暂停，修正载荷后重试。在新的会话中，可以用 `status` 重新查看 schema。
- **`1`（`FAILED` 或 `REJECTED`）**。输出末尾会给出根因和确切的 `resume` 命令。修复根因后执行 `resume`。`start --force` 会丢弃已完成阶段，只用于将已完成的运行从头重跑。被拒绝的关卡（🛑）是终态，除非主动重新打开。`resume --stage=<gate> --resolution=APPROVE --payload='{...}'` 可在一次调用中重新作出决定，只传 `resume --stage=<gate>` 会重新打开关卡。
- **`status` 的退出码反映运行状态**。`0` 表示已完成，`1` 表示失败、被拒绝或中断，`2` 表示已暂停，`3` 表示无保存状态，`4` 表示另一个进程正在运行，此时等待即可。`5` 表示某个 `polling_policy` 阶段在满足条件前已让出执行，等条件满足后再执行 `resume`。需要查看载荷、状态记录或 Mermaid 图时，使用 `--verbose`。
