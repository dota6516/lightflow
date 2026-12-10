# Lightflow 架构

Lightflow 从工作流清单构建有向无环图（DAG）。`LightflowRunnerCLI` 负责整个 DAG 的调度，`LightflowEngine` 负责单个阶段的执行，`PassportManager` 负责运行锁和检查点。本文基于 Lightflow 0.7.5 的核心运行路径。清单格式和命令参数见[中文技术参考](reference.zh-CN.md)。

## 核心类图

`Lightflow` 保存静态清单，`Passport` 保存一次运行的载荷与阶段记录。每个 `Stage` 通过 `run_after` 引用上游阶段名称。类图展示主要类型、继承与包含关系，以及运行时依赖。

```mermaid
classDiagram
class CliWrapper
class LightflowRunnerCLI {
  +start()
  +resume()
  +status()
  +dry_run()
}
class LightflowEngine {
  +execute_stage(stage_name, passport, save_callback) Passport
  +evaluate_trigger_rule(stage, passport)
}
class CompilerMixin {
  +compile() list
  +get_downstream_dependents(stage_name) list
}
class ActionExecutorMixin {
  -_resolve_action_callable(action_id)
  -_execute_action(stage_name, action, payload_dict)
  +run_rollback_if_defined()
}
class PassportManager {
  +lock()
  +load_passport() Passport
  +save_passport(passport)
}
class Lightflow {
  +name
}
class ActionDefinition {
  +id
  +python_import
}
class Stage {
  +name
  +run_after
  +trigger_rule
  +run_if
  +timeout_seconds
}
class PythonAction {
  +action_id
  +static_kwargs
}
class OperatorAction {
  +instructions
  +json_schema
}
class PollingPolicy {
  +condition
  +interval_seconds
  +timeout_seconds
  +max_attempts
}
class RetryPolicy {
  +max_attempts
  +initial_backoff_seconds
  +backoff_multiplier
}
class Passport {
  +payload
  +lightflow_name
  +lightflow_path
}
class Stamp {
  +stage_name
  +status
  +reason
  +timestamp
}
CliWrapper --> LightflowRunnerCLI : 转发命令
LightflowRunnerCLI ..> LightflowEngine : 编译和调度
LightflowRunnerCLI ..> PassportManager : 加锁和持久化
CompilerMixin <|-- LightflowEngine
ActionExecutorMixin <|-- LightflowEngine
LightflowEngine --> Lightflow : 持有清单
LightflowEngine ..> Passport : 更新
PassportManager ..> Passport : 读写 JSON
Lightflow *-- "0..*" Stage : stages
Lightflow *-- "0..*" ActionDefinition : actions
Stage *-- "0..1" PythonAction : python_action
Stage *-- "0..1" PythonAction : rollback_action
Stage *-- "0..1" OperatorAction : operator_action
Stage *-- "0..1" PollingPolicy : polling_policy
Stage *-- "0..1" RetryPolicy : retry_policy
PollingPolicy *-- "0..1" PythonAction : poll_tick_action
PythonAction ..> ActionDefinition : action_id 查找 id
Passport *-- "0..*" Stamp : stamps
```

