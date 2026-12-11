# LF-001 上游锁定与原生回归基线

| 项目 | 实际值 |
|---|---|
| 上游 `upstream` | `https://github.com/google/lightflow.git` |
| Fork `origin` | `https://github.com/dota6516/lightflow.git` |
| 锁定版本 | `v0.7.5` → `53a757ac1bf677782c9392d403d1e7fffc07e8a8`，与本地 `refs/remotes/upstream/main` 指向同一 commit |
| Fork 开工基线 | `local-patches` @ `6c27c5c5514d6f7157b65983608d3e4d95fe1bd7`，开工时工作树干净 |
| 旧 Passport 生成版本 | `v0.7.4` → `2940cc4b4ad702d20b16c1a76a5716b223a9bf98` |
| 许可证 | Apache-2.0，Fork 与上游 `LICENSE` 的 blob 均为 `d645695673349e3947e8e5ae42332d0ac3164cd7` |
| 实测主环境 | macOS 26.5.2（25F84），arm64，CPython 3.12.14 |
| 额外实测 | 同一主机上 CPython 3.14.7（现有项目虚拟环境）及 CPython 3.12.14 标准库回退 |

用本地 Git 对象验证 tag、祖先和许可证，并通过 `git archive` 导出三个指定 SHA 独立测试。未刷新远端引用。Fork 开工基线的 `lightflow/`、`tests/`、`examples/`、`benchmarks/`、`pyproject.toml`、CI 和许可证与锁定上游无差异。Fork 自有 `Makefile` 未用于上游回归。

## 源码依据

