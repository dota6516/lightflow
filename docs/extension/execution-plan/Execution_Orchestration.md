# Lightflow 扩展任务执行编排 V1.0

文档状态：待评审；本文件是项目开发编排，不是扩展运行时本身的工作流。`task_graph.json` 是供 Agent/后续调度器消费的任务依赖数据，**不是现有 Lightflow 可直接执行的 Manifest**，不依赖尚未开发的子工作流特性启动本项目。

## 1. 基线与工作区

- 需求：[LF-EXT-SRS V1.0](baseline/Lightflow_Extension_Requirements_V1.0.md)；设计：[LF-EXT Design V1.0](baseline/Lightflow_Extension_Design_V1.0.md)。包内复制原文，不改动需求设计。SHA-256 记录在 `task_graph.json`。
- [Task_List.md](Task_List.md) 为任务索引；`tasks/LF-xxx.md` 为每项任务的独立合同；[Traceability_Matrix.md](Traceability_Matrix.md) 为追溯索引。
- 建议将此目录纳入 Fork 的 `docs/extension/execution-plan/`；实际仓库、分支、目录和支持平台由 G0 核实。`execution/` 为实施过程中创建的状态和证据区，不能覆盖本计划。
- V1.0 34 个必做任务；P1 4 个默认禁用任务；P2 DYN-05 仅有后续设计需求，不安排实施。

## 2. 里程碑与阶段依赖

```mermaid
flowchart LR
  M0[ M0 上游基线与原型 ] --> G0{G0 人工确认}
  G0 --> M1[M1 静态子流程]
  G0 --> M2[M2 规划和编译]
  M1 --> G1{G1 静态验收}
  M2 --> G2{G2 规划验收}
  G1 --> M3[M3 动态子流程与审批]
  G2 --> M3
  M3 --> G3{G3 动态验收}
  G3 --> M4[M4 CLI、验收与发布候选]
  M4 --> G4{G4 发布候选评审}
  G4 -.单独授权.-> M5[M5 P1 可选增强]
```

M1/M2 逻辑上为两条分支，但共享合同、映射、存储及适配器任务。M2 不能跳过具体 LF 依赖。默认使用一个 Agent 串行执行：M0→M1→M2→M3→M4；不要求并发。G0 通过后可由维护者允许 M2 提前开发已满足依赖的任务，但不改变 G1、G2 双门禁；同时修改共享文件需明确协调，避免冲突。

| 里程碑 | 任务 | 主要交付 | 阶段门禁 |
|---|---|---|---|
| M0 | LF-001–003 | 固定 SHA、原生回归、源码契约、暂停恢复原型及 ADR 决策 | G0 |
| M1 | LF-004–015 | 公共合同、持久化、权限基础、静态子流程、三层恢复和崩溃对账 | G1 |
| M2 | LF-016–021 | 能力注册、Plan IR、验证编译、审查预览 | G2 |
| M3 | LF-022–026 | 可信人工审批、独立生成流程、动态子流程、端到端验收 | G3 |
| M4 | LF-027–034 | CLI/Skill、状态树、安全/恢复/性能/兼容回归、候选发布 | G4 |
| M5 | LF-035–038 | 静态展开、HTML/批量、模板、共享目录 | 每项另行审批 |

## 3. 建议的串行执行批次

批次内仍按列出的任务顺序执行，任务依赖以 `task_graph.json` 为准；批次只是便于人工审阅的分组。

| 批次 | 顺序 | 产物及检查 |
|---|---|---|
| B00 | LF-001 → LF-002 → LF-003 | 确认技术假设；停止并等待 G0 |
| B01 | LF-004 → LF-005 → LF-006 → LF-007 → LF-008 → LF-009 | 公共合同、冻结、存储、最小策略、映射与实例管理 |
| B02 | LF-010 → LF-011 → LF-012 → LF-013 → LF-014 → LF-015 | 静态组合、等待、失败、对账；等待 G1 |
| B03 | LF-016 → LF-017 → LF-018 → LF-019 → LF-020 → LF-021 | 规划编译与预览；等待 G2 |
| B04 | LF-022 → LF-023 → LF-024 → LF-025 → LF-026 | 可信审批、独立生成及动态调用；等待 G3 |
| B05 | LF-027 → LF-028 → LF-029 | CLI、状态树、Agent Skill、可复制样例 |
| B06 | LF-030 → LF-031 → LF-032 → LF-033 → LF-034 | 专项回归、全量验收及候选；等待 G4 |
| B07 | LF-035–038（分别授权） | 可选增强，不阻塞 V1.0 |

