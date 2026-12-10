<!-- mdformat global-off -->

# Lightflow 技术参考

本文介绍 [Lightflow](../README.md) 的工作流清单结构、CEL-lite 表达式、`passport.json` 状态生命周期、命令行退出码及安全控制。另见[英文版](reference.md)。

---

## 1. 工作流清单结构（`lightflow.yaml` / `lightflow.json`）

### 顶层字段

| 字段 | 类型 | 必填 | 说明 |
| :--- | :--- | :---: | :--- |
| `name` | `string` | 是 | 工作流标识符，记录在 `passport.json` 中。 |
| `description` | `string` | 否 | 供人阅读的工作流简介。 |
| `actions` | `list[ActionDefinition]` | 否 | 动作注册表，将 `id` 映射到 `python_import`，可使用 `pkg.module.func` 或相对于清单的 `actions.func`。 |
| `stages` | `list[Stage]` | 是 | 按顺序或按 DAG 依赖关系执行的阶段列表。 |
| `secret_keys` | `list[string]` | 否 | 需要脱敏的载荷键名，可匹配任意层级，包括 `outputs.<stage>.<key>`。控制台输出、`status`、`dry_run` 和 `visualizer.html` 会将这些值及其他字符串中出现的相同值替换为 `<redacted>`。 |
| `strict_expressions` | `bool` | 否 | 为 `true` 时，若 `run_if`、`condition` 或 `instructions` 表达式访问缺失的键，阶段会失败，并提示最接近的键名。默认情况下，访问缺失的键会得到 `null`。可用 `has()` 检查可选字段。 |
| `runner_target` | `string` | 否 | 自定义 CLI 命令前缀，用于打印的 `Resume with:` 提示。 |

### 阶段字段

每个阶段必须指定**一种**执行机制，即 `python_action`、`operator_action` 或 `polling_policy`。

