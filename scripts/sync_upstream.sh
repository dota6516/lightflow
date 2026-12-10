#!/usr/bin/env bash
set -euo pipefail

upstream_remote="${UPSTREAM_REMOTE:-upstream}"
upstream_branch="${UPSTREAM_BRANCH:-main}"
mirror_branch="${MIRROR_BRANCH:-upstream-sync}"
patches_branch="${PATCHES_BRANCH:-local-patches}"
backup_branch="${BACKUP_BRANCH:-pre-sync-backup}"
python="${PYTHON:-python3}"
run_tests="${RUN_TESTS:-1}"
manifest="${DRY_RUN_MANIFEST:-}"

die() {
  printf '%s\n' "$*" >&2
  exit 1
}

mode=sync
for arg in "$@"; do
  case "$arg" in
    --skip-tests) run_tests=0 ;;
    --continue|--abort)
      [[ "$mode" == sync ]] || die "只能指定一种恢复操作"
      mode="${arg#--}"
      ;;
    -h|--help)
      printf '%s\n' '用法：sync_upstream.sh [--skip-tests] [--continue | --abort]'
      exit 0
      ;;
    *) die "未知参数：$arg" ;;
  esac
done

cd "$(git rev-parse --show-toplevel)"
for branch in "$mirror_branch" "$patches_branch" "$backup_branch"; do
  git check-ref-format --branch "$branch" >/dev/null || die "无效的分支名：$branch"
done
[[ "$mirror_branch" != "$patches_branch" && "$backup_branch" != "$patches_branch" &&
   "$backup_branch" != "$mirror_branch" ]] || die "镜像、定制和备份分支必须互不相同"
git check-ref-format "refs/heads/$upstream_branch" || die "无效的上游分支名"

# 日志和恢复标记放在当前工作树对应的 Git 目录下，避免污染工作区。
sync_state="$(git rev-parse --git-path lightflow-sync)"
rebase_merge="$(git rev-parse --git-path rebase-merge)"
rebase_apply="$(git rev-parse --git-path rebase-apply)"

rebase_in_progress() {
  [[ -d "$rebase_merge" || -d "$rebase_apply" ]]
}

require_sync_rebase() {
  local rebase_dir="$rebase_merge"
  [[ -d "$rebase_dir" ]] || rebase_dir="$rebase_apply"
  [[ -f "$sync_state/pending" && -f "$rebase_dir/head-name" &&
     -f "$rebase_dir/orig-head" && -f "$rebase_dir/onto" ]] ||
    die "当前没有可恢复的同步变基"
  local recorded actual
  recorded="$(cat "$sync_state/pending")"
  actual="$(cat "$rebase_dir/head-name" "$rebase_dir/orig-head" "$rebase_dir/onto")"
  [[ "$recorded" == "$actual" && "$(cat "$rebase_dir/head-name")" == "refs/heads/$patches_branch" ]] ||
    die "当前变基与同步记录不匹配"
}

run_logged() {
  "$@" 2>&1 | tee -a "$log_file"
}

run_rebase() {
  if run_logged git -c rebase.autoStash=false -c rebase.updateRefs=false rebase "$@"; then
    rm -f "$sync_state/pending"
    return
  fi
  if rebase_in_progress; then
    printf '%s\n' '变基已暂停。解决冲突并 git add 后执行 make sync-upstream-continue。' \
      '放弃本次变基请执行 make sync-upstream-abort。' >&2
    exit 2
  fi
  rm -f "$sync_state/pending"
  die "变基失败"
}

if [[ "$mode" == sync ]]; then
  for operation in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD sequencer; do
    [[ ! -e "$(git rev-parse --git-path "$operation")" ]] || die "请先结束当前 Git 操作"
  done
  ! rebase_in_progress || die "请先结束当前变基"
  status="$(git status --porcelain)"
  [[ -z "$status" ]] || die "工作区有未提交的改动，请先提交或暂存后重试"
  git remote get-url "$upstream_remote" >/dev/null ||
    die "请先配置远程：git remote add $upstream_remote https://github.com/google/lightflow.git"
else
  require_sync_rebase
fi

log_dir="${LOG_DIR:-$sync_state/logs}"
mkdir -p "$log_dir"
log_file="${LOG_FILE:-}"
if [[ -z "$log_file" ]]; then
  log_file="$(mktemp "$log_dir/sync-upstream-$(date +%Y%m%d-%H%M%S).XXXXXX")"
fi
: >> "$log_file"
printf '同步日志：%s\n' "$log_file"

case "$mode" in
  abort)
    run_logged git rebase --abort
    rm -f "$sync_state/pending"
    printf '已恢复 %s 到变基前的提交。\n' "$patches_branch"
    exit 0
    ;;
  continue)
    run_rebase --continue
    ;;
  sync)
    upstream_ref="refs/remotes/$upstream_remote/$upstream_branch"
    run_logged git fetch -- "$upstream_remote" "refs/heads/$upstream_branch:$upstream_ref"
    upstream_tip="$(git rev-parse --verify "$upstream_ref^{commit}")"
    if git show-ref --verify --quiet "refs/heads/$mirror_branch"; then
      git merge-base --is-ancestor "refs/heads/$mirror_branch" "$upstream_tip" ||
        die "镜像分支无法快进到上游，请检查两边的提交历史"
      git switch "$mirror_branch"
      run_logged git merge --ff-only "$upstream_tip"
    else
      git branch "$mirror_branch" "$upstream_tip"
    fi

    if git show-ref --verify --quiet "refs/heads/$patches_branch"; then
      git switch "$patches_branch"
      patches_tip="$(git rev-parse HEAD)"
      if ! git merge-base --is-ancestor "$upstream_tip" "$patches_tip"; then
        git branch --force "$backup_branch" "$patches_tip"
        mkdir -p "$sync_state"
        printf '%s\n' "refs/heads/$patches_branch" "$patches_tip" "$upstream_tip" > "$sync_state/pending"
        run_rebase --no-fork-point "$upstream_tip"
      fi
    else
      git switch --create "$patches_branch" "$upstream_tip"
    fi
    ;;
esac

failed=0
if [[ "$run_tests" == 1 ]]; then
  if [[ -n "${TEST_CMD:-}" ]]; then
    run_logged bash -c "$TEST_CMD" || failed=1
  else
    run_logged make test || failed=1
  fi
fi
if [[ -n "$manifest" ]]; then
  run_logged "$python" -m lightflow dry_run --lightflow="$manifest" || failed=1
fi
[[ "$failed" == 0 ]] || die "同步已完成，验证失败。请查看日志：$log_file"
printf '同步完成：%s @ %s\n' "$patches_branch" "$(git rev-parse --short HEAD)"
