# LF-002 原生执行与状态契约

分析与测试基于 `google/lightflow` v0.7.5 的 `53a757ac1bf677782c9392d403d1e7fffc07e8a8`。下列源码链接指向 Fork 中与该 SHA 一致的文件。候选集成点供 LF-003 实验和 G0 评审。

## 调用链

```mermaid
flowchart TD
  CLI["runner.run_cli → CLI 参数分派"] --> S["lib.start：加载与编译"]
  CLI --> R["lib.resume：锁内加载 Passport 与 Manifest"]
  CLI --> Q["lib.status：读 Passport、探测锁、投影"]
  S --> L["实例独占锁：初始化或 re-arm"]
  R --> G["验证原生 gate 或 re-arm 失败阶段"]
  L --> LOOP["lib._execute_engine_loop：拓扑遍历"]
  G --> LOOP
  LOOP --> E["engine.execute_stage：触发规则、run_if"]
  E --> P["追加并保存 PENDING"]
  P --> A["polling_policy / python_action / operator_action"]
  A --> W["循环保存 Passport 并更新等待范围"]
  W --> LOOP
  LOOP --> X["汇总状态或抛出运行异常"]
  X --> EXIT["runner.run_cli 映射退出码"]
  Q --> EXIT
```

| 环节 | 实际合同与源码 |
|---|---|
| CLI 与加载 | CLI 参数分派到 `LightflowRunnerCLI`。`start` 在取得实例锁前解析定义、编译并检查输入。载入器支持 YAML、JSON、textproto，按定义和阶段字段白名单拒绝未知字段。夹具确认原生入口拒绝 `extension_version` 和 `workflow_action`，且未创建 Passport。[runner.py](../../lightflow/runner.py#L283) · [lib.py](../../lightflow/lib.py#L179) · [schema.py 加载](../../lightflow/schema.py#L880) · [根字段](../../lightflow/schema.py#L633) · [阶段字段](../../lightflow/schema.py#L500) |
| 编译 | Engine 构造时仅索引阶段和动作 import 字符串。编译检查名称与注册 ID、依赖边、动作互斥、策略、CEL、gate Schema 和输出引用的祖先关系，生成 `TopologicalSorter` 顺序。动作 import 和 callable 验证另在执行器入口进行。[engine.py](../../lightflow/engine.py#L188) · [compiler.py](../../lightflow/compiler.py#L287) · [拓扑与输出引用](../../lightflow/compiler.py#L512) · [executor.py](../../lightflow/executor.py#L274) |
| 可调度性 | 执行器先按直接依赖最新 stamp 检查触发规则，再求值 `run_if`。未就绪不写 stamp，条件假写 `SKIPPED`，表达式出错写 `FAILED`。仅通过检查后写 `PENDING` 并进入动作分派。默认 `ALL_SUCCESS` 要求依赖全部成功，依赖全终态而含失败时写 `FAILED/UPSTREAM_FAILED`，否则随跳过。 `NONE_FAILED` 接受成功和跳过，`ALL_DONE` 也接受失败。暂停依赖优先阻止三种规则推进。[engine.py 触发规则](../../lightflow/engine.py#L285) · [条件与分派](../../lightflow/engine.py#L813) |
| 等待与失败遍历 | 原生循环跳过已经有终态或暂停的阶段，并按暂停或轮询等待的传递下游集合保留未执行状态。独立分支仍能执行。阶段失败保存后依然遍历，使 `ALL_DONE` 清理有机会运行。扩展若要在整个根阻塞或终止，需由协调器显式控制停止边界。[lib.py](../../lightflow/lib.py#L1298) · [成功与失败汇总](../../lightflow/lib.py#L1366) |
| Python action | 分派优先级为轮询、Python、operator。Python 解析受注册 ID 指定的 callable，配置时可限制模块前缀，随后用 payload 深拷贝与静态参数调用，接收 dict 或 `(dict, message)`。普通异常可按 retry policy 重试。超时的 daemon 线程可能仍在运行，原生逻辑抑制与存活尝试重叠的重试或回滚。退出或超时后仍需外部副作用对账。[engine.py](../../lightflow/engine.py#L886) · [重试](../../lightflow/engine.py#L617) · [executor.py](../../lightflow/executor.py#L81) · [调用与超时](../../lightflow/executor.py#L323) |
| Operator gate | 指令经 CEL 求值。合法指令写入 `PAUSED` stamp，包含 instructions 和 resume 命令，经暂停异常返回循环。恢复按 log ID 和当前阶段找到 Manifest 的 `operator_action`。默认 APPROVE 会填写 `approved=true`，并校验批准响应的 Schema。REJECT 走单独分支，解析普通 payload 后写 `FAILED/REJECTED`，可运行配置的回滚与符合触发规则的后续阶段。操作者为 CLI 参数或环境/会话身份文本，核心没有可信身份验证、检查点 revision 或响应 ID。[engine.py](../../lightflow/engine.py#L745) · [lib.py](../../lightflow/lib.py#L329) · [gate 分支与输入](../../lightflow/lib.py#L472) · [拒绝提交](../../lightflow/lib.py#L512) · [批准提交](../../lightflow/lib.py#L581) · [身份来源](../../lightflow/state.py#L209) |

## Passport、状态与退出码

`Passport` 保存 payload、stamps、Manifest 名称/路径和格式版本 1。阶段当前状态取该阶段最后一条 stamp。状态读取允许旧 Passport 的缺失版本及 0，拒绝未来版本。追加审计记录仍通过整份 JSON 快照覆盖保存，轮询还会更新当前 `PENDING` stamp 的进度。写入同目录临时文件后 `os.replace`，源码未显式对文件和父目录调用 `fsync`。读者可看到整份旧版本或新版本的 Passport，跨文件一致性与断电耐久性须另验证。[schema.py](../../lightflow/schema.py#L775) · [payload.py](../../lightflow/payload.py#L353) · [state.py](../../lightflow/state.py#L450) · [轮询保存](../../lightflow/engine.py#L439)

写入时序为初始 Passport → `PENDING` 保存 → Python 动作或 gate → 动作结果和终态由循环保存，或 gate 暂停由循环异常分支保存。轮询单 tick 可以额外保存过程数据。原生 gate 批准在同一次 Passport 保存中记录决议 payload 与 `COMPLETED`，然后推进 DAG。副作用完成到终态落盘之间有中断窗口，重启后原生可能重跑遗留 `PENDING`。[启动](../../lightflow/lib.py#L252) · [进入动作](../../lightflow/engine.py#L886) · [循环保存](../../lightflow/lib.py#L1323) · [gate 提交](../../lightflow/lib.py#L635) · [中断恢复](../../lightflow/lib.py#L733)

| 原始状态或事实 | 原生 `status` 投影 | 退出码 |
|---|---|---|
| 存在 Passport 且探测到实例锁被占用 | `RUNNING` | 4 |
| 无 Passport | 无状态 | 3 |
| 原生 gate 的 `PAUSED` | `PAUSED` | 2 |
| `FAILED/POLL_YIELD` | `WAITING` | 5 |
| `FAILED/REASON_UNSPECIFIED` | `FAILED` | 1 |
| `FAILED/REJECTED` | `REJECTED` | 1 |
| `FAILED/UPSTREAM_FAILED` | 节点为 `BLOCKED`，根如只剩未结束/阻塞节点则为 `INCOMPLETE` | 1 |
| 无 stamp 或最后为 `PENDING`，锁未被占用 | 节点未执行或待推进，根可能为 `INCOMPLETE` | 1 |
| 该定义所有阶段均 `COMPLETED` 或 `SKIPPED` | `COMPLETED` | 0 |

根状态优先级为运行锁、普通失败、拒绝、暂停、轮询等待、未完成、完成。旧 `FAILED` stamp 若缺少 reason，投影还会识别原生历史消息。退出码 0 也可来自已完成运行的重复操作，不能单独证明子流程产出有效。原生状态无 `WAITING_CHILD` 或 `NEEDS_RECONCILIATION`。[state.py 常量](../../lightflow/state.py#L115) · [投影](../../lightflow/state.py#L636) · [状态异常](../../lightflow/state.py#L799) · [runner.py](../../lightflow/runner.py#L429)

## Payload 与恢复

- Python 动作输出除保留键 `outputs` 外同时写入顶层和 `outputs.<stage>`。顶层同名值后写覆盖，阶段命名空间保留各自值。原生运行输入禁止传入 `outputs`，`dry_run` 可预填该键。gate 响应既合并顶层又整体替换该 gate 的输出，APPROVE 校验时部分必填值可由原 payload 补用于校验。[payload.py](../../lightflow/payload.py#L169) · [输入](../../lightflow/state.py#L873) · [gate 校验](../../lightflow/lib.py#L581) · [gate 输出](../../lightflow/lib.py#L635)
- 原生 `start` 可继续已有运行并隐式 re-arm；`resume` 走普通恢复或明确的 gate 响应分支。普通恢复给失败目标追加 `PENDING`，默认级联到失败/跳过的下游及受影响的已完成 `ALL_DONE` 清理和已完成后继。普通失败目标清除旧输出，轮询续跑保留进度。拒绝允许显式重开，独立轮询可在回答 gate 后被重新排入。普通暂停且无失败时，裸 `resume` 返回 2。响应错误、重开及重复调用各有原生分支，仍缺少检查点版本和可信证明。[已有运行 start](../../lightflow/lib.py#L207) · [拒绝重开](../../lightflow/lib.py#L389) · [普通恢复](../../lightflow/lib.py#L667) · [级联 re-arm](../../lightflow/lib.py#L755) · [轮询 re-arm](../../lightflow/state.py#L591)
- 夹具用两个串行原生 gate 比较 Passport 字节。错阶段、类型错误都退出 1 且不改状态。首个正确响应推进至第二个 gate 后退出 2。第二个 gate 开启时重复回答旧阶段退出 2。终态重复回答退出 0，均未更改 Passport。这只验证原生分支对该夹具的行为，扩展仍需独立的 revision 检查、授权与响应去重。[合同测试日志](execution-plan/execution/evidence/LF-002/native-contracts.log)

## 锁和原生入口保护边界

- `PassportManager` 将逻辑 ID 归一为小写，再从 `LIGHTFLOW_STATE_DIR` 或默认状态根解析。显式状态目录别名最终经过路径规范化。`state_root` 参数补充安全路径白名单，逻辑 ID 的位置仍由 `default_state_root()` 决定。同 Passport 的锁文件为状态目录同级的 `<resolved_path>.lock`。POSIX 用 `flock` 并检查锁文件 inode，Windows 用 `msvcrt` 独占锁。macOS 实测同 ID 锁持有期间，独立 CLI 进程查询和恢复均返回 4，Passport 字节不变。[路径](../../lightflow/state.py#L227) · [ID 解析](../../lightflow/state.py#L349) · [默认根](../../lightflow/state.py#L960) · [锁原语](../../lightflow/state.py#L170) · [锁生命周期](../../lightflow/state.py#L238) · [合同日志](execution-plan/execution/evidence/LF-002/native-contracts.log)
- 原生 `start` 和 `resume` 在实例独占锁内推进整个调度循环，方法退出时释放锁。 `status` 通常是无写入读和短暂锁探测，但显式指定不同 Manifest 路径可在独占锁内重新记录路径。 `resume` 支持同名 Manifest 路径替换，核心身份校验只比名称，没有定义摘要。 `start --force` 和 `cleanup` 可在实例锁内删除状态。**这些入口对普通运行是合同，对受管理运行是必须拦截的变更路径。** [start](../../lightflow/lib.py#L200) · [resume](../../lightflow/lib.py#L364) · [status](../../lightflow/lib.py#L913) · [定义名称校验](../../lightflow/state.py#L1108) · [cleanup](../../lightflow/lib.py#L1572)
- 受管理实例的入口检查应以规范化状态定位符及持久化归属为准，覆盖大小写、显式路径和受信调用入口。对普通 CLI 的变更拒绝检查应发生在实际写入前，并与原生锁内的状态读取协调，避免入口预检与写入间竞态。候选转发点在取得或释放原生锁的外侧。协调器先持根锁，再单独获取当前实例原生锁，保存意图及交接点后释放原生锁，再推进其他实例。退出等待时释放两类锁。覆盖范围包括 CLI 和其调用的共享 run 方法。独立上游进程或与 Agent 同身份可直接写盘的进程仍需要部署隔离，相关威胁边界由 LF-003 与 G0 评估。

## 纯结构校验边界

`engine.load_lightflow` → `LightflowEngine(...).compile()` 可作为原生结构检查的候选复用点。受控夹具中，加载和编译均无业务模块 import。编译确认动作 ID 存在和图合法，业务 callable 是否存在和业务授权需通过各自的合同验证。原生 gate 的结构检查显式使用 Draft 7 `check_schema` 或标准库子集，运行校验走 `jsonschema.validate` 或回退。基线提出的 2020-12 受限合同须由扩展显式控制。受控夹具的 `dry_run` 导入了两个业务模块，其中声明 `dry_run` 的动作实际被调用，另一个模块仅有 import 证据。原生 `dry_run` 还会构造模拟 gate 响应。保护模式的校验入口应使用无业务 import 的纯路径，模拟入口需另行显式调用。[编译](../../lightflow/compiler.py#L512) · [Schema 检查](../../lightflow/parsers.py#L642) · [运行校验](../../lightflow/parsers.py#L776) · [dry_run 动作](../../lightflow/dry_run.py#L516) · [模拟 gate](../../lightflow/dry_run.py#L667) · [实际模拟](../../lightflow/executor.py#L351) · [合同测试日志](execution-plan/execution/evidence/LF-002/native-contracts.log)

## ADR 修订提案与最小候选 patch

| 设计点 | 本次结论与待审内容 |
|---|---|
| ADR-06 · sidecar | **可作为候选。** 既有 Passport 读写无需改格式就能保存每个原生实例。根 sidecar 分别记录归属、子 ID、响应和结果意图。原生锁和原子替换仅覆盖单实例文件，需要 LF-003 验证分段执行、对账与缺失或冲突时停止，后续 T11/T21 验证崩溃和损坏。 |
| ADR-07 · `PAUSED` 映射 | **仅作为兼容投影。** 原生 `PAUSED` 是 gate 协议，`FAILED/POLL_YIELD` 会被原生重排，Python action 成功会立即提交输出和完成。推荐显式扩展等待结果及一个受管理恢复入口，等待类型和叶子由 sidecar 决定。只有原生入口保护和恢复验证都成立时，才选用 `PAUSED` 作为持久化兼容投影；否则使用扩展专属状态路径。LF-003 负责验证两类等待、锁和 re-arm，T08/T09 仍需后续实际集成。 |
| ADR-09 · 结构检查 | **已证实原生 `dry_run` 不具备该保证。** 候选复用纯编译路径，并在调用前限制扩展字段、资源及 Schema 关键词。LF-003/T15 继续验证校验无业务 import 的部署假设。 |
| 设计 §9 · 写入/锁 | 原生 Passport 无显式持久化同步和跨文件事务，本地读写支持与设计的恢复耐久性要求不同。扩展需明确写入保证和受支持文件系统，并保护规范化实例身份。首次锁测试还证实 `state_root` 仅用于路径安全检查，适配器需明确传入可信状态定位符。 |

| 候选位置 | 最小调整及兼容约束 |
|---|---|
| 扩展定义加载器与 `schema.py` / `compiler.py` | 在原生解析前识别扩展定义，给编译器传入可识别的显式扩展阶段元数据，复用依赖和 CEL 检查。保留普通 Manifest 字段白名单和旧解析行为。复查上游解析和动作互斥位置。 |
| `engine.py` 分派与 `lib.py` 推进循环 | 通过已有触发规则、条件、阶段进入检查后返回类型化子调用或等待结果。协调器决定何时释放实例锁、选择叶子和提交合法结果。保留原生轮询/暂停/失败顺序及输出副作用，复查引擎 dispatch 和循环控制流。 |
| `lib.py` 恢复、状态及删除入口 | 在原生变更前检查受管理归属，对 `start`/force、`resume`、改路径的 `status` 和 `cleanup` 明确拒绝或根级路由。内部适配器只在协调器持有根锁并核验冻结定义、checkpoint、响应和权限后推进。复查上游 CLI 新增的变更入口。 |
| `state.py` / `payload.py` 和扩展存储 | 优先复用原生 Passport 保存和锁接口，在独立存储写入调用关联、结果摘要和对账意图。返回给父层的受控输出映射应限制顶层写入和保留键。复查格式版本、锁位置、re-arm 和 payload 镜像行为。 |
| `executor.py` 与可信能力包装 | 扩展调用采用固定注册动作和明确幂等/重试合同，普通 Python 动作仍按原生规则执行。适配器需区分中断与已确认失败。复查导入解析、重试及超时工作线程边界。 |

升级上游时先按本报告重新核对上述方法签名、异常、锁范围及读写时序，再重跑原生套件、合同夹具、旧 Passport 样例和扩展恢复/安全回归。当前候选变更均待 G0，需求、设计及原生源码保持既有内容。