| 已核实的原生行为 | 锁定源文件 |
|---|---|
| Python 最低版本 3.10，运行依赖为 `jsonschema>=4.17.0` 与 `PyYAML>=6.0`，CLI 入口指向 `lightflow.runner:run_cli` | [pyproject.toml](../../pyproject.toml) |
| 上游 CI 在 Linux、macOS、Windows 测 Python 3.10–3.13，并在 Linux 用 3.12 测标准库回退 | [ci.yml](../../.github/workflows/ci.yml#L10) |
| `start` 先加载并编译 Manifest，再进入运行锁。恢复可使用 Passport 记录的 Manifest 路径 | [lib.py](../../lightflow/lib.py#L179) · [resume](../../lightflow/lib.py#L274) |
| Passport 通过临时文件和 `os.replace` 写入，序列化保存 `passport_version=1`。锁定版本允许读取缺失或等于 0 的版本字段，并拒绝更高版本 | [state.py](../../lightflow/state.py#L450) · [payload.py](../../lightflow/payload.py#L350) |
| 原生命令的退出码由 CLI 异常映射决定。样例直接断言 0、2、3，其他路径见上游套件 | [runner.py](../../lightflow/runner.py#L429) · [state.py](../../lightflow/state.py#L115) |

## 测试结果

| 范围 | 实际结果与证据 |
|---|---|
| v0.7.5，CPython 3.12.14，带原生依赖 | 185 通过，退出 0。[测试日志](execution-plan/execution/evidence/LF-001/python312-native.log) |
| v0.7.5，CPython 3.12.14，不加载 site-packages | 185 通过，退出 0。[测试日志](execution-plan/execution/evidence/LF-001/python312-stdlib-retry.log) |
| v0.7.5 与 Fork，CPython 3.14.7 | 两套各 185 通过，均退出 0。[上游日志](execution-plan/execution/evidence/LF-001/python314-native-retry.log) · [Fork 日志](execution-plan/execution/evidence/LF-001/python314-fork-retry.log) |
| 首次回归 | 3.12 回退、3.14 上游、3.14 Fork 各有同一项 `PermissionError`，其余 184 项通过。测试支持 `TEST_TMPDIR`，重跑时设为独立可写临时目录，未修改测试或跳过断言。[3.12 回退](execution-plan/execution/evidence/LF-001/python312-stdlib.log) · [3.14 上游](execution-plan/execution/evidence/LF-001/python314-native.log) · [3.14 Fork](execution-plan/execution/evidence/LF-001/python314-fork.log) · [测试源码](../../tests/test_lib.py#L3644) |
| v0.7.5 已安装包、本地普通 Manifest | 无状态 `status=3`，`dry_run=0` 且无 Passport，`start=2`，暂停 `status=2`，`resume=0`，完成 `status=0`。暂停时下游尚未执行，恢复后 `finish.answer=42`。[样例日志](execution-plan/execution/evidence/LF-001/native-cli.log) |
| v0.7.4 → v0.7.5 | v0.7.4 生成的暂停 Passport 以原始字节入库。v0.7.5 的 `status=2` 未改写文件，`resume=0` 后原 stamps 仍为完整前缀，格式版本仍为 1，下游输出为 42。[恢复前](execution-plan/execution/evidence/LF-001/legacy-v074-paused.passport.json) · [恢复后](execution-plan/execution/evidence/LF-001/legacy-v074-completed.passport.json) |

两种运行均使用纯本地计算夹具，响应属于夹具输入。T23 的原生回归、旧 Passport 和离线固定流程断言通过。扩展集成回归、离线提交规划和完整平台矩阵尚未执行，由 LF-032/033 验收。G0 仍需确认扩展支持的平台和 Python 版本。

## 复现

在 Fork 根目录导出已锁定的源码。环境变量 `TEST_TMPDIR` 指向不同于运行状态根的可写临时目录，复现 CLI 证据写入新的目录。

```sh
set -eu
set -o pipefail
lf_scratch=$(mktemp -d)
lf_evidence="$PWD/docs/extension/execution-plan/execution/evidence/LF-001"
mkdir -p "$lf_scratch"/{old,current,fork,external,state,output}
git archive 2940cc4b4ad702d20b16c1a76a5716b223a9bf98 | tar -xf - -C "$lf_scratch/old"
git archive 53a757ac1bf677782c9392d403d1e7fffc07e8a8 | tar -xf - -C "$lf_scratch/current"
git archive 6c27c5c5514d6f7157b65983608d3e4d95fe1bd7 | tar -xf - -C "$lf_scratch/fork"
python3.12 -m venv "$lf_scratch/env"
lf_python="$lf_scratch/env/bin/python"
"$lf_python" -m pip install 'setuptools==83.0.0' -r "$lf_evidence/requirements-python312.txt"
"$lf_python" -m pip install --no-build-isolation --no-deps "$lf_scratch/current"
"$lf_python" -m pip check

export TEST_TMPDIR="$lf_scratch/external"
export LIGHTFLOW_STATE_DIR="$lf_scratch/state"
(
  cd "$lf_scratch/current"
  PYTHONPATH=. "$lf_python" -B -m unittest discover -s tests -v
  PYTHONPATH=. "$lf_python" -S -B -m unittest discover -s tests -v
)
(
  cd "$lf_scratch/fork"
  PYTHONPATH=. "$lf_python" -B -m unittest discover -s tests -v
)
cd "$lf_scratch"
"$lf_python" -B "$lf_evidence/check_native_cli.py" "$lf_scratch/old" "$lf_scratch" "$lf_scratch/output"
```

实际 3.12 安装使用已有本地依赖缓存、`pip 25.0.1`、`setuptools 83.0.0` 和 `PIP_NO_INDEX=1`，从锁定源码构建并安装 wheel。若复现机备有上述版本的 wheel，可给第一条安装命令加 `--no-index --find-links=<wheelhouse>`。3.14 回归使用现有虚拟环境，运行依赖版本与 3.12 锁表相同，差异为 `PyYAML==6.0.4` 和无 `typing_extensions`，其 `pip` 版本为 26.2.1。原始 CLI Passport 包含生成时 Manifest 绝对路径，迁移夹具时可用显式 `--lightflow` 指向相同内容的 Manifest。[离线安装日志](execution-plan/execution/evidence/LF-001/python312-install.log) · [3.12 依赖清单](execution-plan/execution/evidence/LF-001/requirements-python312.txt)