| 字段 | 说明 |
| :--- | :--- |
| `name` | 唯一的阶段标识符，必须是有效的 Python 标识符，且不能是 Python 关键字。 |
| `description` | 显示在 `status`、`dry_run` 和 `visualizer.html` 中的简短说明。 |
| `run_after` | 上游阶段名称列表。这些阶段结束后才会评估当前阶段是否运行。 |
| `run_if` | 根据 `payload` 求值的 CEL 风格布尔表达式。结果为 `false` 时，阶段记为 `SKIPPED`。 |
| `trigger_rule` | `ALL_SUCCESS`（默认）在所有上游阶段成功后运行。 `NONE_FAILED` 在所有上游阶段结束且均未失败时运行，可用于汇合具有互补 `run_if` 条件的分支。 `ALL_DONE` 在所有上游阶段结束后运行，包括上游失败或审批被拒绝的情况，适用于清理阶段。 |
| `python_action` | 调用已注册的 Python 函数。指定 `action_id`，可选传入 `static_kwargs` 字典。 |
| `operator_action` | 暂停运行，进程以退出码 `2` 结束。 `instructions` 接受 CEL 风格的字符串表达式，`json_schema` 可选，类型为对象。 |
| `polling_policy` | 重复执行 `poll_tick_action`，直到 `condition` 为 `true`。 `interval_seconds` 为 `1`–`3600` 的整数，默认 `30`。 `timeout_seconds` 为 `0`–`86400` 的整数，默认 `3600`。可选的 `max_attempts` 为 `0`–`1000` 的整数，`0` 表示不限次数。设置 `timeout_seconds: 0` 时，必须指定正数的 `max_attempts`。为兼容旧清单，可用阶段级 `python_action` 补充缺省的 `poll_tick_action`。每次轮询返回的字典都会先合并到 `payload` 和 `payload.outputs.<stage>`，再检查 `condition`。轮询进度消息会保存到 `passport.json`。 |
| `retry_policy` | 可为 `python_action` 的异常和超时启用重试。 `max_attempts` 为 `1`–`20` 的整数，默认 `1`。 `initial_backoff_seconds` 为 `1`–`3600` 的整数秒，默认 `5`。 `backoff_multiplier` 为 `1.0`–`10.0` 的浮点数，默认 `2.0`，退避时间上限为 `300` 秒，并带有 ±10% 的随机抖动。语法、导入和函数签名错误会立即失败。 |
| `rollback_action` | 用于补偿的 `python_action`。阶段耗尽重试次数或 `operator_action` 关卡被拒绝（`--resolution=REJECT`）时会自动调用。返回的字典增量会合并到 `payload`。 |
| `timeout_seconds` | 引擎对每次尝试的等待上限，范围为 `0`–`86400` 秒，`0` 表示关闭上限。详见[超时、重试与回滚](#超时重试与回滚)。 |

### 阶段输出命名空间与冲突检测

当阶段 `fetch` 返回 `({"count": 500}, "Fetched 500 rows")` 时，Lightflow 会将增量写入两处。

1. **阶段命名空间 `payload.outputs.fetch.count`**。保留该阶段的输出快照，后续阶段返回同名键时不会覆盖此值。
2. **顶层 `payload.count`**。提供便于访问的扁平视图。同名键以最后写入的值为准，`outputs` 是保留的顶层键。

如果后续阶段覆盖了先前阶段写入的顶层键，而且清单中有表达式直接读取 `payload.<key>`，引擎将打印警告（`⚠️ [stage] overwrote top-level payload.<key>`），并提示改用 `payload.outputs.<stage>.<key>`。运行 `lightflow status --log_id=<id> --verbose` 可查看各键的数据来源。

### 超时、重试与回滚

用户态代码无法强制终止 Python 线程。当 `python_action` 或单次轮询达到阶段的 `timeout_seconds` 时，引擎按以下方式处理。

- 引擎停止等待并抛出 `StageTimeoutError`。超时的工作线程会继续在后台运行，直到底层 I/O 调用返回。在动作内部调用 HTTP 或数据库客户端时，应显式设置超时。
- 若 `retry_policy` 允许继续重试，引擎会等待退避时间，然后检查超时线程是否已退出。若线程仍在运行，引擎会将阶段标记为失败，并附上 `"not retried"` 说明，以免两次尝试产生重叠的副作用。
- 调用 `rollback_action` 前，引擎会额外等待至多一个 `timeout_seconds` 时段，让仍在执行的线程退出。若线程仍未退出，就跳过回滚，并在阶段状态记录的消息中写入警告。
- 单次轮询还受到 `polling_policy.timeout_seconds` 剩余时间的限制，因此即使阶段未设置 `timeout_seconds`，引擎也只会等待到轮询预算耗尽。无论预算是在单次轮询中还是在两次轮询之间耗尽，阶段都会让出执行权（退出码 `5`，不回滚），随后可用 `resume` 继续轮询。达到阶段级 `timeout_seconds` 才按阶段超时失败处理，并触发回滚逻辑。

### 敏感值脱敏（`secret_keys`）

可在顶层 `secret_keys` 中列出需要脱敏的键名，例如 `secret_keys: [api_token, db_password]`。

- **匹配任意层级的键**。例如，`payload.api_token` 和 `payload.outputs.<stage>.api_token` 的值都会替换为 `<redacted>`。
- **清理子串**。敏感键下的非空字符串值如果出现在其他载荷字符串、阶段状态消息、控制台进度、关卡 `Instructions`、`status`（含 `--verbose`）、`dry_run` 或 `visualizer.html` 中，也会被替换。
- **派生的敏感值**。如果动作生成了新的敏感值（例如哈希或服务器签发的会话令牌），并以不同的键名返回，也应将该键名加入 `secret_keys`。
- **磁盘持久化**。 `passport.json` 保存原始值，供下游阶段在 `resume` 后读取。POSIX 系统上，状态目录以 `0700` 权限创建。在 Windows 上，请使用仅当前用户可访问的目录。启用 `secret_keys` 时，避免将 `LIGHTFLOW_STATE_DIR` 指向共享目录。

---

## 2. CEL-lite 表达式参考

`run_if`、`polling_policy.condition` 和 `operator_action.instructions` 使用纯 Python 的 AST 求值器，支持 [Common Expression Language (CEL)](https://cel.dev) 的部分语法。求值器无需 `eval()` 或原生 C/Go 依赖。

- **逻辑与比较运算**：`&&`（或 `and`）、`||`（或 `or`）、`!`（或 `not`）、`==`、`!=`、`<`、`<=`、`>`、`>=`、`in`、`not in`，以及三元表达式 `cond ? a : b`。
- **算术运算与字符串拼接**：`+`、`-`、`*`、`/`、`%`。用 `+` 拼接字符串时，基本类型会自动转换为字符串。 `%` 仅支持数值取模。
- **支持空值的内置函数**
  - `has(payload.a.b)` 在字段路径存在且字段值非空（非 `null`）时返回 `true`。
  - `size(x)` / `len(x)` 返回字符串、列表或字典的长度。参数为 `null` 时返回 `0`。
  - `string(x)` 将值转换为字符串，`null` 转为 `""`，布尔值转为 `"true"` 或 `"false"`。
  - `int(x)`、`double(x)`、`bool(x)` 执行类型转换，参数为 `null` 时分别返回 `0`、`0.0`、`false`。
- **字符串与集合方法**：`contains()`、`startsWith()`、`endsWith()`、`replace(old, new)`、`split(sep)`、`strip()`、`lower()`、`upper()`、`get(key, default)`。
- **编译时校验**。 `compile()` 解析清单中的每个表达式，确认所有 `payload.outputs.<stage>` 引用指向存在的阶段，并且该阶段位于当前阶段的 `run_after` 上游依赖链中。
- **内存限制**。序列重复运算（`*`）最多产生 `10,000` 个元素。字符串或列表求值结果最多包含 `100,000` 个字符或元素，以避免意外耗尽内存。

---

## 3. 执行生命周期与失败处理

### 状态保存位置

- 默认路径为 `~/.lightflow/lightflow_state_<log_id>/passport.json`。可用 `LIGHTFLOW_STATE_DIR=/path/to/dir` 更改状态根目录。
- 每个运行目录都由操作系统的建议锁保护。POSIX 使用 `fcntl.flock`，Windows 使用 `msvcrt.locking`。更新时先写入临时文件，再通过重命名原子替换。
- 每次关卡决策和子图重新启用都会记录操作者身份，来源为 `--operator`、`LIGHTFLOW_OPERATOR` 或 `<user> (agent:<ANTIGRAVITY_CONVERSATION_ID>)`。

### 阶段状态机

`passport.json` 为每个阶段保留一份仅追加的状态记录（stamp）列表。最新一条记录决定阶段的当前状态，历史记录可供审计。

```mermaid
stateDiagram-v2
    [*] --> Unstamped: 尚未到达该阶段
    Unstamped --> PENDING: 引擎启动阶段
    PENDING --> COMPLETED: 动作返回
    PENDING --> FAILED: 动作抛出异常且重试耗尽
    PENDING --> PAUSED: 到达 operator_action（退出码 2）
    Unstamped --> SKIPPED: run_if 为 false 或上游被跳过
    Unstamped --> FAILED: 上游失败（ALL_SUCCESS）
    PAUSED --> COMPLETED: resume --resolution=APPROVE
    PAUSED --> FAILED: resume --resolution=REJECT
    FAILED --> PENDING: start 或 resume 重新启用子图
    COMPLETED --> [*]
```

### 失败传播与重新执行

1. **失败与回滚**。阶段耗尽重试次数后，状态记为 `FAILED`，并保存异常堆栈。若配置了 `rollback_action`，引擎会执行回滚。
2. **下游阻塞与独立分支**。使用 `ALL_SUCCESS` 的下游依赖阶段会记为 `FAILED`，原因为 `UPSTREAM_FAILED`，在 `status` 中显示为 `⛔ blocked`。菱形 DAG 中独立的并行分支可继续执行至完成，使用 `ALL_DONE` 的清理阶段也会运行。
3. **按子图恢复**。运行 `lightflow resume --log_id=<id>`，会向失败阶段及因此受阻的下游阶段追加新的 `PENDING` 记录。恢复只会重新执行受影响的子图，保留上游已完成的阶段。使用 `--stage=<name> --cascade=false` 可单独重新启用指定的失败阶段。
4. **自动重新启用 `ALL_DONE` 清理阶段**。如果清理阶段曾因上游失败或关卡被拒绝而执行，恢复失败阶段或重新打开被拒绝的关卡时，引擎会自动重新启用该清理阶段（`↻ cleanup re-armed …`）及其下游已完成的阶段，使清理及后续阶段在工作流再次进入收尾时重新执行。
5. **执行中断后的至少一次执行语义**。如果进程在阶段执行期间（`PENDING`）被终止，`status` 会将其报告为 `interrupted`（`INCOMPLETE`）。 `resume` 会先打印警告（`⚠️ Stage '<name>' was interrupted mid-run and will be executed again; make sure it is idempotent.`），再重新执行该阶段。阶段动作应支持幂等执行。

---

## 4. CLI 命令、退出码与通知

### CLI 命令

```bash
# 预览 DAG 拓扑、表达式、校验规则和支持 dry_run 的动作
lightflow dry_run --lightflow=<dir_or_manifest> [--payload='{...}']

# 启动运行，接受内联 JSON、--payload=@file.json、--payload=@- 或 --payload_file=file.json
lightflow start --lightflow=<dir_or_manifest> --log_id=<id> [--payload='{...}'] [--force]

# 处理暂停的 operator_action 关卡，复用 start 时记录的 --lightflow
# 使用 --resolution 或 --comment 时，必须同时指定 --stage
lightflow resume --log_id=<id> --stage=<gate> --resolution=APPROVE [--payload='{...}']
lightflow resume --log_id=<id> --stage=<gate> --resolution=REJECT [--comment="..."]

# 重试失败阶段，保留已完成的上游阶段
lightflow resume --log_id=<id> [--payload='{...}']

# 查看运行状态，进程退出码对应运行状态
# --verbose 还会显示载荷、数据来源、阶段状态记录和 Mermaid 图
lightflow status --log_id=<id> [--verbose]

# 列出 $LIGHTFLOW_STATE_DIR 下保存的所有运行
lightflow list [--state_dir=<dir>]

# 生成无需 CDN 的独立 HTML5 页面，用于查看 DAG 和时间线
# --out 是 --output 的别名
lightflow visualize --log_id=<id> [--output=/tmp/viz.html]

# 打印工作流 DAG 的静态 Mermaid 流程图
lightflow render --lightflow=<dir_or_manifest>

# 删除指定运行的已保存状态，保留工作流生成的外部产物
lightflow cleanup --log_id=<id>
```

### 进程退出码

`start`、`resume` 和 `status` 的退出码与运行状态对应。

| 退出码 | 含义 | 后续操作 |
| :---: | :--- | :--- |
| `0` | 工作流已完成，包括此前已经完成的运行。 | 无需进一步操作。 |
| `1` | 阶段失败、关卡被拒绝（`🛑`）、阶段中断、编译错误或关卡载荷无效。 | 通过 `lightflow status` 检查原因，修复后运行 `lightflow resume`。 |
| `2` | 工作流暂停在一个或多个 `operator_action` 关卡，等待人工或代理输入。 | 按输出的 `Instructions` 操作，批准时执行提示中的 `lightflow resume --stage=<name> --resolution=APPROVE ...` 命令。 |
| `3` | `status` 或 `resume` 找不到指定 `--log_id` 的已保存状态。 | 运行 `lightflow list` 检查，或用 `lightflow start` 启动新运行。 |
| `4` | 另一个进程正在持有该运行的建议锁。 | 等待该进程结束，再运行 `lightflow status`。 |
| `5` | `polling_policy` 阶段达到超时或 `max_attempts` 上限时，条件仍未满足，工作流进入等待状态。 | 外部条件满足后，运行 `lightflow resume --log_id=<id>`。 |

### `dry_run` 诊断信息

如果 Python 动作的函数签名接受 `dry_run: bool = False`，`lightflow dry_run` 会传入 `dry_run=True`，用模拟数据预览下游表达式和审批关卡说明。预览结束时，`dry_run` 会输出以下信息。

- 一行 `Summary:`，格式为 `N simulated, M static, K would fail`，分别统计模拟、静态预览和预计失败的数量。
- 如果 `run_if` 分支读取了未提供的顶层键，会给出可直接复制的初始载荷提示（`💡 --payload='{...}'`）。
- 尚未接受 `dry_run: bool = False` 的 Python 函数及其对应阶段，格式为 `stage→action`。

### 里程碑推送通知（`LIGHTFLOW_NOTIFY`）

在兼容 `agentapi` 的宿主环境中，设置 `ANTIGRAVITY_CONVERSATION_ID` 并确保 `PATH` 中有 `agentapi` 后，可用以下设置控制通知。

- `LIGHTFLOW_NOTIFY=off`（默认）关闭后台推送，避免同步调用 CLI 时向已读取 `stdout` 的代理重复发送通知。
- `LIGHTFLOW_NOTIFY=milestones` 在关卡暂停、阶段失败、关卡被拒绝、执行回滚和工作流完成时推送通知，适用于脱离当前终端或在后台运行的工作流。
- `LIGHTFLOW_NOTIFY=all` 在每个阶段开始和完成时推送通知。

### 导入允许列表（`LIGHTFLOW_ALLOWED_IMPORT_PREFIXES`）

`python_import` 可以执行任意 Python 代码，应将清单当作代码对待。运行来自不可信来源或代理的清单时，可设置 `LIGHTFLOW_ALLOWED_IMPORT_PREFIXES=my_pkg.actions,examples`，或向 `LightflowEngine` 传入 `allowed_import_prefixes`。执行器会拒绝模块前缀不在允许列表中的 `python_import`，同时禁用将清单目录加入 `sys.path` 和从缓存中移除模块的操作，以防清单目录中的文件遮蔽允许列表中的包。
