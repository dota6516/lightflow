---
name: create-lightflows-zh
description: 指导使用 Lightflow（YAML 或 JSON）设计、编写、编译和验证新的 Python DAG 工作流。适用于创建多阶段流水线、编写 actions.py 和 lightflow.yaml，或通过 create_lightflow 元工作流搭建新工作流。仅需运行或恢复现有工作流时，使用 run-lightflows-zh。
---

# 创建 Lightflow 工作流（`create-lightflows-zh`）

Lightflow 使用仅追加的状态记录（`passport.json`）、基于 AST 的安全类 CEL 表达式，以及按需重新激活子图的机制，协调 AI 代理与人工操作员共同执行多步骤操作。

> 如果只需执行、检查或恢复现有工作流，请参阅 [运行 Lightflow 工作流](../run-lightflows-zh/SKILL.md)。

## 1. 使用 `create_lightflow` 搭建新工作流

运行 Lightflow 内置的三阶段元工作流。它通过确定性的 AST 签名检查、基于 `sample_payload` 的返回值冒烟测试、单元测试和 `payload.outputs.<stage>` 的 DAG 依赖检查验证各阶段。元工作流位于 `github.com/google/lightflow` 仓库的 `examples/create_lightflow/`。从本地克隆运行，或传入该目录的绝对路径：

```bash
lightflow start \
  --lightflow=/path/to/lightflow/examples/create_lightflow \
  --log_id=scaffold_<workflow_name>
```

如果 `PATH` 中没有 `lightflow`，可使用等效的 `python3 -m lightflow`。

1. **`align_on_design`（`operator_action`）**。与用户确认阶段边界，将读取或计算与外部写入或修改分开。确认 `operator_action` 关卡，以及每个阶段在 `payload.outputs.<stage>` 下提供的输出键。
2. **`implement_and_test_actions` → `verify_actions`**。编写 `actions.py` 和单元测试，或传入 `sample_payload`。`verify_actions` 解析 AST，通过冒烟测试确认每个动作返回可 JSON 序列化的 `(dict, str)` 元组，并运行 `unittest`。
3. **`draft_and_explain_manifest` → `prove_manifest_dry_run`**。编写 `lightflow.yaml` 并向用户解释 DAG。`prove_manifest_dry_run` 编译 DAG，确认每个 `payload.outputs.<stage>` 引用均指向 `run_after` 中的上游依赖，运行 `dry_run` 并生成 `visualizer.html`。

## 1b. 从现有 `SKILL.md` 迁移

把技能中由代理手动执行的步骤按下表映射到 Lightflow：

| 原步骤 | 对应阶段 | 原因 |
| --- | --- | --- |
| 执行命令、调用 API、转换数据或写入文件 | `python_action` | 可确定地执行，也便于测试和重试，代理无需每次重新推导操作。 |
| 需要判断，但无需他人决定，例如分拣问题、起草文字或选择修复方案 | 在 `instructions` 中说明代理应交付什么的 `operator_action` | 运行在关卡暂停，代理完成工作后将结果作为载荷恢复运行。 |
| 需要人工决定，例如批准支出或确认破坏性变更 | 在 `instructions` 中指定决策人的 `operator_action` | 恢复记录会注明谁作出决定，以及决定来自哪个会话。 |

示例技能的四个步骤如下：

```
1. 从事件跟踪系统查询上周的事件。
2. 按服务分组并起草摘要。
3. 请值班负责人确认摘要。
4. 将摘要发布到频道。
```

对应的清单如下：

```yaml
name: weekly_incident_digest
actions:
  - {id: fetch,  python_import: digest.actions.fetch_incidents}
  - {id: group,  python_import: digest.actions.group_by_service}
  - {id: post,   python_import: digest.actions.post_to_channel}
stages:
  - name: fetch_incidents                       # 步骤 1：机械操作
    python_action: {action_id: fetch}
    retry_policy: {max_attempts: 3, initial_backoff_seconds: 5}
  - name: group_by_service                      # 步骤 2a：机械操作
    run_after: [fetch_incidents]
    python_action: {action_id: group}
  - name: draft_summary                         # 步骤 2b：代理判断
    run_after: [group_by_service]
    operator_action:
      instructions: "'Draft a 5-line summary of ' + string(payload.outputs.group_by_service.count) + ' incidents grouped by service; resume with summary_md.'"
      json_schema: '{"type": "object", "required": ["summary_md"], "properties": {"summary_md": {"type": "string"}}}'
  - name: lead_confirms                         # 步骤 3：人工决定
    run_after: [draft_summary]
    operator_action:
      instructions: "'Ask the on-call lead to confirm this summary before it is posted: ' + payload.outputs.draft_summary.summary_md"
  - name: post_to_channel                       # 步骤 4：机械操作
    run_after: [lead_confirms]
    python_action: {action_id: post}
```

保留原技能，用 `lightflow start --lightflow=<dir>` 和[运行技能](../run-lightflows-zh/SKILL.md)中的关卡处理规则代替原步骤列表。判断和决策仍由原来的责任方处理，将机械操作及其执行顺序交给代码。运行前述 `create_lightflow` 元工作流搭建并验证结果。

## 2. 工作流清单参考（`lightflow.yaml`）

在 `lightflow.yaml` 或 JSON 清单中定义动作和阶段。`python_import` 既可使用相对于工作流目录的模块路径，例如用 `actions.fetch_metrics` 引用同目录下 `actions.py` 中的函数，也支持包导入路径。

