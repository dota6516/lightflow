#!/usr/bin/env bash
#
# sync_upstream.sh —— 在本地定制分支上同步上游 google/lightflow 的更新
#
# 工作流：
#   upstream/main  --fetch-->  upstream-sync(镜像)  --rebase-->  local-patches(定制)
#
# 用法：
#   ./scripts/sync_upstream.sh                # 执行同步（含测试与 dry run）
#   ./scripts/sync_upstream.sh --skip-tests   # 跳过测试
#   ./scripts/sync_upstream.sh --continue     # 手动解决冲突后继续 rebase 并验证
#   ./scripts/sync_upstream.sh --abort        # 回滚到上次同步前的状态
#   ./scripts/sync_upstream.sh -h             # 帮助
#
# 可用环境变量覆盖默认配置（见下方 CONFIG 区）。

set -euo pipefail

# ============================== CONFIG ==============================
UPSTREAM_REMOTE="${UPSTREAM_REMOTE:-upstream}"
UPSTREAM_BRANCH="${UPSTREAM_BRANCH:-main}"
MIRROR_BRANCH="${MIRROR_BRANCH:-upstream-sync}"
PATCHES_BRANCH="${PATCHES_BRANCH:-local-patches}"
ORIGIN_REMOTE="${ORIGIN_REMOTE:-origin}"

# 同步前的安全备份分支（每次同步会被覆盖）
BACKUP_BRANCH="${BACKUP_BRANCH:-pre-sync-backup}"

# 验证
RUN_TESTS="${RUN_TESTS:-1}"
TEST_CMD="${TEST_CMD:-PYTHONPATH=. python -m pytest -q tests/}"
# 典型的定制工作流 manifest，用于 dry_run 校验；留空则跳过
DRY_RUN_MANIFEST="${DRY_RUN_MANIFEST:-}"

# 日志
LOG_DIR="${LOG_DIR:-logs}"
LOG_FILE="${LOG_FILE:-$LOG_DIR/sync-upstream-$(date +%Y%m%d-%H%M%S).log}"

# ============================== OUTPUT ==============================
if [[ -t 1 ]]; then
  C_RED=$'\033[31m'; C_GRN=$'\033[32m'; C_YEL=$'\033[33m'
  C_BLU=$'\033[34m'; C_BLD=$'\033[1m';  C_RST=$'\033[0m'
else
  C_RED=''; C_GRN=''; C_YEL=''; C_BLU=''; C_BLD=''; C_RST=''
fi

info() { printf '%s[sync]%s %s\n' "$C_BLU" "$C_RST" "$*"; }
ok()   { printf '%s[ ok ]%s %s\n' "$C_GRN" "$C_RST" "$*"; }
warn() { printf '%s[warn]%s %s\n' "$C_YEL" "$C_RST" "$*" >&2; }
err()  { printf '%s[err ]%s %s\n' "$C_RED" "$C_RST" "$*" >&2; }
die()  { err "$*"; exit 1; }

# ============================== ARGS ==============================
MODE="sync"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-tests) RUN_TESTS=0 ;;
    --continue)   MODE="continue" ;;
    --abort)      MODE="abort" ;;
    -h|--help)    sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)            die "未知参数: $1（使用 -h 查看帮助）" ;;
  esac
  shift
done

# ============================== HELPERS ==============================
in_repo() { git rev-parse --is-inside-work-tree >/dev/null 2>&1; }

rebase_in_progress() {
  [[ -d "$(git rev-parse --git-path rebase-merge)" ]] || \
  [[ -d "$(git rev-parse --git-path rebase-apply)" ]]
}

worktree_clean() { [[ -z "$(git status --porcelain)" ]]; }

current_branch() { git rev-parse --abbrev-ref HEAD; }

branch_exists() { git show-ref --verify --quiet "refs/heads/$1"; }

unmerged_files() {
  git diff --name-only --diff-filter=U 2>/dev/null || true
}

run_logged() {
  # 记录输出到日志，同时打印到终端
  "$@" 2>&1 | tee -a "$LOG_FILE"
  return "${PIPESTATUS[0]}"
}

# ============================== PREFLIGHT ==============================
in_repo || die "当前目录不是 git 仓库，请先 cd 到 lightflow 仓库根目录"

mkdir -p "$LOG_DIR"
: > "$LOG_FILE"
info "日志文件: $LOG_FILE"

if ! git remote get-url "$UPSTREAM_REMOTE" >/dev/null 2>&1; then
  die "未找到远程 '$UPSTREAM_REMOTE'。请先执行：
    git remote add $UPSTREAM_REMOTE https://github.com/google/lightflow.git"
fi
ok "上游远程 '$UPSTREAM_REMOTE' 已配置"

# ============================== ABORT ==============================
if [[ "$MODE" == "abort" ]]; then
  if rebase_in_progress; then
    info "检测到进行中的 rebase，执行 --abort"
    git rebase --abort || true
  fi
  branch_exists "$BACKUP_BRANCH" || die "没有找到备份分支 '$BACKUP_BRANCH'，无法回滚"
  git checkout "$PATCHES_BRANCH" 2>/dev/null || git checkout -b "$PATCHES_BRANCH" "$BACKUP_BRANCH"
  git reset --hard "$BACKUP_BRANCH"
  ok "已回滚 '$PATCHES_BRANCH' 到 '$BACKUP_BRANCH'"
  warn "上游镜像分支 '$MIRROR_BRANCH' 未回滚；如需一并恢复请手动处理。"
  exit 0
fi