## 4. 人工 Gate 与停止条件

Gate 不由 Agent 代替维护者批准。每次提交评审包含实际 commit、通过/失败/未执行的测试、变更后的 ADR 与剩余风险。记录 `APPROVED/REJECTED/CHANGES_REQUESTED`、评审者及批准范围。修改影响已批准的合同或证据时，重新评估并使相关 Gate 失效；不能因旧批准自动推进新内容。

| Gate | 触发任务 | 必须提交的证据及决定 | 解锁 |
|---|---|---|---|
| G0 | LF-003 | 上游 SHA、测试/Passport/退出码、原生状态/锁/无副作用校验原型；确定可信审批方式、平台/Schema/指纹和实际 patch；批准需求设计基线及 M0 修订 | M1、M2 |
| G1 | LF-015 | T01–T12 静态范围通过，三层等待、失败、跨进程恢复、对账；受控人审 stub 的局限明确 | 与 G2 一起解锁 M3 |
| G2 | LF-021 | Plan 合同、能力白名单、确定性编译、无副作用验证、审查材料；T14/T16 尚未完成的启动/真实审批断言有后续归属 | 与 G1 一起解锁 M3 |
| G3 | LF-026 | T14–T17 完整通过、可信本地身份联调、两种动态子 DAG 与不变父摘要；审批负例 | M4 |
| G4 | LF-034 | 全部 P0 与 NFR 验收、原生回归、安全/恢复专项、性能实测、可复现候选、兼容矩阵；无未关闭高严重度缺陷 | 确认 V1.0 候选；M5 仍需逐项授权 |

G0 前允许的只是明确授权的基线分析和原型；不得把未评审的候选设计直接投入实现。G4 不授权自动向 GitHub 推送、创建 tag/release 或部署。若 Gate 被拒绝，则暂停依赖它的任务；创建修订任务并重新评审。M1、M2 的阶段通过不替代 M4 全量验收。

## 5. 单任务执行协议

```mermaid
stateDiagram-v2
  [*] --> PENDING
  PENDING --> READY: prerequisites and gates satisfied
  PENDING --> BLOCKED: missing prerequisite or authorization
  READY --> RUNNING: assigned and scope confirmed
  RUNNING --> READY_FOR_REVIEW: implementation and evidence complete
  RUNNING --> BLOCKED: dependency or design issue
  RUNNING --> FAILED: execution/test failed
  READY_FOR_REVIEW --> DONE: reviewer accepts evidence
  READY_FOR_REVIEW --> READY: changes requested
  FAILED --> READY: authorized fix/retry
  BLOCKED --> READY: blocker resolved and verified
  DONE --> READY: approved change invalidates evidence
```

M5 初始为 DEFERRED，单项授权并通过补充设计后才可进入 PENDING。READY 不是自动批准受保护业务操作。

1. **定位**：读取任务文件、基线章节、相关依赖的执行记录与最新 Gate 记录。验证工作树、commit 和授权范围。
2. **判定**：只有 enabled、全部直接依赖 DONE、要求的 Gate 已批准、当前基线匹配且无冲突任务写同一文件时，标为 READY；否则 BLOCKED。不得把已有文件误认为已验收。
3. **执行**：选一个 READY 任务，更新 RUNNING；遵循任务范围及项目开发规范；先补测试/夹具再实现或修复。为每项任务保留可审查差异。不要直接启动未来任务以掩盖当前缺陷。
4. **验证**：运行相应测试，记录命令、环境、输入、退出码、日志、实际断言与 commit；关联的全量测试未完成时标 PARTIAL/NOT_RUN。测试失败不得标 DONE。
5. **交付**：按模板保存执行记录，生成证据及变更文件索引，提交 READY_FOR_REVIEW；维护者或经明确授权的评审者确认后才标 DONE。不得自动批准 Gate。
6. **推进**：重新计算依赖和 Gate，若无 READY 任务，输出原因、待人工动作和下一候选任务；结束本次工作，不假装后台等待。

