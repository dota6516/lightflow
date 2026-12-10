# Lightflow 扩展项目执行任务包 V1.0

本任务包将原需求、设计与 DEV-00–10 实施路线细化为 34 个首版实施任务及 4 个 P1 可选任务。每个任务独立 Markdown，含目标、依赖、需求、设计、执行步骤、产物、验收、失败处理和评审条件。当前为待评审计划，不含代码实现或实际测试结果。

## 阅读顺序

1. [任务清单](Task_List.md)：总览与任务文件索引。
2. [执行编排](Execution_Orchestration.md)：阶段、依赖、人工 Gate、任务执行协议。
3. [追溯矩阵](Traceability_Matrix.md)：需求、任务、验收与设计组件覆盖。
4. [task_graph.json](task_graph.json)：机器可读依赖数据（不是原生 Lightflow Manifest）。
5. [首项任务 LF-001](tasks/LF-001.md)：锁定上游基线（仅在用户授权后开工）。
6. [任务执行记录模板](Task_Result_Template.md)：每项实际执行均须留证据。

`baseline/` 是两份原始 V1.0 文档的原样副本；`tasks/` 为独立任务。默认串行、M0 先行、人工 Gate，P1 默认不执行；DYN-05 P2 另行设计。目录建议置于项目 `docs/extension/execution-plan/`，具体位置由维护者决定。
