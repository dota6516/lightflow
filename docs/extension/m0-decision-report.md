# Lightflow M0 决策报告

**提交 G0 人工评审。** 锁定的原生运行时足以支持最小分段协调原型。三层嵌套从暂停到跨进程恢复的本地实测通过。建议采用根 sidecar 和受管理的恢复入口，条件是入口保护、跨文件对账及审批部署获得维护者确认。当前分支仅交付 M0 证据和评审提案。

| 基线 | 本轮实测 |
|---|---|
| 上游 | Google Lightflow v0.7.5，`53a757ac1bf677782c9392d403d1e7fffc07e8a8` |
| Fork | `local-patches`，开工 HEAD `6c27c5c5514d6f7157b65983608d3e4d95fe1bd7`，运行时和测试与上游锁定 SHA 一致 |
| 旧 Passport | v0.7.4，`2940cc4b4ad702d20b16c1a76a5716b223a9bf98` 生成，v0.7.5 查询和恢复 |
| 环境 | macOS 26.5.2 / 25F84 / arm64，本地 APFS，CPython 3.12.14，LF-001 锁定依赖，OpenSSH 10.2p1 |
| 交付 | 本地未提交工作树差异；文件清单 SHA-256 覆盖 LF-003 原型、日志、快照和决策报告 |

[LF-001 原生基线](upstream-baseline.md) · [LF-002 原生源码契约](upstream-contracts.md) · [LF-003 执行记录](execution-plan/execution/results/LF-003.md) · [G0 待审批记录](execution-plan/execution/gates/G0.md) · [LF-003 变更索引](execution-plan/execution/evidence/LF-003/worktree-files.sha256)

## 实测结果和原生集成合同

### 等待、恢复与 re-arm

根和中间实例的 `call` 由原生 `execute_stage` 先执行触发条件并写 `PENDING`。夹具在 Python 分派接缝追加 `PAUSED`，并让原生调度循环屏蔽传递依赖。叶子走真实 `operator_action`。三个实例独立持有冻结 Manifest、原生 Passport 和 ID。根的 start 在返回 2 后结束进程，根 `status` 返回完整叶子路径与版本。两个 `ALL_DONE` 后继均无 stamp。合规签名响应经新进程从根传至原有叶子；随后叶子、中间、根各取得一次推进所需的实例锁，按层确认结果。最终响应返回 0，`outputs.call` 保存调用键和输出摘要，父层只读取约定的 `result`。响应重复或冲突均无重复完成 stamp、子实例和业务标记。

