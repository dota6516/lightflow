# LF-003 复现与原始证据

从仓库根执行。用 [LF-001 基线报告](../../../../upstream-baseline.md#复现) 建立 CPython 3.12 锁定环境后，将下面的解释器路径替换为其绝对路径。需本地 Git 对象、OpenSSH `ssh-keygen` 和可由当前进程写入的 `/tmp`。夹具基于固定 DAG，仅使用合成审批材料和临时目录。

```sh
lf_python=/absolute/path/to/python3.12
lf_output="$(mktemp -d /tmp/lf003-replay.XXXXXXXX)/record"
lf_evidence="$PWD/docs/extension/execution-plan/execution/evidence/LF-003"
sh "$lf_evidence/reproduce.sh" "$lf_python" "$lf_output"
shasum -a 256 -c "$lf_evidence/worktree-files.sha256"
```

`reproduce.sh` 从锁定 Git 对象抽取干净源码，在临时根分别运行 11 项原型测试、5 项原生合同测试、新旧 Passport 原生 CLI 检验和 185 项上游原生测试，自动保留 stdout、退出码及样例。新运行的绝对路径、进程运行时间、临时签名与时间戳会变化，核对应看断言、状态、实例和退出码。目录中的 SHA-256 校验用来验证已提交评审的快照。

macOS Seatbelt 实验单独运行，需要宿主允许 `sandbox-exec` 对子进程施加配置。夹具由当前用户运行，管理环境不允许嵌套 Seatbelt 时返回 2 并记录 `NOT_RUN`。宿主实测只在 `/tmp` 创建一次性 Ed25519 密钥与夹具资料，结束即清理。没有按项目阶段审批授权调用任何操作。

```sh
"$lf_python" -B "$lf_evidence/prototype/check_signer_isolation.py"
```

| 文件 | 核验内容 |
|---|---|
| [prototype.log](prototype.log) | 三层等待、签名及重放负例、正常恢复、原生 re-arm、真实 SIGKILL、锁和无 import |
| [signer-isolation-seatbelt.log](signer-isolation-seatbelt.log) | 宿主通过的隔离实验记录，包含外部验签结果和临时公钥的指纹 |
| [signer-isolation-managed.log](signer-isolation-managed.log) | 托管沙箱拒绝加载嵌套 Seatbelt 的实测限制 |
| [native-contracts.log](native-contracts.log)、[native-cli.log](native-cli.log)、[upstream-unittest.log](upstream-unittest.log) | 原生 5 项合同、退出码与兼容 v0.7.4，以及完整上游回归 |
| [nested-paused](snapshots/nested-paused)、[nested-completed](snapshots/nested-completed) | 不同进程快照。同一 root、中间和叶子 Passport 及根 sidecar |
| [unknown-effect](snapshots/unknown-effect)、[conflicting-parent](snapshots/conflicting-parent) | 两种阻塞停止的状态快照。后者保留测试注入的错误摘要 |
| [native-cli-passports](native-cli-passports) | 原样保存当前和旧版生成的暂停或已完成 Passport |
| [prototype-initial.log](prototype-initial.log)、[reproduction-first-attempt.log](reproduction-first-attempt.log) | 原型首跑通过，以及复现脚本修改期间发生的首轮整包中断。定稿日志为上表对应文件 |

原型只保存必要的固定测试字段和 synthetic Passport 输入。夹具中的私钥、签名文件及临时工作目录未进入交付。所有快照均来自合成数据。
