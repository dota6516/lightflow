# Lightflow 扩展执行任务清单 V1.0

日期：2026-12-10；状态：待评审的实施基线（未执行）。

依据：[需求 V1.0](baseline/Lightflow_Extension_Requirements_V1.0.md)、[设计 V1.0](baseline/Lightflow_Extension_Design_V1.0.md)。按原 DEV-00–10 拆分为 **34 个首版任务 + 4 个可选增强任务**；每项独立 Markdown 文档。依赖为直接依赖，阶段 Gate 另见 [执行编排](Execution_Orchestration.md)。不使用工期估算替代验收。

| 任务 | 名称 | 里程碑 | 原设计 DEV | 前置任务 | 关联测试 | 优先级 |
|---|---|---|---|---|---|---|
| [LF-001](tasks/LF-001.md) | 锁定上游与原生回归基线 | M0 | DEV-00 | — | T23 | P0 |
| [LF-002](tasks/LF-002.md) | 原生执行与状态契约逆向分析 | M0 | DEV-00 | LF-001 | T07、T08、T09、T23 | P0 |
| [LF-003](tasks/LF-003.md) | 嵌套暂停恢复与审批部署原型 | M0 | DEV-00 | LF-002 | T05、T08、T09、T11、T22、T23 | P0 |
| [LF-004](tasks/LF-004.md) | 扩展 Manifest 与公共合同 | M1 | DEV-01 | LF-003 | T01、T03、T04、T14、T23 | P0 |
| [LF-005](tasks/LF-005.md) | 定义快照与静态依赖闭包 | M1 | DEV-02 | LF-004 | T01、T06、T21 | P0 |
| [LF-006](tasks/LF-006.md) | 根状态存储、互斥与审计意图 | M1 | DEV-02 | LF-004 | T05、T11、T13、T21 | P0 |
| [LF-007](tasks/LF-007.md) | 最小权限策略与审批接口合同 | M1 | DEV-05 | LF-004 | T03、T12、T16、T22 | P0 |
| [LF-008](tasks/LF-008.md) | 输入输出映射与命名空间隔离 | M1 | DEV-03 | LF-004、LF-007 | T03、T04、T15、T22 | P0 |
| [LF-009](tasks/LF-009.md) | 实例管理、调用幂等与资源预算 | M1 | DEV-02 | LF-005、LF-006、LF-007 | T02、T05、T06、T11 | P0 |
| [LF-010](tasks/LF-010.md) | 上游适配器与 workflow_action 分派 | M1 | DEV-03 | LF-004、LF-006、LF-003 | T01、T07、T08、T23 | P0 |
| [LF-011](tasks/LF-011.md) | 静态子工作流执行与结果提交 | M1 | DEV-03 | LF-005、LF-008、LF-009、LF-010 | T01、T02、T03、T04、T05、T07 | P0 |
| [LF-012](tasks/LF-012.md) | 层次化等待与检查点路由 | M1 | DEV-04 | LF-011、LF-007 | T08、T09、T13 | P0 |
| [LF-013](tasks/LF-013.md) | 失败、重试、拒绝和终止语义 | M1 | DEV-04 | LF-012 | T10、T11、T12 | P0 |
| [LF-014](tasks/LF-014.md) | 跨 Passport/sidecar 对账与崩溃恢复 | M1 | DEV-04 | LF-013、LF-006、LF-009 | T05、T09、T11、T21 | P0 |
| [LF-015](tasks/LF-015.md) | 静态组合阶段集成验收 | M1 | DEV-03/04 | LF-014 | T01、T02、T03、T04、T05、T06、T07、T08、T09、T10、T11、T12 | P0 |
| [LF-016](tasks/LF-016.md) | 能力注册表与可信执行 wrapper | M2 | DEV-05 | LF-004、LF-007、LF-008 | T14、T15、T21、T22 | P0 |
| [LF-017](tasks/LF-017.md) | WorkflowPlan IR 解析与规范化 | M2 | DEV-06 | LF-004 | T14、T15、T25 | P0 |
| [LF-018](tasks/LF-018.md) | 图、绑定、能力与策略校验器 | M2 | DEV-06 | LF-016、LF-017、LF-008 | T15、T25 | P0 |
| [LF-019](tasks/LF-019.md) | 确定性 Plan 编译器与定义冻结 | M2 | DEV-06 | LF-018、LF-005、LF-010 | T14、T15、T21、T25 | P0 |
| [LF-020](tasks/LF-020.md) | PlanService 与审查预览 | M2 | DEV-06 | LF-019、LF-007 | T14、T15、T16 | P0 |
| [LF-021](tasks/LF-021.md) | 规划编译阶段集成验收 | M2 | DEV-05/06 | LF-020 | T14、T15、T16 | P0 |
| [LF-022](tasks/LF-022.md) | 可信人工审批与一次性授权消费 | M3 | DEV-07 | LF-015、LF-021、LF-007 | T09、T11、T12、T16、T22 | P0 |
| [LF-023](tasks/LF-023.md) | 独立 Agent 生成工作流启动 | M3 | DEV-07 | LF-022、LF-020、LF-014 | T14、T16、T21 | P0 |
| [LF-024](tasks/LF-024.md) | 动态句柄解析及可信规划节点 | M3 | DEV-07 | LF-023、LF-019、LF-011 | T15、T16、T17、T21 | P0 |
| [LF-025](tasks/LF-025.md) | 动态子工作流执行与端到端样例 | M3 | DEV-07 | LF-024、LF-022、LF-014 | T06、T15、T16、T17 | P0 |
| [LF-026](tasks/LF-026.md) | 动态编排与可信审批阶段验收 | M3 | DEV-07 | LF-025、LF-023 | T14、T15、T16、T17、T22 | P0 |
| [LF-027](tasks/LF-027.md) | CLI 命令组与原生入口保护 | M4 | DEV-08 | LF-026 | T09、T12、T13、T14、T16、T23 | P0 |
| [LF-028](tasks/LF-028.md) | 层次状态树、审计追溯与脱敏 | M4 | DEV-08 | LF-027、LF-006、LF-012 | T13、T21、T22 | P0 |
| [LF-029](tasks/LF-029.md) | Agent Skill、示例与使用指南 | M4 | DEV-08 | LF-027、LF-028 | T08、T09、T13、T14、T16、T17、T23 | P0 |
| [LF-030](tasks/LF-030.md) | 全链路故障注入与状态一致性验收 | M4 | DEV-09 | LF-028、LF-029、LF-014、LF-022 | T05、T09、T10、T11、T21 | P0 |
| [LF-031](tasks/LF-031.md) | 安全与授权边界专项验收 | M4 | DEV-09 | LF-028、LF-029、LF-022、LF-025 | T03、T15、T16、T17、T22 | P0 |
| [LF-032](tasks/LF-032.md) | 性能、限额与上游兼容验收 | M4 | DEV-09 | LF-027、LF-029、LF-025 | T06、T23、T25 | P0 |
| [LF-033](tasks/LF-033.md) | 全量验收与需求追溯闭环 | M4 | DEV-09/10 | LF-030、LF-031、LF-032 | 全量 P0 测试 | P0 |
| [LF-034](tasks/LF-034.md) | 发布候选、Fork 维护及最终评审 | M4 | DEV-10 | LF-033 | T21、T23 | P0 |
| [LF-035](tasks/LF-035.md) | 静态子工作流编译展开 | M5 | 新增 P1 | LF-034 | T18 | P1 |
| [LF-036](tasks/LF-036.md) | 层次化 HTML 与批量调用便利语法 | M5 | 新增 P1 | LF-034 | T19 | P1 |
| [LF-037](tasks/LF-037.md) | 版本化参数化 WorkflowPlan 模板 | M5 | 新增 P1 | LF-034 | T20 | P1 |
| [LF-038](tasks/LF-038.md) | 共享定义目录与版本发布检索 | M5 | 新增 P1 | LF-034 | T24 | P1 |

## 延期项

DYN-05（P2）有界重新规划、旧产物复用、补偿编排等：原设计要求单独定义有效性/授权语义及验收用例，当前不具备可执行设计，故不虚构实施任务；G4 后按需求变更流程单独立项。实时修改活动 DAG、分布式、并发、多租户不在范围内。

## 统计

- P0 功能需求 30 项，NFR 10 项。
- P0 验收测试 21 个（T01–T17、T21–T23、T25）；P1 4 个。阶段 Gate 与原测试全量通过不同，不提前宣称验收。
- 设计组件 13 个；全部关联任务。需求、测试覆盖详见 [追溯矩阵](Traceability_Matrix.md)。