源码：[CLI 参数转发](../lightflow/runner.py#L113) · [引擎与 Mixin](../lightflow/engine.py#L157) · [清单模型](../lightflow/schema.py#L444) · [运行记录](../lightflow/schema.py#L704) · [状态管理](../lightflow/state.py#L227)

## CLI 接口与调度

`compile()` 校验动作、阶段依赖和表达式，并按 `run_after` 生成拓扑顺序。`start` 与 `resume` 共用调度循环。人工关卡暂停或轮询让出控制权时，循环暂缓对应阶段的下游，并继续调度独立分支。

```mermaid
flowchart TD
  CLI["CLI 参数解析 → LightflowRunnerCLI"]
  CLI --> Start["start：加载清单、编译、校验初始载荷"]
  CLI --> Resume["resume：获取运行锁、读取 Passport、定位清单"]
  CLI --> Status["status：读取 Passport、检查运行锁、汇总各阶段最新 Stamp"]

  Start --> Init["获取运行锁，创建或加载 Passport"]
  Init --> Loop["按拓扑顺序遍历可运行阶段"]
  Resume --> Route{"恢复类型"}
  Route -->|"批准关卡"| Approve["按 JSON Schema 校验输入，写入决定和 COMPLETED"]
  Route -->|"拒绝关卡"| Reject["写入决定和 FAILED / REJECTED，尝试已配置的回滚"]
  Route -->|"继续执行"| Rearm["重新调度失败或等待轮询的阶段，继续被中断的阶段"]
  Approve --> Save["保存 Passport"]
  Reject --> Save
  Rearm --> Save
  Save --> Loop
  Loop --> Checkpoint["执行阶段，原子保存检查点"]
  Checkpoint --> End["汇总本轮运行结果"]
```

调度循环在阶段推进时保存 Passport。`save_passport()` 将 JSON 写入同目录临时文件，再用 `os.replace()` 原子替换 `passport.json`。`status` 结合运行锁和各阶段的最新 `Stamp` 汇总状态。

普通恢复会保留已完成阶段。级联恢复可重新调度曾在失败路径执行的 `ALL_DONE` 清理阶段，以及受影响的已完成下游。批准关卡会校验配置的 JSON Schema，记录 `approved=true` 并继续执行。拒绝关卡会记录 `approved=false`，尝试配置的回滚，并继续处理仍符合触发条件的阶段。

| 接口 | 行为 |
| --- | --- |
| `status` | 退出码 `0` 表示完成，`1` 表示失败、拒绝或未完成，`2` 表示等待人工决定，`3` 表示无状态，`4` 表示运行中，`5` 表示等待轮询。 |
| `dry_run` | 编译并推演阶段。对支持该参数的动作传入 `dry_run=True`，人工关卡使用模拟审批。 |
| `render` / `visualize` | 输出工作流 DAG 的 Mermaid 图，或生成可叠加运行状态的 HTML。 |
| `list` / `cleanup` | 列出运行记录，或清理指定运行的持久化状态。 |

源码：[编译](../lightflow/compiler.py#L512) · [启动](../lightflow/lib.py#L128) · [恢复](../lightflow/lib.py#L274) · [级联恢复](../lightflow/lib.py#L755) · [调度循环](../lightflow/lib.py#L1273) · [原子保存](../lightflow/state.py#L475) · [状态与退出码](../lightflow/state.py#L799) · [其他 CLI 接口](../lightflow/lib.py#L1128)

## 单阶段执行与动作接口

`execute_stage()` 先检查上游状态，再求值 `run_if`。阶段进入执行时，先保存 `PENDING`。轮询每次成功取得进展也会更新检查点。

```mermaid
flowchart TD
  Dep{"上游满足 trigger_rule？"}
  Dep -->|"否"| Hold["等待上游、跳过，或标记 BLOCKED"]
  Dep -->|"是"| Expr{"run_if 为真，或未配置？"}
  Expr -->|"为假"| Skip["SKIPPED"]
  Expr -->|"求值出错"| Fail["FAILED"]
  Expr -->|"是"| Pending["追加 PENDING 并保存 Passport"]
  Pending --> Kind{"阶段配置"}
  Kind -->|"Python 动作"| Action["执行动作，按策略处理重试和超时"]
  Action -->|"成功"| Done["COMPLETED"]
  Action -->|"最终失败"| Rollback["FAILED，按条件执行已配置的回滚"]
  Kind -->|"人工关卡"| Gate["生成审批指令与恢复命令，记录 PAUSED"]
  Kind -->|"轮询"| Poll["执行 tick，合并并保存输出，求值 condition"]
  Poll -->|"条件满足"| Done
  Poll -->|"未满足，还有预算"| Poll
  Poll -->|"未满足，预算耗尽"| Waiting["FAILED / POLL_YIELD，显示为 WAITING"]
  Poll -->|"动作或条件求值失败"| Rollback
```

- **依赖规则**。默认的 `ALL_SUCCESS` 要求上游全部完成。`NONE_FAILED` 接受完成和跳过。`ALL_DONE` 还接受失败。
- **Python 动作**。引擎用 `action_id` 查到 `python_import`，动态解析可调用对象，再执行 `func(deepcopy(payload), **static_kwargs)`。动作返回 `dict` 或 `(dict, message)`。成功返回的数据合并到 `payload` 顶层，并镜像到 `payload.outputs.<stage_name>`。
- **人工审批**。进入关卡时，`PAUSED` 记录保存审批指令和恢复命令。操作员的决定由 `resume` 写回 Passport。
- **轮询**。优先执行 `poll_tick_action`，也可使用阶段的 `python_action`。每次调用后，对更新后的载荷求值 `condition`。预算耗尽后可通过 `resume` 继续轮询。
- **状态映射**。`WAITING`、`REJECTED` 和 `BLOCKED` 在 Passport 中都以 `FAILED` 类型的 `Stamp` 保存，分别用 `POLL_YIELD`、`REJECTED` 和 `UPSTREAM_FAILED` 区分。读取状态时需要同时看 `status` 和 `reason`。

源码：[触发规则](../lightflow/engine.py#L285) · [阶段分发](../lightflow/engine.py#L802) · [Python 动作](../lightflow/executor.py#L323) · [输出合并](../lightflow/payload.py#L193) · [人工关卡](../lightflow/engine.py#L745) · [轮询](../lightflow/engine.py#L386) · [状态映射](../lightflow/state.py#L636)
