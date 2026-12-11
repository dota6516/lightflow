# LF-004 复现与下游接口

从仓库根目录运行。解释器使用 LF-001 记录的 CPython 3.12 环境，安装清单包含 6.0.3 PyYAML、4.26.0 jsonschema 和支持 `bdist_wheel` 的 setuptools。目标输出目录须为空缺路径。脚本仅使用本地源码、已锁定的旧上游 commit 和合成样例，所有运行状态和 wheel 构建位于临时目录。

```sh
sh docs/extension/execution-plan/execution/evidence/LF-004/reproduce.sh \
  /absolute/path/to/python3.12 /absolute/path/to/new-output-dir
shasum -a 256 -c docs/extension/execution-plan/execution/evidence/LF-004/worktree-files.sha256
git apply --reverse --check docs/extension/execution-plan/execution/evidence/LF-004/implementation.patch
```

- `contracts.log` 验证 LF-004 测试和两个版本化 Manifest 夹具。
- `full-regression.log` 与 `stdlib-regression.log` 区分已安装依赖与 `-S` 的零依赖环境。后者对需要既有依赖的扩展断言标记 skip，仍执行原生完整套件及可运行的扩展合同断言。
- `native-contracts.log` 复用 LF-002 原生契约探针。`native-cli.log` 复用 LF-001 验证器，运行当前工作树和 v0.7.4 旧 producer，原始 Passport 文件在 `native-cli-passports/`。
- `wheel.log` 记录本地离线构建、临时安装、从 wheel 解析合法夹具和验证合同。
- `implementation.patch` 包含全部实现、测试与两份 Manifest 夹具。`preflight.log` 可检查上游与 G0 的批准 SHA。

## 下游合同

| 接口 | 用法与边界 |
|---|---|
| `lightflow.extensions.manifest.load_manifest(path)`、`parse_manifest(text, fmt)` | 纯结构入口。返回原生 `Lightflow` 或扩展 `Manifest`。`Manifest.to_dict()` 返回独立的原始数据副本，`stages` 和 `execution_order` 提供绑定与拓扑信息。冻结和原生执行适配分别由 LF-005、010 提供 |
| `DefinitionHandle.from_dict(data)` | 验证版本和值的形状，允许静态定义省略 `source_plan_digest`。可信 store 查找、内容重算和审批核验由下游提供 |
| `ExecutionContext`、`WorkflowInstance`、`InvocationRecord`、`Checkpoint`、`RunOutcome` | 定义扩展状态、调用意图阶段和互斥结果字段。原生 Stamp 和 Passport 类型延续原接口。LF-006、007 建立持久化及权限语义 |
| `lightflow.extensions.schemas.parse_document`、`validate_schema`、`validate_value` | 为映射和后续 Plan 校验提供安全解码及受限 Schema 校验。失败抛出 `ContractError`，可通过 `diagnostic.to_dict()` 输出诊断。`validate_value(..., code=ErrorCode.OUTPUT_INVALID)` 可归类输出合同失败 |
| `lightflow.extensions.contracts.plan.WorkflowPlanV1` | 共享 wire 类型。LF-017负责结构解析、定位任务字段和规范化 |

[LF-004 执行记录](../../results/LF-004.md)
