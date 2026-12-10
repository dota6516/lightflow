# Lightflow 扩展项目技术设计说明书

**Lightflow Hierarchical & Agent-Generated Workflow — Software Design Description**

| 文档属性 | 内容 |
|---|---|
| 文档编号 | LF-EXT-SDD |
| 版本 | V1.0 |
| 日期 | 2026-12-10 |
| 状态 | 技术设计基线候选，待评审及原型验证 |
| 需求依据 | [Lightflow 扩展项目需求规格说明书 V1.0](Lightflow_Extension_Requirements_V1.0.md) |
| 上游 | [google/lightflow](https://github.com/google/lightflow) |
| 实施方式 | Fork + 最小核心改动 + 独立扩展模块 |

> 本文采用接近 arc42 的架构组织方式，同时补充模块详细设计、数据合同、状态机、关键算法、测试及实施任务。除明确标记的上游行为外，所有新增字段、模块、命令、类名及错误码均为拟议合同，不是现成 API。代码片段用于设计表达，不是已测试实现。

## 1. 设计目标和上游基线

### 1.1 设计思想

- Dynamic Planning：Agent 决定任务及依赖，输出数据化计划。
- Deterministic Execution：冻结定义后，按明确 DAG 及触发条件执行，不让 Agent 自由改变调度结构。
- Hierarchical Composition：父节点调用独立子实例；可从静态定义或运行时生成定义解析。
- Progressive Elaboration：先确定总体流程，运行中根据分析结果再细化下层流程。
- Human Governance：将模型建议与人工授权区分；受保护操作默认失败关闭。

### 1.2 上游能力与差距

2026-12-10 核对公开 README 和技术参考；README 示例使用 v0.7.5。项目为本地 Python CLI，运行时串行调度，无需数据库。`python_action`、`operator_action`、`run_after`、条件表达式、Passport、失败恢复和工作流生成 Skill 均可复用。不能根据这些能力推断已原生支持层次实例或活动 DAG 修改。

| 上游能力 | 设计复用 | 需要扩展 |
|---|---|---|
| Manifest + DAG 编译 | 节点依赖、条件、拓扑顺序 | 扩展节点、显式合同、动态定义句柄验证 |
| Engine | 原生执行、触发规则、普通节点生命周期 | 子工作流分派、暂停传播、恢复路由 |
| Passport | 每实例原生 Payload 与阶段历史 | 独立扩展元数据、调用关联与审计 |
| Operator checkpoint | 原生 JSON Schema 与暂停 | 叶子定位、人工身份/授权验证、根级提示 |
| Action registry | Python Action 导入映射 | 版本化能力目录与权限约束 |
| CLI | 原生 start/resume/status 等 | 扩展命令、结构化结果、root/tree 查询 |
| create_lightflows | 生成流程的思想与示例 | 标准 Plan IR、可信编译与无副作用验证 |

基线实施前须实际 checkout v0.7.5 或另一个经验证 tag，记录 commit SHA、Python 支持范围和测试基线。引擎源码公开页面已查看，但本文不假设所有内部方法签名已经逐项验证。核心改动的精确位置、调用约定及原生状态兼容性由阶段 M0 的源码原型确认。

## 2. 架构决策（ADR）

| ID | 决策 | 理由及影响 |
|---|---|---|
| ADR-01 | 原生运行时调用子工作流，不以编译展开为主要模式 | 子实例具有独立生命周期、状态和恢复能力；需要调度分派和状态传播接口 |
| ADR-02 | 每个实例的活动 DAG 不可变 | 避免图迁移、已完成节点失效和授权失效问题；重新规划必须创建新的定义/实例 |
| ADR-03 | Agent 输出 WorkflowPlan IR 而非任意 Python/YAML | 可独立验证和限制能力；需要轻量编译器和目录 |
| ADR-04 | 静态/动态引用统一为 DefinitionHandle | 单一执行机制；动态引用不得直接使用任意路径 |
| ADR-05 | 保留本地串行 CLI，不引入服务/数据库 | 降低运维成本；多实例逻辑嵌套不代表并行运行 |
| ADR-06 | 扩展状态与原生 Passport 分离，以 sidecar 存储调用关联 | 减少格式破坏；必须处理跨文件提交、锁及恢复对账 |
| ADR-07 | 新增逻辑 WAITING_CHILD，优先映射原生 PAUSED 而不是扩展旧枚举 | 保持旧状态读取兼容；扩展状态必须区分人工 gate 和子等待 |
| ADR-08 | 默认生成计划需人工审批；权限取交集 | 降低 Agent 越权；真正防伪需要独立可信审批入口 |
| ADR-09 | 默认校验不执行业务动作 | 原生 dry_run 可能执行模拟函数，不是安全验证；模拟需显式请求 |
| ADR-10 | 同一调用重用子 ID，显式恢复不隐式新建 | 保持可追溯；外部副作用只能通过幂等或对账控制，不能承诺通用 exactly-once |
| ADR-11 | 最小路径/合同冻结，优先使用同环境受信任安装包 | 避免把任意代码复制进运行快照；代码环境改变时拒绝恢复，需显式运维处置 |

ADR-06/07 是候选技术方案，M0 必须证明上游 resume 不会将等待子流程误当作普通 gate 或自动 re-arm 后越过检查点。如无法通过小改动保证，允许引入仅扩展流程使用的独立状态字段及分派入口；不得牺牲语义来追求零改动。

## 3. 系统总体架构

```mermaid
flowchart TB
  A[External Agent Planner / Operator] --> CLI[Extension CLI]
  H[Human Approval Provider] --> AUTH[Authorization & Review Policy]
  CLI --> PLAN[Plan Service]
  CLI --> RUN[Run Coordinator]
  PLAN --> REG[Capability Registry]
  PLAN --> VAL[Plan / Definition Validator]
  PLAN --> CMP[Plan Compiler]
  CMP --> DEF[Definition Store / Freezer]
  VAL --> AUTH
  RUN --> RES[Workflow Resolver]
  RES --> DEF
  RUN --> CHILD[Subworkflow Executor]
  RUN --> CP[Checkpoint Router]
  CHILD --> INST[Instance Manager]
  CHILD --> MAP[Input / Output Mapper]
  INST --> STORE[(Local Extension State)]
  CP --> AUTH
  CP --> STORE
  RUN --> ADP[Upstream Engine Adapter]
  CHILD --> ADP
  ADP --> LF[Lightflow Core DAG / Action / Gate]
  LF --> PASS[(Per-instance Passport)]
  LF --> CAP[Trusted Python / Domain Adapters]
  RUN --> VIEW[Status / Trace Projection]
  VIEW --> STORE
  VIEW --> PASS
```

### 3.1 层次职责与依赖方向

| 层 | 主要职责 | 不承担 |
|---|---|---|
| 交互层 | CLI、Agent 协议、状态输出、人工审批入口 | 不直接修改 Passport、绕过校验 |
| 规划层 | Plan Schema、能力查询、验证、编译、冻结 | 不调用 LLM、不执行真实业务动作 |
| 组合层 | 定义解析、调用关联、映射、递归限制、检查点路由 | 不重新实现 DAG 调度算法 |
| 核心适配层 | 连接上游编译、执行、状态与原生 CLI | 不依赖业务模型、不授予权限 |
| 存储与治理层 | 本地快照、扩展元数据、授权策略、审计和投影 | 不提供分布式事务或通用安全沙箱 |
| 业务能力层 | 已注册的任务实现、业务结果和幂等策略 | 不掌控父流程推进或伪造批准 |

### 3.2 建议目录结构

```text
lightflow/                      # 上游 Python package，保持原结构
  ...                           # 原生模块
  extensions/
    contracts/                  # Plan / Definition / Capability / Run models
      plan.py
      definition.py
      capability.py
      state.py
    planning/
      service.py
      compiler.py
      validator.py
      registry.py
    composition/
      coordinator.py
      resolver.py
      executor.py
      mapper.py
      instance_manager.py
      checkpoint_router.py
    governance/
      policy.py
      approval.py
      authorization.py
    storage/
      definition_store.py
      run_store.py
      audit.py
      locks.py
    integration/
      upstream_adapter.py
      status_projection.py
      cli.py
    errors.py
    schemas/                    # versioned JSON Schemas
skills/
  plan_lightflows/               # 新增 Agent 规划协议（建议）
  run_lightflows/                # 扩展嵌套恢复说明，保留原用法
examples/
  hierarchical_workflow/
  agent_generated_workflow/
  dynamic_subworkflow/
tests/
  extensions/
    unit/
    contract/
    integration/
    recovery/
    security/
    regression/
docs/
  extension/                     # 本设计、需求、CLI 指南和兼容矩阵
```

此结构不要求建立单独服务或多包仓库。上游文件名与实际改动范围以锁定 commit 为准；新增模块路径可以在 M0 调整，但应保留职责边界。

## 4. 模块设计及接口

### 4.1 组件清单

| ID | 组件 | 输入 | 输出/职责 | 依赖 |
|---|---|---|---|---|
| C01 | WorkflowResolver | 静态引用或已验证动态句柄、上下文 | 精确 DefinitionHandle；校验来源、路径、摘要 | C09,C10 |
| C02 | SubworkflowExecutor | 父实例、节点、子定义及映射 | 启动/恢复子实例，返回统一结果 | C01,C03,C05,C11 |
| C03 | InstanceManager | 调用键、定义、输入、父关联 | 持久化 invocation/child ID，检查递归和限额 | C09 |
| C04 | CheckpointRouter | 根 ID、当前阻塞、响应 | 定位叶子、授权验证、消费响应、逐层推进 | C03,C09,C10,C11 |
| C05 | InputOutputMapper | 白名单字段映射与 Schema | 校验后的输入/输出，拒绝缺失和越权 | C07,C10 |
| C06 | PlanService / Schema | 原始 WorkflowPlan、上下文 | 标准化计划、编译诊断、审查材料 | C07,C08,C09,C10 |
| C07 | CapabilityRegistry / Validator | 能力版本、图、数据绑定和策略 | 能力解析、结构/语义/策略诊断 | C10 |
| C08 | PlanCompiler | 已验证 Plan、固定目录及编译器版本 | 可执行 Manifest、来源映射、摘要材料 | C07,C09 |
| C09 | DefinitionStore / RunStore | 内容、运行事件、调用关联 | 不可变快照、原子状态更新、恢复读取 | 本地 FS |
| C10 | Policy / Approval | 请求、父权限、计划摘要、审批证明 | allow/deny/require_review、可信授权记录 | 本地可信配置/审批提供者 |
| C11 | UpstreamAdapter | 冻结定义、原生实例与恢复指令 | 原生执行/暂停/失败、Passport 状态 | Lightflow Core |
| C12 | CLI / StatusProjection | 用户/Agent 命令与状态 | 人/机器可读树、诊断与下一步 | C01–C11（通过服务） |
| C13 | RunCoordinator | 根实例 start/resume/abort 请求 | 串行驱动调用栈、锁、恢复对账 | C02,C03,C04,C09,C11 |

### 4.2 核心 Python 协议（设计签名）

```python
from typing import Protocol

class CapabilityRegistry(Protocol):
    def list_allowed(self, context: "ExecutionContext") -> list["Capability"]: ...
    def resolve(self, capability_id: str, version: str) -> "Capability": ...

class PlanService(Protocol):
    def validate(self, plan: dict, context: "ExecutionContext") -> "ValidationReport": ...
    def compile(self, plan: dict, context: "ExecutionContext") -> "CompiledDefinition": ...

class WorkflowResolver(Protocol):
    def resolve(self, reference: "WorkflowReference", context: "ExecutionContext") -> "DefinitionHandle": ...

class InstanceManager(Protocol):
    def get_or_prepare(self, invocation: "InvocationRequest") -> "InvocationRecord": ...
    def reconcile(self, root_id: str) -> "ReconciliationReport": ...

class UpstreamAdapter(Protocol):
    def start(self, instance: "WorkflowInstance", inputs: dict) -> "RunOutcome": ...
    def advance(self, instance: "WorkflowInstance", command: "AdvanceCommand") -> "RunOutcome": ...
    def inspect(self, instance_id: str) -> "NativeStateView": ...

class SubworkflowExecutor(Protocol):
    def advance(self, invocation: "InvocationRecord") -> "RunOutcome": ...

class CheckpointRouter(Protocol):
    def current(self, root_id: str) -> "Checkpoint | None": ...
    def resolve(self, root_id: str, response: "CheckpointResponse") -> "RunOutcome": ...
```

`RunOutcome` 为互斥结果（不是原生 Python API）：`COMPLETED(outputs)`、`WAITING(checkpoint)`、`FAILED(error)`、`ABORTED(reason)`、`NEEDS_RECONCILIATION(error)`。每种结果包含 instance_id、state_revision、原生状态引用和诊断；仅成功结果可传回业务输出。子流程执行不允许长时间阻塞等待人工输入，必须把 WAITING 向根传播并退出本次 CLI 调用。

## 5. 工作流定义、Plan 与能力合同

### 5.1 扩展 Manifest

扩展流程显式声明 `extension_version: 1`；未声明的普通 Manifest 仍由上游正常处理。扩展定义加载器先识别扩展字段，调用适配器建立扩展节点的 DAG 元数据，不把未知字段直接传给原生解析器。节点的 `python_action`、`operator_action`、`workflow_action` 等执行类型互斥；原生字段使用上游规则。

以下示例是拟议 YAML，需实现扩展解析器后方可运行。

```yaml
name: project_design
extension_version: 1
strict_expressions: true
input_schema:
  type: object
  required: [project_id]
  properties:
    project_id: {type: string}
  additionalProperties: false
output_schema:
  type: object
  required: [requirements_ref]
  properties:
    requirements_ref: {type: string}
  additionalProperties: false
output_mapping:
  requirements_ref: {from: stage_output, stage: requirements, key: requirements_ref}
stages:
  - name: requirements
    workflow_action:
      workflow: {id: requirements_analysis, version: '1.0.0'}
      input_mapping:
        project_id: {from: input, key: project_id}
      output_mapping:
        requirements_ref: {from: child_output, key: requirements_ref}
  - name: review
    run_after: [requirements]
    operator_action:
      instructions: "'请评审需求成果'"
      json_schema:
        type: object
        required: [comment]
        properties: {comment: {type: string}}
        additionalProperties: false
    x_review: {role: human, scope: review_requirements}
```

`workflow_action` 必填且只能选择一个 `workflow`（静态 ID+精确版本）或 `workflow_ref`（动态句柄绑定）。V1.0 不接受动态任意文件路径、网络 URL 或 floating/latest 版本。静态引用解析自受信任目录，根启动时冻结静态调用闭包；根定义之外的动态子定义则在生成/调用前冻结。`input_mapping` 默认空对象，绝不隐式继承父所有 payload。`output_mapping` 映射到父节点的输出命名空间。

### 5.2 数据绑定与作用域

| 绑定形式 | 语义 | 限制 |
|---|---|---|
| `{from: literal, value: ...}` | JSON 字面量 | 校验类型及大小，禁止敏感凭证明文 |
| `{from: input, key: ...}` | 实例输入字段 | 仅合同声明的字段 |
| `{from: stage_output, stage: ..., key: ...}` | 已完成上游节点的输出字段 | stage 必须为依赖祖先；值必须存在，跳过或失败不默认为 null |
| `{from: child_output, key: ...}` | 子实例最终输出 | 仅用于调用节点输出映射 |

V1.0 使用单层 key 选择（复杂对象作为整体传递），不允许表达式求值、文件读取或属性反射。原生 `run_if` 继续采用上游受限表达式；编译器验证引用与依赖一致，不能把条件当作权限控制。条件跳过导致可选输入时必须明确分支/默认值策略；V1.0 不隐式补齐缺值。上游 Python Action 可能合并顶层 payload，因此扩展能力输出应通过受信任适配器写入明确节点输出命名空间并隔离保留键；业务代码不能覆盖 `outputs`、实例状态、句柄、审批和运行元数据。

### 5.3 WorkflowPlan IR v1

```json
{
  "schema_version": 1,
  "plan_id": "login_requirements",
  "goal": "完成登录模块需求分析",
  "input_schema": {
    "type": "object",
    "required": ["project_id"],
    "properties": {"project_id": {"type": "string"}},
    "additionalProperties": false
  },
  "tasks": [
    {
      "id": "collect",
      "capability": {"id": "requirement.collect", "version": "1.0.0"},
      "depends_on": [],
      "inputs": {"project_id": {"from": "input", "key": "project_id"}}
    },
    {
      "id": "analyze",
      "capability": {"id": "requirement.analyze", "version": "1.0.0"},
      "depends_on": ["collect"],
      "inputs": {"source": {"from": "stage_output", "stage": "collect", "key": "source"}}
    },
    {
      "id": "validate",
      "capability": {"id": "requirement.validate", "version": "1.0.0"},
      "depends_on": ["analyze"],
      "inputs": {"requirements_ref": {"from": "stage_output", "stage": "analyze", "key": "requirements_ref"}}
    }
  ],
  "output_schema": {
    "type": "object",
    "required": ["requirements_ref"],
    "properties": {"requirements_ref": {"type": "string"}},
    "additionalProperties": false
  },
  "outputs": {"requirements_ref": {"from": "stage_output", "stage": "validate", "key": "requirements_ref"}}
}
```

| 字段 | 约束 |
|---|---|
| schema_version | 固定 1；未知版本拒绝 |
| plan_id | 1–64 ASCII 安全字符，逻辑名称，不作为文件路径 |
| goal | 非空自然语言，仅作为描述，不作为命令或权限 |
| input_schema/output_schema | 受限 JSON Schema，object 为根，禁止远程 `$ref`，设置深度及大小限制 |
| tasks | 1–100（默认上限），ID 唯一且满足 `[A-Za-z][A-Za-z0-9_]{0,63}` |
| capability | ID+精确版本；不允许任意 import、指令或代码覆盖 |
| depends_on | 节点 ID 数组；无重复、自依赖或环；总边数受限 |
| inputs/outputs | 显式绑定对象；校验来源、字段及类型 |

Schema 拟采用 JSON Schema Draft 2020-12 的受限子集：类型、required、properties、additionalProperties、items、enum、基础长度及数值边界。复杂 Schema 兼容性无法静态证明时拒绝不明确的映射或要求显式可信转换，并始终在运行时验证实际值。首版 Plan 不支持任意条件/循环或脚本；需要条件时可使用受信任的预定义子流程。后续可增加受限条件字段，不影响 v1 兼容。

### 5.4 Capability Registry

由维护者配置并发布，不是 Agent 在规划时可自行修改的文档。Agent 只读经过授权过滤的目录。能力可以是 Python、Agent checkpoint、Human checkpoint 或静态 workflow。V1.0 不提供任意命令动作。

```yaml
registry_version: '1.0.0'
capabilities:
  - id: requirement.validate
    version: '1.0.0'
    type: python
    implementation: trusted_actions.requirements.validate
    input_schema:
      type: object
      required: [requirements_ref]
      properties: {requirements_ref: {type: string}}
      additionalProperties: false
    output_schema:
      type: object
      required: [requirements_ref]
      properties: {requirements_ref: {type: string}}
      additionalProperties: false
    permissions: [model.read]
    risk: low
    effect: read_only
    retry_mode: safe
    timeout_seconds: 60
  - id: architecture.design
    version: '1.0.0'
    type: workflow
    workflow: {id: architecture_design, version: '1.0.0'}
    input_schema: {type: object}
    output_schema: {type: object}
    permissions: [model.read, design.write]
    risk: medium
    effect: write
    retry_mode: idempotent
    timeout_seconds: 600
```

每个能力还应绑定安装包/构建版本、审批要求及可选幂等键支持。`agent_checkpoint` 与 `human_checkpoint` 的固定提示、角色和 Schema 由注册项定义；不能让 Agent 把人工能力换成 Agent 分析能力。`retry_mode` 允许 `safe`（只读等）、`idempotent`（提供稳定操作 ID 并由业务端去重）、`manual`（必须对账后再重试）。外部 SysML、数据库、SDAM CLI、FastAPI 等通过适配器接入，不在 Runtime 内硬编码。示例 ID 和权限属于演示，不意味着业务能力已经存在。

### 5.5 DefinitionHandle、审查与审批

```json
{
  "handle_version": 1,
  "definition_id": "login_requirements",
  "definition_digest": "sha256:<64 hex>",
  "manifest_digest": "sha256:<64 hex>",
  "registry_digest": "sha256:<64 hex>",
  "policy_digest": "sha256:<64 hex>",
  "compiler_version": "1.0.0",
  "source_plan_digest": "sha256:<64 hex>"
}
```

句柄是标识，不是授权凭证。解析器按本地受信任 store 查找并重算摘要，不采用计划给出的路径。动态调用还须核对由允许的上游编译节点产出、当前实例关联及审批上下文。Definition 摘要覆盖规范化 Manifest、输入输出 Schema、能力绑定及代码环境标识、静态子定义闭包、策略版本与编译器版本；禁止时间戳/随机运行 ID 混入编译摘要。输入摘要另行计算，审查绑定定义和具体输入/明确授权范围。

审批记录至少包含 `approval_id, reviewer_identity, provider, root_id_or_launch_request_id, checkpoint_id, revision, definition_digest, input_digest, permission_scope, policy_digest, decision, timestamp, expires_at`。可信 provider 进行签名/身份校验，普通 Agent JSON 不是可信批准；最终消费记录与具体运行关联，一次性批准不得跨运行复用。若批准目标是整个预生成流程，仍需保留其内部高风险 gate 和运行时参数校验。授权上下文改变时重新评审。

## 6. 规划、编译与校验详细设计

```mermaid
sequenceDiagram
  participant A as Agent Planner
  participant P as PlanService
  participant R as CapabilityRegistry
  participant V as Validator
  participant C as Compiler
  participant S as DefinitionStore
  participant H as Human Reviewer
  A->>R: list_allowed(context)
  R-->>A: capability contracts
  A->>P: submit WorkflowPlan
  P->>V: parse / validate / policy
  V->>R: resolve exact versions
  V-->>P: report
  alt invalid
    P-->>A: diagnostics with task / JSON pointer
  else valid
    P->>C: compile normalized plan
    C->>S: freeze manifest + bindings
    S-->>P: DefinitionHandle
    P-->>A: preview / handle / required approvals
    A->>H: request review for exact digest and input
    H-->>P: trusted approval via provider
    P-->>A: approved launch reference
  end
```

### 6.1 Validator 校验管线

| 阶段 | 校验内容 | 典型诊断 |
|---|---|---|
| V1 解析 | 输入大小、编码、安全 YAML/JSON、重复键、版本、未知字段 | LF_SCHEMA_INVALID |
| V2 图结构 | 唯一 ID、依赖存在、无自环及循环、边数 | LF_GRAPH_CYCLE |
| V3 能力 | 已注册精确版本、安装环境、调用类型和参数 Schema | LF_CAPABILITY_UNKNOWN |
| V4 数据流 | 引用祖先、字段存在、类型及可选/条件语义 | LF_BINDING_INVALID |
| V5 策略 | 权限交集、风险、资源限额、动态引用来源 | LF_PERMISSION_DENIED |
| V6 静态编译 | 上游拓扑和表达式检查，不运行业务函数 | LF_COMPILE_FAILED |
| V7 启动/恢复 | 真实值验证、摘要、审批有效性、调用链、当前策略禁止项 | LF_APPROVAL_REQUIRED / LF_DIGEST_MISMATCH |

结构验证阶段不应导入业务模块，因为 import 本身可能有副作用。若上游编译 API 混合导入或执行，M0 应拆分纯结构检查/实现受限验证入口，而非直接复用完整 `dry_run`。显式 simulate 只针对可信且声明可模拟的能力，不允许把模拟当作隔离沙箱。

### 6.2 编译规则与算法

| Plan 元素 | 编译映射 |
|---|---|
| task.id / depends_on | Manifest stage.name / run_after |
| python capability | 固定受信任 wrapper 的 python_action + 绑定元数据；不得透传 Agent import |
| agent/human checkpoint | operator_action + 固定 Schema/指令 + 角色/授权元数据 |
| workflow capability | workflow_action 的固定 ID+version + 映射 |
| inputs/outputs | 扩展映射合同及工作流最终输出 |
| registry/policy constraints | 冻结绑定清单、权限上下文、必要的 gate 元数据 |

```text
compile(plan, registry_snapshot, policy_snapshot):
    parse with strict size and schema constraints
    index tasks by ID; reject duplicates
    build dependency graph; validate edges and detect cycles (Kahn)
    resolve exact capability versions from trusted snapshot
    for each task in stable topological order (tie break by task ID):
        verify bindings refer only to inputs or graph ancestors
        verify schema compatibility and policy restrictions
        emit stage via trusted capability-specific compiler
    validate workflow outputs and compiled graph
    freeze static transitive dependency closure
    serialize canonical JSON (stable key order, UTF-8, no NaN/Infinity)
    compute manifest/definition digests and store snapshot atomically
    return handle + diagnostics + risk/approval preview
```

拓扑校验 O(V+E)，使用优先队列保证稳定同层顺序时为 O((V+E) log V) 上界。祖先检查可通过有界节点集合完成。序列化、Schema 及绑定解析成本另计。生成扩展节点时必须保持同样的图语义；若所有节点均为原生类型且不需要扩展合同，可额外导出纯上游 Manifest（不承诺受保护治理语义脱离扩展入口仍成立）。

## 7. 子工作流执行详细设计

### 7.1 运行时静态调用

```mermaid
sequenceDiagram
  participant P as Parent Engine
  participant C as Coordinator / SubworkflowExecutor
  participant I as InstanceManager
  participant S as DefinitionStore
  participant E as Child Engine
  P->>C: eligible workflow_action
  C->>S: resolve frozen child definition
  C->>C: validate input + policy + active call chain
  C->>I: get_or_prepare(invocation key)
  I-->>C: durable child ID
  C->>E: start or advance SAME child instance
  alt child completes
    E-->>C: outputs + terminal proof
    C->>C: validate / map outputs
    C->>I: commit result pending parent acknowledgement
    C-->>P: complete node with mapped outputs
    P->>I: acknowledge committed stage
  else child pauses
    E-->>C: current checkpoint
    C->>I: save WAITING_CHILD association
    C-->>P: suspend, propagate leaf checkpoint
  else child fails
    E-->>C: structured failure
    C->>I: save failure + child ID
    C-->>P: fail node with cause and recoverability
  end
```

逻辑调用唯一键为 `(parent_instance_id, stage_id, invocation_generation)`。V1.0 generation 初始为 0，普通重试始终复用 generation；新根运行使用新根 ID。对已完成子调用不支持隐式重新执行，若原生 re-arm 涉及已完成调用，扩展层检查输入/定义是否一致：一致则复用提交结果；不一致则停止，要求新运行或未来明确失效策略。输入变化不得覆盖旧调用记录。不同父节点调用同一定义是合法的不同子实例。

### 7.2 运行时动态调用

父 DAG 中固定的规划节点、编译节点、审批节点和调用节点依次执行，动态部分仅是被调用子定义。

```yaml
name: analyze_project
extension_version: 1
stages:
  - name: discover
    python_action: {action_id: discover_modules}
  - name: plan
    run_after: [discover]
    operator_action:
      instructions: "'根据已发现模块与能力目录生成结构化规划'"
      json_schema:
        type: object
        required: [plan]
        properties: {plan: {type: object}}
        additionalProperties: false
    x_review: {role: agent}
  - name: compile
    run_after: [plan]
    python_action: {action_id: compile_workflow_plan}
  - name: approve
    run_after: [compile]
    operator_action:
      instructions: "'审查生成的子工作流及执行范围'"
    x_review: {role: human, scope: launch_generated_workflow}
  - name: execute
    run_after: [approve, compile]
    workflow_action:
      workflow_ref: {from: stage_output, stage: compile, key: definition_handle}
      input_mapping:
        project_id: {from: input, key: project_id}
      output_mapping:
        summary_ref: {from: child_output, key: summary_ref}
  - name: summarize
    run_after: [execute]
    python_action: {action_id: summarize_results}
```

该片段省略根输入/输出 Schema、原生 actions 注册和人工 gate 的完整 Schema；完整示例须在实施中补足并通过验证。`compile_workflow_plan` 是可信扩展能力，不是 Agent 任意 Python。它输出 DefinitionHandle、摘要、预览及必要审批材料；`approve` 的可信审批记录由扩展控制面保存，不使用普通 payload 中的布尔值代替授权。若生成定义的输入/输出合同与调用节点不兼容则在子启动前失败。

```mermaid
flowchart TD
  A[父：探索项目] --> B[父：Agent 规划]
  B --> C[父：验证、编译、冻结]
  C --> D{人工评审/策略}
  D -->|拒绝| X[阻塞或终止，不执行]
  D -->|批准| E[父：workflow_action]
  E --> F[子：模块 A 分析]
  E --> G[子：模块 B 分析]
  E --> H[子：模块 C 分析]
  F --> I[子：整合]
  G --> I
  H --> I
  I --> J[父：汇总]
```

图中子 DAG 分支仅表示逻辑依赖，执行仍串行。不同项目可以产生不同节点数和依赖，父实例摘要保持不变。若生成的子定义再包含动态工作流，重复同一机制，并在每层执行权限缩减及资源限额校验。

### 7.3 调用算法与边界

```text
advance_workflow_node(parent, stage):
    assert stage is eligible according to upstream trigger semantics
    resolve and verify frozen definition handle and provenance
    validate active policy, parent permission, approval, schemas
    map child inputs, compute input digest
    validate active call chain and root resource budgets
    invocation = get_or_prepare(parent.id, stage.id, generation=0)
    assert invocation definition/input match; never silently replace
    reconcile persisted invocation with actual child passport
    if child not started: start exactly this reserved logical ID
    elif child waiting: return leaf checkpoint unless valid resume received
    elif child failed: return failure unless explicit permitted recovery
    elif child completed: reuse its durable result
    otherwise: advance only when safe
    if completed:
        map and validate outputs; persist result intent
        commit parent stage output once; reconcile acknowledgement
    elif waiting:
        record wait reason and propagate suspension to root
    else:
        record cause and propagate failure/abort/reconciliation
```

递归检查：静态引用闭包构建时以 DFS 检测环；运行时比较当前祖先链中的逻辑 definition_id 与摘要，任何活动链重复逻辑 ID 均拒绝（防止版本变化逃避递归限制）；不同分支重复使用同一 ID 允许。动态定义以不断更换 ID 逃避环检测时仍受深度、实例总数及计划大小限制。根锁在资源计数、ID 预留和持久化时覆盖，已失败/终止实例仍计入根预算，避免无限重试创建。

## 8. 生命周期、检查点与恢复

### 8.1 扩展逻辑状态

```mermaid
stateDiagram-v2
  [*] --> PREPARED
  PREPARED --> RUNNING: start
  RUNNING --> WAITING_GATE: operator checkpoint
  RUNNING --> WAITING_CHILD: child suspended
  RUNNING --> COMPLETED: success + validated output
  RUNNING --> FAILED: known failure
  RUNNING --> NEEDS_RECONCILIATION: unknown effect / inconsistent state
  WAITING_GATE --> RUNNING: valid resume
  WAITING_CHILD --> RUNNING: child result / routed resume
  WAITING_CHILD --> FAILED: child fails
  WAITING_GATE --> ABORTED: reject / abort
  WAITING_CHILD --> ABORTED: abort
  RUNNING --> ABORTED: cooperative abort
  FAILED --> RUNNING: explicit permitted retry
  NEEDS_RECONCILIATION --> RUNNING: authorized reconciliation
  NEEDS_RECONCILIATION --> ABORTED: abandon
  COMPLETED --> [*]
  ABORTED --> [*]
```

状态是扩展投影而非声称上游已有枚举。原生 `PAUSED` 可携带扩展等待原因；`RUNNING` 可由已取得运行锁与非终态证据投影。`WAITING_CHILD` 表示父调用节点等待叶子或明确推进条件；没有仍在后台运行的引擎进程承诺。`SKIPPED` 是节点状态，不是成功的子实例终态；子 DAG 按原生触发语义结束且输出校验通过才可成功。

| 子结果 | 父调用逻辑状态 | 原生集成建议 | 下游行为 |
|---|---|---|---|
| 完成且输出有效 | COMPLETED | 原生完成 stamp | 依赖允许时继续 |
| 等待 Agent/人工 | WAITING_CHILD | 原生暂停 + 扩展 wait kind | 不推进该依赖 |
| 可恢复轮询等待 | WAITING_CHILD | 暂停 + 明确 next operation | 不推进，显式继续 |
| 失败或输出无效 | FAILED | 失败 + child error ref | 遵循原生失败触发规则；成功依赖不运行 |
| 拒绝/终止 | ABORTED | 显式拒绝/失败映射，避免成功 | 停止该运行正常调度 |
| 副作用不确定 | NEEDS_RECONCILIATION | 阻塞 + 扩展诊断 | 禁止自动重试 |

V1.0 对扩展模式的拒绝/abort 采取保守策略：终止当前根的正常推进，已提交产物仍保留；不承诺杀死已启动外部进程或自动回滚。受信任清理/补偿必须另有定义及授权。对于普通上游工作流继续保留原生行为。

### 8.2 Checkpoint 合同

```json
{
  "checkpoint_id": "cp_01",
  "root_instance_id": "root_01",
  "instance_id": "child_02",
  "stage_id": "review_requirements",
  "path": ["root_01", "requirements", "child_02", "review_requirements"],
  "revision": 7,
  "kind": "human",
  "definition_digest": "sha256:<digest>",
  "instructions": "评审需求成果",
  "payload_schema": {"type": "object"},
  "required_scope": "review_requirements",
  "allowed_resolutions": ["APPROVE", "REJECT"]
}
```

`kind`: `agent`、`human`、`poll`（后者使用继续/轮询操作，不接受人工批准冒充结果）。Checkpoint ID 和 revision 绑定当前等待事件。响应包括 root_id、checkpoint_id、expected_revision、resolution、payload、可信 approval_ref（人审时）和 response_id。Router 验证当前叶子、JSON Schema、身份、版本、权限和决议；重复同一 response_id 返回当前状态，不能重复消费，冲突响应拒绝。对人审，调用原生 resume 前先验证外部授权记录。对 Agent 分析节点，允许已授权 Agent 提交结构化分析结果，但不能跨越人审节点。

### 8.3 跨进程恢复序列

```mermaid
sequenceDiagram
  participant A as Agent / CLI
  participant R as CheckpointRouter
  participant S as RunStore
  participant H as ApprovalProvider
  participant C as Child Engine
  participant P as Parent Engine
  A->>R: status(root_id)
  R->>S: reconcile / locate leaf
  R-->>A: leaf checkpoint + revision
  A->>H: obtain trusted review (if human)
  A->>R: resume(root_id, checkpoint, revision, response)
  R->>S: lock root / verify current state
  R->>H: validate approval if required
  R->>S: persist response intent
  R->>C: advance same child at leaf
  alt next child checkpoint
    C-->>R: WAITING
    R->>S: record new leaf and consume old response
    R-->>A: suspended, new checkpoint
  else child success
    C-->>R: COMPLETED
    R->>P: validate outputs and continue parent
    P-->>R: next outcome (repeat upward)
    R-->>A: status / next checkpoint
  else child failure
    C-->>R: FAILED
    R-->>A: failure with path and recovery hint
  end
```

根实例唯一协调器按调用栈驱动叶子；子实例不需要单独用户操作才能恢复。直接对受管理子 ID 执行原生 resume 应由 Fork 拒绝或转发至根协调器，以防父子状态分裂。无权绕过受保护模式执行底层普通 CLI；对于有宿主机完全控制权的恶意进程不能提供强隔离承诺。

## 9. 数据持久化、版本与崩溃一致性

### 9.1 本地布局（建议）

```text
$LIGHTFLOW_STATE_DIR/                 # 遵循上游状态根，具体路径以适配器为准
  lightflow_state_<root-id>/passport.json
  lightflow_state_<child-id>/passport.json
  extension/
    definitions/<definition-digest>/
      manifest.json                   # frozen canonical manifest
      metadata.json                   # contract, bindings, environment, source mapping
    plans/<plan-digest>.json           # normalized, no credentials
    roots/<root-id>/
      lock
      state.json                      # root-owned invocation/checkpoint projection + intents
      events.jsonl                    # audit projection; not transactional source of truth
      artifacts/                      # managed artifacts only
    registry/<registry-digest>.json
    policies/<policy-digest>.json
```

保留每个实例自己的原生 Passport，不将所有子输出复制到父。根 sidecar `state.json` 作为扩展调用关联、意图与检查点响应去重的权威记录；原生 Passport 是原生节点状态的权威记录。`events.jsonl` 为可重建/补写的审计投影，不能因为单个日志 append 成功就认定状态已提交。状态中保留事件序号与待投影记录，审计失败显式诊断；写入采用临时文件、flush/fsync、原子替换及平台适用目录同步，保证级别以支持的本地文件系统测试为准。拒绝网络共享文件系统未经验证的锁/原子性假设。

### 9.2 数据实体关键字段

| 实体 | 主键 | 必要字段与约束 |
|---|---|---|
| DefinitionSnapshot | definition_digest | manifest_digest、contracts、registry/policy digest、compiler_version、environment_fingerprint、static child handles、source_plan_digest |
| WorkflowInstance | instance_id | root_id、parent invocation（根为空）、definition_digest、input_digest、passport_locator、state/revision、created_at |
| InvocationRecord | parent_id+stage_id+generation | child_id 唯一、definition_digest、input_digest、权限、phase、result_digest、错误引用 |
| CheckpointRecord | checkpoint_id | root/instance/stage、revision、kind、schema、status、consumed_response_id |
| ApprovalRecord | approval_id | provider proof、target digest、input digest、scope、decision、expiry、consumption target |
| ArtifactRef | artifact_id | producer instance/stage、relative locator、digest、media_type、size、access scope |
| AuditEvent | root_id+seq | event_type、instance/stage、revision、timestamp、actor、correlation、redacted metadata |

```mermaid
classDiagram
  class WorkflowInstance {
    +instance_id: str
    +root_id: str
    +definition_digest: str
    +input_digest: str
    +state_revision: int
  }
  class InvocationRecord {
    +parent_id: str
    +stage_id: str
    +generation: int
    +child_id: str
    +phase: str
  }
  class DefinitionSnapshot {
    +definition_digest: str
    +registry_digest: str
    +policy_digest: str
    +environment_fingerprint: str
  }
  class CheckpointRecord {
    +checkpoint_id: str
    +revision: int
    +kind: str
  }
  WorkflowInstance "1" --> "0..*" InvocationRecord : owns
  InvocationRecord "0..1" --> "1" WorkflowInstance : identifies child
  WorkflowInstance "*" --> "1" DefinitionSnapshot : freezes
  WorkflowInstance "1" --> "0..*" CheckpointRecord : waits
```

### 9.3 事务边界与幂等

没有跨 Passport 和 sidecar 的原子事务，因此采用持久化意图 + 对账，而不是假设两次写入天然一致。Invocation phase：`PREPARED → CHILD_STARTED → WAITING/FAILED/RESULT_READY → PARENT_COMMITTED`（WAITING/FAILED 可合法返回 CHILD_STARTED；ABORTED 和 RECONCILE_REQUIRED 另记）。子 ID 先生成并持久化，再启动。稳定操作键由实例/节点/逻辑调用导出；attempt 序号另存，不替换幂等键。结果提交使用保存的输出摘要和阶段版本。

| 崩溃窗口 | 恢复策略 |
|---|---|
| 写 PREPARED 之前 | 没有合法子启动记录；可按正常流程预留 |
| PREPARED 已存、尚未创建 Passport | 使用预留 child_id 启动；若存在部分状态先检查完整性 |
| 子 Passport 已建立、sidecar 未标记启动 | 读取并验证 ID/摘要，采用原实例；禁止新建第二个 ID |
| 子外部动作已发生但无完成记录 | 只读/幂等能力按策略重试；非幂等或不明情况 NEEDS_RECONCILIATION |
| 子完成、结果未提交到父 | 读取子终态证据、重新校验输出并写 RESULT_READY |
| 父完成已写、sidecar 未确认 | 根据父阶段输出摘要与 invocation marker 对账；一致则标记 PARENT_COMMITTED，不重新执行 |
| 审批响应 intent 已写、原生 resume 结果未知 | 检查原生阶段 revision/记录，若已消费则补记；无法判定则阻塞，不盲目提交 |
| 文件损坏/内容摘要不一致 | 停止推进；报告明确定位及运维恢复建议，不自动清空或 --force |

运行锁：一个根同一时刻只允许一个协调推进请求；锁顺序为 root lock → 当前实例上游锁，不能在持有子锁时反向获取父锁或重入同一原生锁。适配器需把暂停结果返回而不是在持有锁时等待人工响应。M0 验证上游锁作用域；必要时将调度分段、释放原生锁后再推进子实例，由根锁和意图记录保证一致性。原生 `status` 的并发读取应采用安全快照；管理动作/cleanup 不能删除活动根依赖。

### 9.4 定义冻结与版本兼容

- 生成 Plan 与 Manifest 分别做内容寻址，恢复只读取实例绑定的快照，不读取工作目录里后来变更的同名 YAML。
- 静态依赖在根启动前解析为精确版本并冻结引用闭包；动态依赖在编译/启动子实例前冻结并授权。
- 能力和策略记录快照版本；恢复校验受信任代码包和依赖环境指纹（至少包/构建摘要、Python/核心版本、能力入口版本）。当前策略若撤回权限，即使旧审批仍在期限内也拒绝推进。不得因为版本锁定而绕过撤销。
- V1.0 不迁移活动实例到新运行代码环境。发现不一致则提示恢复已锁定环境或运维审查；不可悄悄继续。
- 普通上游 Passport 保持原格式；扩展 sidecar 自带 schema_version。扩展格式升级必须显式备份与迁移测试。

## 10. CLI、Agent Skill 和集成协议

为避免与原生 CLI 冲突，建议把新增受保护入口放在 `lightflow ext ...` 命令组。普通 `lightflow start/resume/status` 继续可用；包含 `extension_version` 的定义及受管理实例在普通入口应转发或提示使用 ext，不得静默丢弃扩展字段。以下命令均为拟议接口。

| 命令 | 作用 |
|---|---|
| `lightflow ext capabilities list --json` | 查询当前授权可用能力 |
| `lightflow ext plan validate --file plan.json --json` | 纯结构、图、语义及策略校验 |
| `lightflow ext plan compile --file plan.json --json` | 生成冻结定义与审查预览，不运行业务 |
| `lightflow ext review request --definition HANDLE --input-file inputs.json` | 创建绑定输入的审查请求 |
| `lightflow ext review submit --request ID --proof-file proof.json` | 提交可信审批 provider 证明；不是任意 Agent 声明身份 |
| `lightflow ext start --definition HANDLE --input-file inputs.json --approval ID` | 启动已验证/获批定义，静态可信定义按策略确定审批需求 |
| `lightflow ext start --workflow parent.yaml --input-file inputs.json` | 启动本地可信扩展父流程，冻结定义并按策略审查 |
| `lightflow ext status --root ID --tree --json` | 查询父子状态、当前叶子和诊断 |
| `lightflow ext resume --root ID --checkpoint CP --revision N --response-file response.json` | 提交当前叶子响应，必要时包含审批证明引用 |
| `lightflow ext retry --root ID --instance CHILD` | 对明确失败且可恢复的原实例进行重试 |
| `lightflow ext continue --root ID` | 继续轮询或无需人工输入的可推进实例 |
| `lightflow ext abort --root ID` | 终止后续正常调度，保留记录 |

`--json` 输出单一 JSON envelope；人类摘要输出到 stderr 或文本模式，避免混杂。建议扩展命令 exit 0=命令正常完成（validate/status 等）或运行已完成，2=运行等待，1=运行失败，3=参数/校验错误，4=权限/审批问题，5=一致性或基础设施错误。此为扩展 CLI 约定，不声称与全部原生 0–5 语义相同；适配器须精确映射锁定版本的退出码。`status` 成功查询等待实例仍返回 0，等待状态在 envelope 中。

```json
{
  "schema_version": 1,
  "operation": "resume",
  "status": "WAITING_CHILD",
  "root_id": "root_01",
  "active_path": ["root_01", "requirements", "child_02"],
  "revision": 8,
  "checkpoint": {"id": "cp_02", "kind": "human", "instance_id": "child_02", "stage_id": "review"},
  "next_operation": "resume",
  "diagnostics": []
}
```

### 10.1 Agent Skill 协作规范

规划 Skill：读取目标和授权能力 → 拆分任务与依赖 → 输出 WorkflowPlan → 调用 validate/compile → 展示 DAG 与风险 → 请求人工评审（按策略）→ 仅在允许时启动。执行 Skill：查询 root → 读取 current checkpoint → 区分 Agent、人工和轮询 → 按相应接口处理 → 遇到不可恢复错误报告而不使用 force。Agent 不直接改 Passport、审批记录或编译后的文件，不自行扩大能力权限，不以聊天历史作为运行事实来源。

Skill 规范中应包含最小 plan 示例、失败诊断示例、人工确认协议、恢复流程、能力目录查询及禁止操作。外部 Agent 可是 Codex 或其他能调用 CLI 的工具，无需 Runtime 持有模型 API Key。

## 11. 安全设计、错误与可观测性

### 11.1 安全控制

| 威胁 | 防护设计 | 局限 |
|---|---|---|
| Agent 注入任意代码 | 严格 Plan Schema、注册能力、固定 wrapper、上游导入前缀白名单 | 受信任 Python 本身可执行宿主权限内操作 |
| 恶意 YAML/JSON | 安全 loader、拒绝重复键、未知字段、限制深度/大小/aliases，拒绝远程 Schema 引用 | 不把解析器当沙箱 |
| 路径逃逸/符号链接 | 仅受控根目录与内容寻址句柄；规范路径检查、拒绝可变不可信符号链接，必要时安全 open | 同权限恶意进程需 OS 隔离 |
| 越权调用 | 有效权限=父权限∩注册能力∩当前策略；每次调用/恢复校验 | 权限必须由业务适配器真正执行 |
| 伪造/重放审批 | 可信 provider、绑定目标和输入、revision、有效期、消费记录 | 共用宿主账号且 Agent 可写审批文件时无法防恶意伪造；受保护模式须独立身份/隔离 |
| 动态规划爆炸 | 资源限额、活动链检测、禁止无限重新规划 | 不保证业务动作自身资源使用；适配器需 timeout/budget |
| 敏感数据泄露 | 计划只用引用、最小输入映射、日志脱敏、文件权限（POSIX 0700/0600 等） | Passport 可能包含实际运行值，磁盘未自动加密；需部署者管理 |
| 非幂等重复写入 | 稳定操作键、恢复对账、手动重试策略 | 不承诺任意外部 API exactly-once |

可信审批接口建议采用独立人工 CLI/签名工具或受保护审批服务，可使用独立 OS 身份/受保护签名密钥实现。审批 provider 在 V1.0 应有测试实现和至少一种可用的可信本地部署方式；若实际运行只采用聊天内 Agent 传递批准，则仅作为协作模式，标明无法提供强防伪，不允许启动配置为 protected 的操作。默认自动策略仅能批准明确低风险且受信任策略允许的动作；生成计划默认仍需人工批准。

### 11.2 错误模型

| 错误码 | 含义 | 恢复建议 |
|---|---|---|
| LF_SCHEMA_INVALID | 合同格式不合法 | 修订计划/参数 |
| LF_GRAPH_CYCLE | DAG 或活动调用链存在环 | 修订结构 |
| LF_CAPABILITY_UNKNOWN | 能力不存在或版本不匹配 | 查询注册表，修订计划 |
| LF_BINDING_INVALID | 数据绑定不可达、缺失或类型不符 | 修订依赖/映射 |
| LF_PERMISSION_DENIED | 权限或策略不允许 | 不重试；由维护者审查合法策略 |
| LF_APPROVAL_REQUIRED | 缺少有效授权 | 请求相应人工确认 |
| LF_CHECKPOINT_STALE | 检查点、revision 或响应已失效 | 查询当前叶子 |
| LF_DIGEST_MISMATCH | 定义、能力、环境或输入摘要不一致 | 恢复锁定版本/新建已审批运行 |
| LF_RESOURCE_LIMIT | 超限 | 简化计划或经审查调整上限 |
| LF_CHILD_FAILED | 子流程执行失败 | 根据 cause 选择同实例恢复 |
| LF_OUTPUT_INVALID | 子输出不符合合同 | 修复能力或对账，不推进父 |
| LF_STATE_CONFLICT | 状态/锁/revision 冲突 | 查询、释放有效锁或对账 |
| LF_EFFECT_UNKNOWN | 外部副作用不确定 | 人工对账，不自动重试 |
| LF_COMPILE_FAILED | 可信编译/上游结构验证失败 | 根据诊断修复定义或适配器 |
| LF_STATE_CORRUPT | 文件缺失/损坏、校验失败 | 停止并从可信备份恢复 |

每条诊断包含 `code, message, severity, retriable, root_id, instance_id, stage_id, task_id, json_pointer, cause_ref, next_operation`（不适用字段可省略）。CLI 不返回任意原始堆栈给 Agent；开发者模式可查看经过脱敏的详细信息。

### 11.3 审计与状态树

事件类型建议：PLAN_VALIDATED、DEFINITION_FROZEN、APPROVAL_REQUESTED/DECIDED、INSTANCE_PREPARED/STARTED、CHILD_LINKED、CHECKPOINT_OPENED/RESOLVED、RESULT_READY/COMMITTED、RUN_FAILED/ABORTED、RECONCILIATION_REQUIRED。事件携带定义摘要、actor、序号、关联实例和阶段，不记录秘密值。

```text
root_01 project_design  WAITING_CHILD
├─ initialize          COMPLETED
├─ requirements        WAITING_CHILD
│  └─ child_02 requirements_analysis  WAITING_GATE
│     ├─ collect       COMPLETED
│     ├─ analyze       COMPLETED
│     └─ review        WAITING_GATE [human, cp_02, revision=8]
└─ architecture        PENDING
Next: ext resume --root root_01 --checkpoint cp_02 --revision 8 ...
```

基础树形状态为 P0；HTML 图和高级产物检索为 P1。对超过显示上限的树提供分页/深度限制，叶子检查点仍须明确输出。

## 12. 上游集成与 Fork 维护

| 上游位置/接口类别 | 预计改动 | 风险及验证 |
|---|---|---|
| Manifest schema/loader | 识别 extension_version、workflow_action、扩展合同；纯原生路径不变 | 未知字段校验、互斥节点、路径处理 |
| DAG compiler | 扩展节点参与相同依赖/条件/拓扑检查 | 不让虚拟子节点绕过触发规则；条件 false 不创建实例 |
| `lightflow/engine.py` 执行分派 | 增加扩展节点 handler 与 WAITING 传播接口 | 子等待不能被当普通 Python 成功或失败；避免持锁等待 |
| 状态/Passport API | 复用合法状态提交与读取；sidecar 关联 | 原生 re-arm、已完成节点重试、输出顶层 merge、崩溃窗口 |
| CLI resume/status | 扩展入口、受管理子实例路由、机器输出 | 防止原生入口绕过扩展授权；旧命令回归 |
| Python Action executor | 可信能力 wrapper 和重试模式检查 | 非幂等 action 不被原生自动 retry；未知副作用阻塞 |
| Skills / docs / examples | 新规划协议及嵌套执行说明 | Agent 不直接改状态，不跳过人审 |

候选路径依赖实际 commit，不将上表视为精确源码修改清单。M0 优先阅读 schema、compiler、engine、Passport/state、CLI、Action executor、测试，并确认原生暂停/失败及恢复契约。可查看 [上游技术参考](https://github.com/google/lightflow/blob/main/docs/reference.md) 与 [engine.py](https://github.com/google/lightflow/blob/main/lightflow/engine.py)。

Fork 建议设置 `upstream` remote，保留 Apache-2.0 许可证及归属；主分支跟踪明确的上游基线，扩展按小 PR/commit 维护。升级流程：同步上游→检查 schema/状态/锁/执行分派变更→兼容测试→扩展恢复与安全测试→记录新版兼容矩阵。不得在存在活动实例时无审查切换核心版本。原生能力的完整回归基线应在扩展前先记录。

## 13. 验收测试与需求追溯

以下为验收设计，不是已执行结果。P0 测试应尽量自动化；可信人工身份路径需要部署级联调。所有样例能力可用受控 Python stub，不需要模型 API。

| 测试 | 场景与操作 | 预期结果 | 需求 |
|---|---|---|---|
| T01 | A→静态子 B→C；另单独运行 B | 顺序正确，B 独立可运行 | COM-01,NFR-01 |
| T02 | 根→子→孙，重复 stage 名称 | 独立 ID/Passport，无命名冲突 | COM-02 |
| T03 | 合法输入、缺字段、类型不符、未授权秘密 | 仅白名单映射，非法输入不启动 | COM-03 |
| T04 | 子返回合法值/缺必填输出 | 合法映射仅提交一次；非法不推进成功下游 | COM-04 |
| T05 | 重复 status/resume 和失败重试 | 同一调用键与 child_id，无重复实例 | COM-05 |
| T06 | A→B→A、不同版本同 ID、动态深度/实例超限；重复兄弟调用 | 递归/超限拒绝；非递归合法 | COM-06,NFR-08 |
| T07 | run_if=false、依赖未完成及原生触发规则 | 不创建子；保持原生跳过/失败依赖行为 | COM-07,NFR-01 |
| T08 | 三层子到人审 gate 后退出 CLI | 根 WAITING_CHILD，返回准确叶子，正常下游未运行 | RUN-01/02,NFR-01 |
| T09 | 新进程恢复正确/错误/过期/重复响应 | 仅正确响应生效一次，逐层推进 | RUN-03 |
| T10 | 子中间节点失败后显式 retry | 原因可定位，复用 ID，完成上游不重跑 | RUN-04,NFR-01 |
| T11 | PREPARED/子创建/输出提交/审批消费窗口杀进程；不明副作用 | 对账恢复或阻塞，无重复逻辑子、无盲重试 | RUN-05,NFR-02/10 |
| T12 | 人工拒绝、abort 后再次 resume | 停止正常调度，保留已发生操作记录 | RUN-06 |
| T13 | 根 status/tree/json 与子反查 | 路径、摘要、错误码、来源与下一步齐全 | RUN-07,GOV-02,NFR-06 |
| T14 | 合法 Plan、重复 ID、非法字段、相同输入重复编译 | 确定性摘要，结构诊断可定位，独立启动有效 | PLN-01/02/04/07 |
| T15 | 环、未知能力、越权 import、下游引用、Schema 错、非法表达式；用有副作用 stub 验证 | 全部拒绝，校验无业务副作用 | PLN-02/03/05,DYN-04,GOV-03,NFR-05 |
| T16 | 无批准/篡改计划或输入/旧批准/伪身份/过期/重放 | 拒绝；仅可信精确授权可执行 | PLN-06/07,DYN-04 |
| T17 | 两类项目动态生成不同子 DAG；伪造句柄；子暂停、失败、恢复 | 父摘要不变，动态子独立恢复；无授权句柄不启动 | DYN-01–04 |
| T18 | 静态子展开（P1） | 纯 DAG 等价结果与命名重写正确 | COM-08 |
| T19 | HTML 图、批量语法（P1） | 树图可视，批量仍串行且资源有界 | RUN-08 |
| T20 | 参数化模板（P1） | 合法参数产生不同计划，非法参数拒绝 | PLN-08 |
| T21 | 运行后替换 YAML、目录、能力版本或策略；篡改状态 | 固定快照恢复，环境不符/撤权/损坏拒绝，来源可追溯 | GOV-01/02,NFR-10 |
| T22 | 路径逃逸、symlink、未授权秘密、日志泄露、身份伪造 | 拒绝越权，脱敏输出，受保护模式失败关闭 | GOV-03,NFR-05 |
| T23 | 锁定上游完整回归；旧 Passport、原生 CLI 与无服务离线样例 | 原生兼容，扩展不引入强制服务/数据库 | GOV-04/05,NFR-03/07 |
| T24 | 定义版本发布、检索和导入（P1） | 精确版本与摘要稳定，活动实例不变 | GOV-06 |
| T25 | 100 节点/500 边、≤1 MiB 合法计划，30 次预热后测量；超限测试 | p95≤2 秒建议门槛，超限被拒绝；记录环境 | NFR-04/08 |

NFR-09 通过上述 P0 测试覆盖表、测试夹具及 CI 报告验收；所有 P0 测试失败须阻断发布。对 T11、T16、T22 需进行正反例及故障注入，不只测试 happy path。

### 13.1 需求—设计追溯矩阵

| 需求 | 设计组件 | 设计章节 | 测试 |
|---|---|---|---|
| COM-01/02 | C01,C02,C03,C11,C13 | 5,7,8 | T01,T02 |
| COM-03/04 | C05,C07,C02 | 5,7 | T03,T04 |
| COM-05/06 | C03,C09,C13 | 7,9 | T05,T06 |
| COM-07 | C11,C02 | 7,12 | T07 |
| RUN-01/02/03 | C02,C04,C11,C13 | 7,8 | T08,T09 |
| RUN-04/05 | C02,C03,C09,C11,C13 | 8,9 | T10,T11 |
| RUN-06/07 | C04,C10,C12,C13 | 8,10,11 | T12,T13 |
| PLN-01/02/03 | C06,C07,C10 | 5,6 | T14,T15 |
| PLN-04/05 | C06,C08,C09,C11 | 6 | T14,T15 |
| PLN-06/07 | C06,C10,C12,C13 | 5,6,10 | T14,T16 |
| DYN-01/02/03/04 | C01,C02,C06,C08,C10,C13 | 5,7,8 | T15,T16,T17 |
| GOV-01/02 | C09,C12,C03,C10 | 9,11 | T13,T21 |
| GOV-03 | C07,C10,C09,C11 | 5,11 | T15,T22 |
| GOV-04/05 | C11,C12 | 3,10,12 | T23 |
| NFR-01/02/10 | C02,C03,C09,C11,C13 | 7,8,9 | T01,T07,T08,T10,T11,T21 |
| NFR-03/07/09 | 所有组件、CI | 3,12,13 | T23,覆盖报告 |
| NFR-04/08 | C06,C07,C08,C03 | 6,7 | T06,T25 |
| NFR-05/06 | C10,C12,C09 | 10,11 | T13,T15,T22 |
| COM-08,RUN-08,PLN-08,GOV-06 | 后续增强 | 14 | T18–T20,T24 |
| DYN-05 | 后续重新规划机制 | 14,15 | 待后续单独定义 |

## 14. 实施路线、任务分解与阶段 Gate

```mermaid
flowchart LR
  M0[锁定基线与原型 M0] --> M1[静态层次组合 M1]
  M0 --> M2[Plan IR 和编译 M2]
  M1 --> M3[动态子流程与治理 M3]
  M2 --> M3
  M3 --> M4[回归/验收/发布 M4]
  M4 --> M5[P1/P2 增强]
```

| 任务 | 工作内容 | 依赖 | 验收产物 |
|---|---|---|---|
| DEV-00 | Fork/固定 commit、记录原生 CLI、测试、状态、锁契约 | 无 | 兼容基线、源码分析报告、M0 原型 |
| DEV-01 | 扩展合同、状态结构、纯定义解析 | DEV-00 | Schema v1、普通流程兼容测试 |
| DEV-02 | DefinitionStore、冻结、根锁、InvocationRecord | DEV-01 | 版本校验、原子写与恢复夹具 |
| DEV-03 | Adapter、workflow_action 分派、输入输出映射 | DEV-01/02 | 静态嵌套样例、T01–T07 |
| DEV-04 | 父子暂停传播、CheckpointRouter、恢复对账、错误状态 | DEV-03 | 三层人工 gate、T08–T12 |
| DEV-05 | CapabilityRegistry、可信 wrapper、Policy/Approval 合同 | DEV-01 | 能力白名单、风险与授权测试 |
| DEV-06 | Plan Schema、Validator、Compiler、预览 | DEV-01/02/05 | 合法/非法规划、T14/T15 |
| DEV-07 | 动态句柄解析、审批绑定和动态子流程 | DEV-04/06 | 两个不同动态 DAG、T16/T17 |
| DEV-08 | CLI、树状状态、Agent Skill、用户指南 | DEV-04/06/07 | 可复制端到端示例、T13 |
| DEV-09 | 故障注入、安全、性能与上游回归 | DEV-07/08 | T11/T21–T23/T25、覆盖报告 |
| DEV-10 | 发布文档、兼容矩阵、版本锁定、基线评审 | DEV-09 | V1.0 发布候选及验收记录 |

| 里程碑 | 评审 Gate（必须满足后才进入下一阶段） |
|---|---|
| M0 | 原生测试基线已记录；证明可传递子暂停、复用同一实例和安全恢复，确认锁与 re-arm 语义；评审实际源码修改清单 |
| M1 | 静态多层流程、独立状态、输入输出、暂停/恢复和失败注入通过；人审通道先用受控 stub 联调 |
| M2 | 结构化 Plan、能力目录、确定性编译及无副作用验证通过；审查合同与权限模型 |
| M3 | 动态子流程和真实可信审批模式联调；不同项目生成不同子 DAG，恢复不改变父结构 |
| M4 | P0 全部验收、性能基线实测、旧流程回归、安全检查、实施文档齐备 |
| M5 | 仅在实际需求证明价值后启动 P1/P2；不修改已运行 DAG |

开发过程每个 Gate 应提交设计变更、测试证据、未解决风险供维护者确认，不将软件工程全流程压成一个自动完成的 Skill。

## 15. 风险、技术债与待确认项

| ID | 风险/未决问题 | 应对方式 |
|---|---|---|
| R01 | 上游仍为 0.x，内部 API 可能变化 | M0 固定 commit、隔离适配器、完整回归 |
| R02 | 原生暂停/re-arm 与嵌套 WAITING_CHILD 不完全兼容 | 用最小 prototype 验证；必要时修改分派/状态入口而非伪造普通 gate |
| R03 | 根和子同时持锁造成死锁 | 明确锁顺序与分段推进；跨进程测试 |
| R04 | 状态文件原子性不能覆盖外部副作用 | 幂等键、持久化 intent、对账、人工重试 |
| R05 | 用户和 Agent 共用身份，无法实现强人工授权 | 选择独立 provider 或 OS 权限分离；协作模式明确限制 |
| R06 | 动态规划无限增长或错误拆分 | 限制节点、深度、实例数，编译校验与人工预览；质量仍需领域评审 |
| R07 | JSON Schema 静态兼容性复杂 | 限制首版子集，运行时验证，复杂转换注册为可信能力 |
| R08 | 上游 Python Action 合并顶层 Payload 导致字段覆盖 | wrapper 输出隔离、保留键校验及冲突测试 |
| R09 | 固定代码环境与定义快照的关系不清 | 记录安装/构建摘要与依赖指纹，改变环境拒绝恢复；M0 确定精确方法 |
| R10 | 规划/编译性能数值未经测试 | 采用需求建议目标，M4 实测后确认 |

尚需评审的具体技术选择：独立人工审批 provider 的部署方式、扩展状态映射与 sidecar 事务实现、受限 Schema 子集、默认资源配置、支持的 Python/OS 矩阵、原生与扩展 CLI 的精确适配点。若 M0 证明某项假设不成立，更新 ADR、需求影响和验收用例后再实施，而不是静默更改方案。

## 16. 参考资料与结论

- [Lightflow README / 仓库](https://github.com/google/lightflow)
- [Lightflow Technical Reference](https://github.com/google/lightflow/blob/main/docs/reference.md)
- [Lightflow Engine 源文件](https://github.com/google/lightflow/blob/main/lightflow/engine.py)
- [Release notes](https://github.com/google/lightflow/releases)
- [创建工作流示例](https://github.com/google/lightflow/tree/main/examples/create_lightflow)
- [创建工作流 Skill](https://github.com/google/lightflow/tree/main/skills/create_lightflows)

本设计以两个核心能力为主线：`workflow_action` 统一调用静态与动态子流程；WorkflowPlan IR 统一 Agent 规划到可执行 DAG 的转换。保留每个实例的不可变结构、独立状态和原生执行机制，在组合层解决父子实例与恢复问题，在治理层解决能力、审批和可信执行问题。

本次交付仅为需求/设计文档，未 Fork、修改源码、运行样例或执行验收测试。上游基线、示例语法和 API 签名的实际适配由 DEV-00 原型确认。首版不承诺分布式、并行、任意运行时 DAG 修改或外部副作用 exactly-once。
