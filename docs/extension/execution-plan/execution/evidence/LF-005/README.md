# LF-005 复现与下游接口

从仓库根目录运行。使用 LF-001 记录的 CPython 3.12 环境。脚本在临时目录写入测试状态和构建 wheel，复现目录由脚本新建。

```sh
sh docs/extension/execution-plan/execution/evidence/LF-005/reproduce.sh \
  /absolute/path/to/python3.12 /absolute/path/to/new-output-dir
shasum -a 256 -c docs/extension/execution-plan/execution/evidence/LF-005/worktree-files.sha256
git apply --reverse --check docs/extension/execution-plan/execution/evidence/LF-005/implementation.patch
```

- `snapshots.log` 验证固定定义、重复调用、身份与版本、路径、并发、SIGKILL、篡改及真实代码字节变化。
- `full-regression.log` 与 `stdlib-regression.log` 记录有依赖和 `-S` 零依赖环境的工作树回归。
- `wheel-snapshot.log` 从离线构建的 wheel 冻结父子定义，删除原文件后恢复两者。`sample-closure/` 保存原始 Manifest、元数据和句柄。
- `implementation.patch` 以 LF-004 获批工作树为起点。`pyproject.before.toml` 是共享打包文件的 LF-004 获批原字节，SHA-256 与该任务索引一致。LF-005 只追加新包登记。

## 下游合同

| 接口 | 用法与边界 |
|---|---|
| `StaticCatalog(source_root, {WorkflowReference: relative_path})` | 目录由受信任调用者提供。解析以精确 ID 和版本查找，逐级无符号链接打开，只读有界本地文件。 |
| `StaticResolver(catalog, store, current_context)` | `freeze(reference)` 或 `freeze_manifest(id, definition, source_plan_digest=...)` 保存闭包。`restore(handle)` 从内容存储验证整个冻结闭包。每次操作都调用 `current_context()` 获取当时的环境和能力绑定。 |
| `DefinitionStore(state_root)` | 写入 `state_root/extension/definitions/<digest>/` 并验读单份快照。读始终校验句柄、字节摘要、当前能力和环境。需验证全闭包时调用 resolver。 |
| `DefinitionSnapshot` | `handle` 供持久化关联，`child_handle(stage)` 供精确解析下游子定义。`manifest_dict()`、`metadata_dict()` 返回独立副本，`definition()` 返回经纯结构检查的对象。 |
| `capture_environment(build_digest, components, execution_config_digest=...)` | 根据受信安装清单测量 Python 版本与 ABI、系统和架构、Lightflow 与依赖/能力包的构建标识和安装文件摘要。声明哪些包并将这些值绑定到可信部署，由集成调用者负责。 |

[LF-005 执行记录](../../results/LF-005.md)
