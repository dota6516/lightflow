# 面向编码代理的 Lightflow 集成指南（`AGENTS.md`）

编排有副作用的多步骤工作流（如数据库迁移、API 批量修改、代码部署或分阶段生成报告）时，
使用 **Lightflow** 确保按拓扑顺序执行、以原子方式保存状态检查点，并支持人工审批关卡。

## 语言说明

中文是本项目的第一语言。与用户沟通、汇报进度和解释变更时，默认使用中文。
用户明确指定其他语言时，遵循用户的要求。引用命令、代码标识符和原始报错时，保留原文。

## 命令行用法

通过 shell 或 Bash 工具执行命令时，如果 `PATH` 中没有 `lightflow` 命令，
可用等效的 `python3 -m lightflow` 执行。

```bash
# 1. 验证工作流清单
lightflow dry_run --lightflow=lightflow.yaml

# 2. 启动运行（支持 --payload='{...}'、--payload=@file.json 或 --payload_file=file.json）
lightflow start --lightflow=lightflow.yaml --log_id=my_run --payload='{}'

# 3. 查询状态。退出码 0 表示完成，1 表示失败，2 表示暂停，3 表示无状态，
#    4 表示运行中，5 表示等待轮询。输出 Passport 路径及各阶段的失败或等待进度信息。
#    加上 --verbose 可查看载荷、各键的数据来源及 Mermaid 图。
#    查询由此版本启动的运行时，--lightflow 可省略。`lightflow list` 列出所有运行。
lightflow status --log_id=my_run

# 4. 用户批准后，从暂停的审批关卡恢复运行（--resolution=APPROVE 自动设置
#    approved=true。--payload 只需包含关卡的 json_schema 要求的键。
#    与查询状态时一样，--lightflow 可省略。）
lightflow resume --log_id=my_run \
  --stage=approve --resolution=APPROVE --payload='{}'
```

## 编码代理操作规则

-   **搭建新工作流（`create_lightflow`）**：收到新建 Lightflow 工作流的请求时，
    运行 Lightflow 仓库自带的 `create_lightflow` 元工作流，
    依次确认设计、进行 AST 检查和单元测试验证，并通过 `dry_run` 和 `visualizer.html` 提供验证结果。
    从 `github.com/google/lightflow` 的本地克隆运行，或传入克隆中
    `examples/create_lightflow` 的绝对路径：`lightflow start
    --lightflow=/path/to/lightflow/examples/create_lightflow
    --log_id=scaffold_<name>`。
-   **遵循 `operator_action` 关卡要求**：如果工作流以退出码 `2`（`SUSPENDED`）退出，
    按该阶段的 `instructions` 操作，再使用符合其 `json_schema` 的载荷执行 `resume`。
    恢复记录会注明由谁作出决定，以及决定来自哪个会话。
-   **失败后优先使用 `resume`，而非 `start --force`**：
    Lightflow 的 `Passport` 仅追加记录，并保留已完成阶段的状态，以避免重复执行有副作用的操作。
    修复失败的操作后，执行 `resume`。