默认一次仅执行一个任务；同一会话可在用户明确授权后继续多个已 READY 的任务，但必须保留独立结果及评审边界。若使用 Git 工作分支，每项任务提交独立可审查 commit（或记录未提交 patch，评审完成前不能作为下游稳定基线）；禁止破坏性清理已有用户修改、擅自推送或删除远端分支。

## 6. 机器可读编排数据与状态管理

`task_graph.json` 只保存不可变计划元数据：任务 ID、文件、depends_on、requires_gates、优先级、enabled_by_default、关联需求/组件/测试、Gate 触发任务。它不是运行状态，也不包含执行权限。运行状态建议由实施者创建如下文件：

```text
execution/
  state.json             # task/gate statuses, revision, baseline hash
  results/LF-001.md      # 每项任务的实际执行记录
  gates/G0.md            # 真实评审决定及证据引用
  evidence/LF-001/       # 命令日志、测试报告、patch、产物索引
  changes/CR-001.md      # 批准的设计/需求变更
```

建议任务状态含 `task_id,status,revision,baseline_sha,started_at,finished_at,owner,commit,report_ref,review_ref,blockers`；Gate 状态含 `gate_id,status,reviewer,approved_commit,scope,evidence_refs,decision_at,revision`。首次运行从 graph 生成状态，不得覆盖已有状态；原计划或基线变更需显式版本化。仅一个协调者更新状态；若未来自动化编排则需要另行实现锁、原子更新和可信审批，这不是现成能力。

调度判定伪代码：

```python
for task in plan.tasks_in_id_order:
    if not authorized(task) or not enabled(task):
        continue
    if state[task.id] not in {"PENDING", "READY", "BLOCKED"}:
        continue
    if any(state[d] != "DONE" for d in task.depends_on):
        continue
    if any(gate[g] != "APPROVED" or not approval_matches_baseline(g)
           for g in task.requires_gates):
        continue
    if not baseline_and_workspace_valid(task):
        continue
    return task.id  # 只返回下一候选任务，不自动批准/执行
return None         # 输出阻塞原因/待审批对象
```

G0 的开工前授权及 M5 的独立授权也必须检查。M2 可提前执行共享依赖已完成的任务；默认串行顺序由 §3 决定。不得通过修改 graph、状态文件或删掉依赖绕过 Gate。

## 7. 需求变更、返工及发布规则

- 发现上游接口不符：先停止影响任务，记录实际 commit、文件/行号、可复现失败，提出 ADR/CR，分析需求、设计、依赖和测试影响；维护者批准后更新基线与 graph 版本。
- 实现缺陷：建立修复记录与回归测试；原任务重新进入 READY 或新增有明确依赖的修复任务。已完成下游证据受影响则失效，重新审查相应 Gate。
- 业务能力缺失：使用明确标记的 stub 进行 Runtime 测试；不能宣称 SysML/SDAM 业务已实现。Runtime 不承担真实 LLM/数据库/领域功能实现。
- T11/T16/T22 的失败与缺少可信审批、上游兼容回归、未验证的恢复/数据完整性均是发布阻断；性能建议门槛若需调整，必须由维护者批准，而非静默降低。
- LF-033 核对全部 30 P0 功能 + 10 NFR 与设计 P0 测试实际证据，LF-034 生成候选；G4 批准才可声明验收。P1/P2 不能被计入首版交付。

## 8. 给执行 Agent 的启动指令（可复制）

> 读取本目录的 Task_List.md、Execution_Orchestration.md、task_graph.json、两份 baseline 文档。核实实际仓库与工作树及用户授权。先执行 LF-001，不提前实现扩展。每个任务只按对应 tasks/LF-xxx.md 的范围执行，保存测试证据和独立执行记录。待评审时停止，阶段 Gate 未批准不得继续；不得自动批准、修改基线或推送远端。发现不一致则报告并提交变更请求。

## 9. 编排验证

静态生成时已核查任务编号唯一、直接依赖均存在、任务 DAG 无环、M0–M5 依赖不逆向、所有 35 功能需求及 10 NFR 有归属（DYN-05 明确延期），25 个设计测试及 C01–C13 有关联。未实际执行任务、测试或验证 GitHub 仓库源码；实际可行性由 M0 原型验证。