```yaml
name: release_verification_pipeline
description: Fetch metrics, pause for operator review, and publish report.
# 可选。任意深度的载荷键在可视化、status --verbose 和预演输出中显示为 <redacted>。
# passport.json 保留原始值。
secret_keys: [api_token]

actions:
  - id: fetch_metrics
    python_import: actions.fetch_metrics
  - id: publish_report
    python_import: actions.publish_report
  - id: cleanup_temp
    python_import: actions.cleanup_temp

stages:
  - name: fetch
    description: Fetch latest metrics
    timeout_seconds: 60
    python_action:
      action_id: fetch_metrics
      static_kwargs:
        limit: 500
    retry_policy:
      max_attempts: 3
      initial_backoff_seconds: 5
      backoff_multiplier: 2.0
    rollback_action:
      action_id: cleanup_temp

  - name: approve
    description: Operator approval gate
    run_after: [fetch]
    operator_action:
      # 类 CEL 表达式中的字符串字面量必须加引号。
      instructions: "'Ready to publish: ' + payload.outputs.fetch.summary"
      json_schema:
        type: object
        required: [approved]
        properties:
          approved:
            type: boolean

  - name: publish
    description: Publish verified report
    run_after: [approve]
    run_if: "payload.outputs.approve.approved == true"
    python_action:
      action_id: publish_report

  - name: always_cleanup
    run_after: [publish]
    trigger_rule: ALL_DONE
    python_action:
      action_id: cleanup_temp
```

## 3. 编写可靠的 Python 动作

```python
from typing import Any

def fetch_metrics(
    payload: dict[str, Any], **static_kwargs: Any
) -> tuple[dict[str, Any], str]:
  limit = static_kwargs.get("limit", 100)
  return {"row_count": limit, "summary": f"{limit} rows"}, "Fetched metrics"
```

1. **每个阶段只承担一个副作用**。将读取或计算阶段与外部写入或修改阶段分开。`resume` 时，Lightflow 的 `Passport` 会保留 `COMPLETED` 阶段。写入阶段应能在执行中途失败后安全重试，例如覆盖文件，或配置 `rollback_action`。
2. **保持输出键一致**。动作的所有返回路径，包括外部 API 的 `offline` 测试模式，都必须返回可 JSON 序列化的 `(dict, str)`，且字典键完全一致，以免下游的 `run_if` 和 `instructions` 表达式读取失败。
3. **核对 `payload.outputs.<stage>` 与 `run_after`**。如果阶段的 `run_if` 或 `instructions` 读取 `payload.outputs.<upstream>.<key>`，该阶段必须通过 `run_after` 直接或间接依赖 `<upstream>`。
4. **配置超时、轮询和故障恢复**。用阶段级 `timeout_seconds` 限制一次 `python_action` 或一次轮询的耗时，取值为 `0`–`86400` 秒，`0` 表示不设上限。对于长时间运行的外部任务，优先使用 `polling_policy`，其中包括 `condition`、`interval_seconds`、`timeout_seconds`、`max_attempts` 和可选的 `poll_tick_action`。每次轮询的进度消息都会写入 `passport.json`，便于通过 `lightflow status` 查看。对暂时性错误配置 `retry_policy`，用 `rollback_action` 或 `trigger_rule: ALL_DONE` 清理。保证清理动作幂等，失败路径上执行过的 `ALL_DONE` 阶段会在 `resume` 后再次执行。

   将轮询动作放在 `poll_tick_action` 下。同一阶段不能同时设置 `python_action`。

    ```yaml
    - name: await_job
      run_after: [submit_job]
      polling_policy:
        condition: "payload.outputs.await_job.status == 'READY'"
        interval_seconds: 5
        timeout_seconds: 600        # 或使用 max_attempts: 120
        poll_tick_action:
          action_id: check_job      # 每次轮询返回 (dict, message)
    ```

   每次轮询返回的字典会先合并到 `payload.outputs.await_job`，再计算 `condition`。轮询动作可以读取上一次的输出。
5. **处理条件分支的汇合**。两个互补的 `run_if` 条件会使其中一个阶段进入 `SKIPPED`。通过 `run_after` 同时依赖这两个分支的阶段应设置 `trigger_rule: NONE_FAILED`。默认的 `ALL_SUCCESS` 会因上游被跳过而跳过汇合阶段。`ALL_DONE` 在上游失败后也会执行，适用于清理阶段。`dry_run` 检测到这种情况时会给出提示。
6. **使用 `has(...)` 检查可选键**。启用 `strict_expressions` 时，用 `!has(payload.outputs.gate.note) || payload.outputs.gate.note != 'skip'` 这样的表达式读取可能缺失的键。`has()` 不会抛出异常。
7. **启用严格表达式并显式指定命名空间**。新工作流设置顶层 `strict_expressions: true`，使 `run_if`、`condition` 或 `instructions` 中拼错或尚未填充的键触发阶段失败，避免静默得到 `null`。用 `has(...)` 保护可选键。用 `payload.outputs.<stage>.<key>` 读取上游输出。顶层镜像采用最后写入的值，引擎会在某个阶段覆盖表达式读取的顶层键时发出警告。`outputs` 是保留的顶层键，不能通过 `--payload` 设置。

## 4. 验证新工作流

交付或投入生产前，验证清单编译、类 CEL 表达式的求值和关卡载荷的 schema。

```bash
lightflow dry_run --lightflow=lightflow.yaml
lightflow render --lightflow=lightflow.yaml
lightflow visualize --lightflow=lightflow.yaml --output=/tmp/visualizer.html
```