原生普通 re-arm 对固定 DAG 的 `PAUSED` 父节点未追加 stamp。原生普通恢复的失败级联和中断 `PENDING` 重跑仍会作用于其他情形。固定夹具用候选守卫验证受管理状态定位符应在进入原生变更前被拒绝。正式适配器需要在持久化归属、事务和原生锁之间消除检查到写入的竞态，覆盖直调 Python API、显式路径和归一化标识。夹具守卫只验证判定条件，锁定原生 CLI 仍保持上游原样。原生暂停 footer 出现在内部日志，根返回独立 checkpoint。分派用 `OperatorActionSuspended` 借用原生调度屏蔽行为，正式接口建议使用明确的扩展等待结果。 [分派源码](../../lightflow/engine.py#L886) · [原生屏蔽](../../lightflow/lib.py#L1273) · [原生 re-arm](../../lightflow/lib.py#L755) · [夹具分派](execution-plan/execution/evidence/LF-003/prototype/probe.py#L152) · [复现日志](execution-plan/execution/evidence/LF-003/prototype.log)

| 锁定原生事实 | 扩展候选投影 | 协调器要求 |
|---|---|---|
| `PAUSED` + 受管理调用关联 | `WAITING_CHILD` | 子等待原因、叶子及可用操作来自 sidecar |
| `PAUSED` + 叶子真实 gate | `WAITING_GATE` | 核验目标、当前 checkpoint、revision、响应和授权后才映射到原生 gate |
| `COMPLETED` + 输出与调用标记一致 | `COMPLETED` | 验证输出合同和摘要再提交，随后遵循 DAG 触发 |
| `FAILED/POLL_YIELD` | 叶子的轮询等待，父层可投影 `WAITING_CHILD` | 显式继续，禁止人审响应充当轮询 |
| `FAILED` / `FAILED/REJECTED` | `FAILED` / `ABORTED` | 已知失败才可按策略同 ID 重试，拒绝停止根的正常推进 |
| `PENDING` + 未知外部效果，或两文件证据相互矛盾 | `NEEDS_RECONCILIATION` | 返回明确错误和恢复操作，保留证据，禁止自动重试 |
| 原生 `SKIPPED` | 节点跳过 | 父子成功仍取决于终态及输出合同 |

原生退出码实测和源码合同沿用 LF-001/002。0 完成，1 失败或拒绝，2 暂停，3 无状态，4 实例锁忙，5 轮询等待。夹具的查询等待返回 2，守卫拒绝和需对账返回 1，锁忙返回 4。这些是实验断言。正式 CLI 建议保留设计 §10 的独立约定，成功查询等待实例返回 0 并在 JSON 状态中标记等待，推进等待返回 2，校验、权限、一致性诊断按设计分别映射 3、4、5。T08/T09 尚需正式 CLI 端到端验证。 [原生合同与退出码](upstream-contracts.md#passport状态与退出码) · [设计 §10](execution-plan/baseline/Lightflow_Extension_Design_V1.0.md#10-cliagent-skill-和集成协议)

### 两文件对账和锁

根 sidecar 的 `PREPARED` 先落盘再创建子 Passport。夹具使用稳定调用键 `(parent_id, stage_id, generation)`，子 ID 和冻结定义/输入摘要在每次恢复时核验。原生保存沿用临时文件与原子替换；sidecar 实测执行文件 fsync、原子替换和目录 fsync。根锁先于单个实例锁，持有一个原生锁期间不取第二个锁。实验验证有持锁进程时返回 4、文件字节未变，暂停或进程终止后可从新进程重新取锁。读路径也在根锁内按同序读取，每次只占用一个原生锁。

| 真实 `SIGKILL` 或冲突注入 | 新进程观察结果 |
|---|---|
| 预留前、预留后尚未创建、已保存子 Passport 尚未登记 | 相同根中只出现三份逻辑 Passport。已有预留复用 child ID。已建立的子核验绑定后继续 |
| 已写审批意图、原生 gate 尚未完成 | 同一已验证响应续跑，保持原检查点和子 ID |
| 原生 gate 完成已保存、调度后继之前 | 校验完成 stamp 的收据及 gate 输出再推进，gate 完成 stamp 只有一条 |
| `RESULT_READY` 后、父保存前 | 读取已存子结果并对账后推进原父节点 |
| 父 Passport 写入后、sidecar 尚未确认 | 复读取调用 marker 与结果摘要，再接续下游。父完成 stamp 只有一条 |
| 非幂等本地标记已写，原生仍为 `PENDING` | status/resume 均报告 `LF_EFFECT_UNKNOWN` 和 `NEEDS_RECONCILIATION`。状态字节未变，标记仍仅一条 |
| 父 marker 摘要与 `RESULT_READY` 矛盾 | status/resume 均报告 `LF_STATE_CONFLICT` 和 `NEEDS_RECONCILIATION`。根下游停留在等待，冲突字节保留 |
| sidecar 缺失/损坏，冻结定义或环境摘要变化 | 启动或恢复拒绝，未重建、未静默覆盖 |

T11 的真实主机掉电、`ENOSPC`、审计投影、数据库/API 对账与全窗口压力测试待 LF-014/030。原生保存仍缺少显式 fsync，`SIGKILL` 通过仅说明实测的进程崩溃窗口。若正式耐久性验收需要提升原生写入保证，优先给受管理保存通道增加可验证的文件及目录同步，并保持旧格式。 [锁源码](../../lightflow/state.py#L238) · [保存源码](../../lightflow/state.py#L475) · [暂停根 Passport](execution-plan/execution/evidence/LF-003/snapshots/nested-paused/lf003-root.passport.json) · [恢复根 Passport](execution-plan/execution/evidence/LF-003/snapshots/nested-completed/lf003-root.passport.json) · [冲突 sidecar](execution-plan/execution/evidence/LF-003/snapshots/conflicting-parent/sidecar.json)

## G0 候选设计与偏差

| 事项 | 建议维护者决定 |
|---|---|
| ADR-06 持久化 | 采用原生 Passport 加根 sidecar。存储拥有调用键、定义/输入摘要、结果及响应意图、消费记录。按已验证的原生 stamp、归属和输出摘要对账。不能确定效果或发现矛盾时进入 `NEEDS_RECONCILIATION`，保存原始证据 |
| ADR-07 等待和调度 | 采用明确的扩展动作分派结果，把 `PAUSED` 用作兼容持久化投影。受管理恢复由根协调器驱动，普通 re-arm 与原生变更入口需先过守卫。若入口保护与对账无法保证语义，返回 G0 评审扩展专属状态及分派入口 |
| ADR-08 审批与隔离 | 首版候选为离线 Ed25519 签名 provider。审核工具和私钥由独立审核方控制，受信协调进程固定 verifier、信任表与策略。Agent 进程不能写这些文件、运行代码及 Passport/sidecar。生产首选独立 OS 身份或同等可验证隔离。protected 模式默认失败关闭 |
| ADR-09 无业务 import | 结构校验复用 `load_lightflow`/ `compile()` 的纯路径，使用独立 size/depth、能力、合同检查。原生 `dry_run` 的业务导入和模拟已在 LF-002 重现，应继续作为显式模拟路径 |
| ADR-10 重试 | 同一调用代次固定 ID。只读或业务支持幂等键的动作才允许按明确策略重进。夹具补写原生完成后的确认，并在非幂等效果未知时阻塞 |
| ADR-11 冻结 | 定义摘要绑定规范化 Manifest、合同、能力版本与入口、编译器版本、策略/能力目录、静态闭包及环境指纹。恢复再检查当前撤权/信任策略，版本或可信来源不同则拒绝推进 |

**审批证据。** 根路由夹具用 OpenSSH `ssh-keygen -Y sign/verify` 验证规范序列化响应，信任表摘要在启动时固定。响应绑定 root、叶子实例、阶段、路径、checkpoint、revision、定义和输入摘要、scope、决议、到期时间、payload、response ID。签名不符、密钥未列入、缺信任表、过期、请求体变动或目标不匹配时拒绝，文件字节保持原样。夹具只允许显式 `--fixture-approval` 消费同 UID 的测试签名，默认 protected 模式拒绝。隔离实验使用本机 Seatbelt 给 worker 进程施加文件读写限制，worker 可通过 mailbox 交换夹具数据，无法打开受保护私钥、信任表及状态文件。边界外签名与独立验签成功。此实验使用受限进程和临时文件，同 UID 但位于限制之外的进程仍有宿主权限。正式部署需要安装和启动边界、信任根与撤销、审核者交互、能力版本及 scope 绑定、命令版本固定和 T16/T22 验收。当前未持有生产密钥，未启动真实受保护操作。 [原型日志](execution-plan/execution/evidence/LF-003/prototype.log) · [隔离源码](execution-plan/execution/evidence/LF-003/prototype/check_signer_isolation.py) · [隔离实测](execution-plan/execution/evidence/LF-003/signer-isolation-seatbelt.log)

**受限 Schema 候选。** 扩展以 Draft 2020-12 为方言。根 `type: object`，每层单一类型，首版使用 object、array、string、boolean、integer、number、null。允许 `properties`、`required`、布尔 `additionalProperties`、单 Schema 的 `items`、`enum`、`minLength/maxLength`、`minItems/maxItems`、`minimum/maximum`。业务对象默认声明 `additionalProperties: false`。未知关键词、所有引用、组合/条件、正则及隐式类型转换拒绝。提案限制每份 Schema 64 KiB、最大嵌套 16，枚举最多 128 项，数值需有限，输入 JSON 拒绝重复键。静态兼容只接受可证明的同型收窄，复杂映射须使用可信转换或拒绝，并在运行时复验。M0 仅验证固定 object/string 合同和额外 `$ref` 拒绝。原生 gate 继续使用既有 Draft 7 检查及其运行校验，扩展在进入原生 gate 前先执行自身受限合同。 [设计 §5](execution-plan/baseline/Lightflow_Extension_Design_V1.0.md#53-workflowplan-ir-v1) · [原生 Schema 入口](../../lightflow/parsers.py#L642) · [夹具纯检查](execution-plan/execution/evidence/LF-003/prototype/probe.py#L531)

**平台与指纹候选。** 扩展首个已实测目标限定 macOS arm64、CPython 3.12、进程级 POSIX flock 与本地 APFS。Linux 本地 ext4/XFS、其他 CPU 和解释器版本列为待验证候选，Windows、网络/共享盘先维持原生兼容合同，暂无扩展恢复支持承诺。原生 CLI 和旧 Passport 保留 LF-001 矩阵。正式环境指纹建议以规范 JSON 和 SHA-256 覆盖精确 Python 实现/补丁版/ABI、平台架构、可信构建产物摘要、锁定依赖及其 wheel 或等效构建摘要、运行时已安装内容摘要、可信能力包版本及入口、执行配置和验证器版本。验证锁清单与已安装内容匹配，拒绝替换代码。夹具实测比较基线原生 Python 文件及两份夹具代码的内容 hash、Python 和平台以及安装包名/版本。探针也验证变更环境输入时拒绝恢复。依赖实际字节、部署策略、权限和 OS 指纹规则须由后续实现与验收。 [环境实测](execution-plan/execution/evidence/LF-003/environment.log) · [指纹探针](execution-plan/execution/evidence/LF-003/prototype/probe.py#L85)

**资源基线候选。** 保留 NFR-04/NFR-08 的 1 MiB、100 节点、500 边、深度 8（根为 0）、每根 128 实例（含根）及预热后 30 次结构校验+编译 p95≤2 秒。原型固定为深度 2、3 实例、总共 6 节点及 3 条实例内 DAG 边。已存三份原生 Passport 从暂停合计 2704 B 到完成 5300 B，sidecar 从 774 B 到 1073 B。复现套件含多次启动、签名、锁竞争和故障注入，整套实测 real 8.39 秒。T25 的规划器跑分与超限拒绝交给 LF-032/033，原型数据只作 M0 参考。 [需求 NFR](execution-plan/baseline/Lightflow_Extension_Requirements_V1.0.md#8-非功能需求与质量属性) · [计时日志](execution-plan/execution/evidence/LF-003/prototype.log)

以上均为待 G0 决定的 ADR 补充。两份 V1.0 基线和任务图均按原始 SHA-256 保存。当前暂无证据要求修改原始需求的验收语义。若维护者要求采纳候选外的平台、持久化或可信边界，先以显式变更请求记录范围和影响。

## 待批准的最小源码改动

| 候选位置 | 将来实现时的最小合同 |
|---|---|
| [schema.py](../../lightflow/schema.py#L500)、[compiler.py](../../lightflow/compiler.py#L512) | 为显式扩展定义接通节点模型、动作互斥、原生依赖和触发检查。普通原生解析继续严格 |
| [engine.py](../../lightflow/engine.py#L886)、[lib.py 调度循环](../../lightflow/lib.py#L1273) | 在原生触发及执行前保存之后分派 workflow_action，输出类型化等待结果，单次调度让出控制权后再协调子实例 |
| [lib.py start](../../lightflow/lib.py#L128)、[resume](../../lightflow/lib.py#L274)、[status](../../lightflow/lib.py#L883)、[cleanup](../../lightflow/lib.py#L1556)、[runner.py](../../lightflow/runner.py#L283) | 在首个变更前保护规范化受管理归属。普通 CLI 清理、force、显式重关联和原生恢复调用均受约束。根入口也只在可信运行边界内持锁推进 |
| [state.py](../../lightflow/state.py#L475)、[payload.py](../../lightflow/payload.py#L169)、扩展自有存储/路由 | 优先复用原生锁、单文件 API、输出命名空间。独立保存轻量意图及关联，按证据对账。生产审批验证、策略、审计由扩展边界承载 |
| [executor.py](../../lightflow/executor.py#L245) 适配边界 | 可信能力入口核验、调用重试契约与非幂等阻断。尽量保留普通原生执行器行为 |

当前实际改动只有执行状态、评审记录、隔离夹具、决策报告与证据。候选源码清单由维护者在 G0 审查，后续任务届时仍须各自满足授权及依赖。 [LF-003 实际文件索引](execution-plan/execution/evidence/LF-003/worktree-files.sha256)

## G0 人工决定范围

请维护者分别核定 LF-003 交付是否验收、G0 是否批准 V1.0 需求/设计的实施基线及本报告补充。G0 决定覆盖锁定上游和 Fork、受管理等待映射、对账/锁方案、发布时的可信审批部署边界、Schema 子集、环境指纹、进程级平台范围、资源基线及候选源码接缝。待确认事项、原生和夹具结果、未完成的设计验收项可在 G0 记录中复核。 [G0 材料](execution-plan/execution/gates/G0.md)