# ============================== CONTINUE ==============================
if [[ "$MODE" == "continue" ]]; then
  rebase_in_progress || die "当前没有进行中的 rebase，无需 --continue"
  conflicts="$(unmerged_files)"
  if [[ -n "$conflicts" ]]; then
    err "仍有未解决的冲突文件："
    printf '  %s\n' $conflicts >&2
    die "请解决冲突并 git add 后，再运行 --continue"
  fi
  info "继续 rebase..."
  if ! run_logged git rebase --continue; then
    die "rebase --continue 失败。检查冲突后重试，或用 --abort 回滚"
  fi
  ok "rebase 完成"
  VERIFY_ONLY=1
fi

# ============================== SYNC ==============================
if [[ "${VERIFY_ONLY:-0}" != "1" ]]; then
  # 1. 工作区必须干净（rebase 要求，也避免误伤未提交改动）
  if ! worktree_clean; then
    err "工作区有未提交的改动："
    git status --short >&2
    die "请先 commit 或 stash（git stash push -m 'pre-sync'）后重试"
  fi
  ok "工作区干净"

  # 2. 备份定制分支
  if branch_exists "$PATCHES_BRANCH"; then
    git branch -f "$BACKUP_BRANCH" "$PATCHES_BRANCH"
    ok "已备份 '$PATCHES_BRANCH' -> '$BACKUP_BRANCH'"
  fi

  # 3. 同步上游镜像分支
  info "拉取上游 $UPSTREAM_REMOTE/$UPSTREAM_BRANCH ..."
  run_logged git fetch --prune "$UPSTREAM_REMOTE" || die "fetch 失败（检查网络或远程配置）"

  if ! branch_exists "$MIRROR_BRANCH"; then
    info "创建镜像分支 '$MIRROR_BRANCH'（首次同步）"
    git branch "$MIRROR_BRANCH" "$UPSTREAM_REMOTE/$UPSTREAM_BRANCH"
  fi

  git checkout "$MIRROR_BRANCH"
  # 强制对齐上游，保证镜像纯净
  git reset --hard "$UPSTREAM_REMOTE/$UPSTREAM_BRANCH"
  UPSTREAM_SHA="$(git rev-parse --short "$UPSTREAM_REMOTE/$UPSTREAM_BRANCH")"
  ok "镜像分支已对齐到 $UPSTREAM_SHA"

  # 4. 首次创建定制分支
  if ! branch_exists "$PATCHES_BRANCH"; then
    info "创建定制分支 '$PATCHES_BRANCH'（首次）"
    git checkout -b "$PATCHES_BRANCH" "$MIRROR_BRANCH"
    ok "定制分支已创建，本次同步无需 rebase"
  else
    # 5. rebase 定制提交到最新上游
    git checkout "$PATCHES_BRANCH"
    BEFORE_SHA="$(git rev-parse --short HEAD)"
    info "rebase '$PATCHES_BRANCH' ($BEFORE_SHA) -> '$MIRROR_BRANCH' ..."

    if ! git rebase "$MIRROR_BRANCH" 2>&1 | tee -a "$LOG_FILE"; then
      echo
      err "rebase 遇到冲突，已暂停。"
      echo "  冲突文件："
      unmerged_files | sed 's/^/    /' >&2
      cat >&2 <<EOF

  处理方式：
    1) 编辑冲突文件，按“优先适配上游”原则解决
    2) git add <文件>
    3) 运行: $0 --continue
    —— 或放弃本次同步 ——
       $0 --abort

  提示：查看上游改了什么：
    git log --oneline $BEFORE_SHA..$MIRROR_BRANCH
    git diff $UPSTREAM_REMOTE/$UPSTREAM_BRANCH...$MIRROR_BRANCH
EOF
      exit 2
    fi
    ok "rebase 完成：$BEFORE_SHA -> $(git rev-parse --short HEAD)"
  fi
fi

# ============================== VERIFY ==============================
FAILED=0

if [[ "$RUN_TESTS" == "1" ]]; then
  info "运行测试: $TEST_CMD"
  if bash -c "$TEST_CMD" 2>&1 | tee -a "$LOG_FILE"; then
    ok "测试通过"
  else
    err "测试失败"
    FAILED=1
  fi
else
  warn "已跳过测试 (RUN_TESTS=0)"
fi

if [[ -n "$DRY_RUN_MANIFEST" ]]; then
  if [[ ! -f "$DRY_RUN_MANIFEST" ]]; then
    warn "dry_run manifest 不存在: $DRY_RUN_MANIFEST（跳过）"
  elif ! command -v lightflow >/dev/null 2>&1; then
    warn "未找到 lightflow 命令（跳过 dry run）"
  else
    info "dry run: $DRY_RUN_MANIFEST"
    if lightflow dry_run --lightflow="$DRY_RUN_MANIFEST" 2>&1 | tee -a "$LOG_FILE"; then
      ok "dry run 通过"
    else
      err "dry run 失败"
      FAILED=1
    fi
  fi
else
  warn "未设置 DRY_RUN_MANIFEST，跳过 dry run"
fi

# ============================== DONE ==============================
echo
if [[ "$FAILED" != "0" ]]; then
  err "同步完成但验证失败。请检查后修复；如需回滚：$0 --abort"
  exit 1
fi

ok "同步完成 ✅"
echo "  定制分支: $PATCHES_BRANCH @ $(git rev-parse --short HEAD)"
echo "  备份分支: $BACKUP_BRANCH"
echo
echo "  如需推送到你的 fork："
echo "    git push $ORIGIN_REMOTE $PATCHES_BRANCH --force-with-lease"
echo "  如确认无误，可删除备份："
echo "    git branch -D $BACKUP_BRANCH"
