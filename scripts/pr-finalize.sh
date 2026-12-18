#!/bin/bash
# dcness pr-finalize — PR 머지 + CI 대기 + default worktree 동기화 자동
#
# pr-finalize 호출 = 머지 확정. 이 스크립트는 별도 최종 승인 UI 없이 merge 를 시도한다.
#
# 한 명령으로 머지 절차 끝:
#   1. gh pr checks --watch 로 PR 검사 결과 대기 → 실패·취소면 머지하지 않고 종료
#      (필수 검사 지정 여부와 무관. 검사가 0개인 저장소만 검사 없이 진행)
#   2. gh pr merge --auto --merge --match-head-commit <검사한 head> (머지 또는 auto-merge 예약)
#   3. 머지 완료 대기 (리뷰 필수 등으로 auto-merge 가 예약된 경우의 GitHub 백그라운드 lag)
#   4. git fetch origin <default> + 기본 브랜치 갱신
#      (기본 브랜치 worktree 가 있으면 fast-forward, 없으면 로컬 기본 브랜치 참조만 체크아웃 없이 fast-forward)
#   5. 머지된 작업 worktree + 로컬 작업 브랜치 / stale worktree admin entry 정리
#      (feature worktree 의 .dcness-work/product-journey/ 여정 증거는 삭제 전에 기본 브랜치 worktree,
#       없으면 원래 저장소로 복사)
#
# base ≠ default branch PR은 merge 전에 거부한다. story stack PR은 사용자의 merge
# 승인 뒤 default branch로 리타겟·리베이스한 다음 이 helper를 호출해야 한다.
#
# 사용:
#   pr-finalize.sh                # current branch 의 open PR 자동 검출
#   pr-finalize.sh <PR_NUMBER>    # 명시 PR 번호 (이미 머지된 PR 이면 동기화·정리만 진행)
#   pr-finalize.sh --sweep        # 이전 작업 폴더 정리만 (세션 시작 hook 이 호출, GitHub 조회 없음)
#
# 안전:
#   - 현재/대상 working tree dirty 면 강제 reset/stash 없이 preserved 목록에 이유 출력
#   - 검사 실패·취소·결과 미확인 시 머지 명령에 도달하지 않음 (PR 은 열린 채로 남음) + 에러 코드
#   - 머지 안 됐으면 sync skip + 사용자 안내
#
# 멀티 worktree 호환:
#   - default branch 가 다른 worktree 에 checkout 되어 있으면 그 worktree 를 fast-forward.
#   - default branch worktree 가 없으면 어떤 worktree 도 default 로 전환하지 않는다.
#     로컬 default 브랜치가 있으면 참조만 fast-forward 하고, 분기된 커밋이 있으면 보존한다.
#   - clean linked feature worktree 만 `git worktree remove` 로 정리하고, 반영이 확인된 로컬 작업 브랜치를 지운다.
#     원격 브랜치는 지우지 않는다. 다른 세션이 잠근 worktree 는 보존한다.
#   - 호출한 현재 worktree 는 지우지 않는다. 세션이 원래 저장소로 이동한 뒤 같은 PR 로 다시 실행하면 정리된다.
#
# stdout / stderr 분리:
#   - stdout = 최종 1줄 (PR URL + sync/cleanup summary) — 메인 Claude / 사용자에게 필요한 정보.
#   - stderr = 진행 표시 / WARN / ERROR — 사용자가 보고 싶으면 보면 됨, 메인 컨텍스트엔 안 들어감.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HELPER="$SCRIPT_DIR/dcness-helper"

PR="$1"
BRANCH=""
PR_HEAD_REF=""
MERGE_LOCK_TOKEN=""
MERGE_CLAIM_KEY=""
CURRENT_WORKTREE=""
SYNCED_DEFAULT_PATH=""
SYNCED_DEFAULT_HEAD=""
DEFAULT_SYNC=""
ORIGIN_DEFAULT_HEAD=""
CLEANED_ITEMS=""
PRESERVED_ITEMS=""

json_field() {
  python3 -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1"
}

# merged_head = --match-head-commit 으로 merge 한 PR head. Stop hook 은 이 값이
# 검증·검수 receipt 의 candidate HEAD 와 같을 때만 지워진 worktree 를 merge 완료로 본다.
record_pr_merged() {
  local pr_number="$1"
  local pr_url="$2"
  local merged_head="$3"
  if ! "$HELPER" ledger-event pr_merged --pr "$pr_number" --url "$pr_url" --head "$merged_head" >/dev/null 2>&1; then
    echo "[pr-finalize] WARN: ledger pr_merged 기록 실패 — active dcNess run 밖이면 정상" >&2
  fi
}

append_item() {
  local current="$1"
  local item="$2"
  if [ -z "$current" ]; then
    printf '%s' "$item"
  else
    printf '%s; %s' "$current" "$item"
  fi
}

add_cleaned() {
  CLEANED_ITEMS=$(append_item "$CLEANED_ITEMS" "$1")
}

add_preserved() {
  PRESERVED_ITEMS=$(append_item "$PRESERVED_ITEMS" "$1")
}

format_items() {
  if [ -z "$1" ]; then
    printf 'none'
  else
    printf '%s' "$1"
  fi
}

require_default_base() {
  local resolved_base
  if ! resolved_base=$(gh pr view "$PR" --json baseRefName -q .baseRefName 2>/dev/null); then
    echo "[pr-finalize] ERROR: PR #$PR base branch 조회 실패 — merge 안전 검증 불가" >&2
    return 1
  fi
  if [ -z "$resolved_base" ] || [ "$resolved_base" = "null" ]; then
    echo "[pr-finalize] ERROR: PR #$PR base branch 조회 실패 — 빈 응답, merge 안전 검증 불가" >&2
    return 1
  fi
  BASE_REF="$resolved_base"
  if [ "$BASE_REF" != "$DEFAULT_REF" ]; then
    echo "[pr-finalize] ERROR: base=$BASE_REF ≠ default=$DEFAULT_REF — merge 전에 PR을 ${DEFAULT_REF}으로 리타겟·리베이스할 것" >&2
    return 1
  fi
}

# PR 검사 결과를 pass / fail / pending / none / unknown 중 하나로 출력한다.
# gh pr checks 의 종료 코드는 「검사 0개」와 「검사 실패」를 구분하지 않으므로 bucket 으로 판정한다.
# 알 수 없는 bucket 이나 읽을 수 없는 결과는 unknown 이다 (호출 측이 머지하지 않는다).
check_verdict() {
  local checks_json rollup_len
  checks_json=$(gh pr checks "$PR" --json bucket 2>/dev/null || true)
  if [ -n "$checks_json" ]; then
    printf '%s' "$checks_json" | python3 -c '
import json, sys
try:
    buckets = [check["bucket"] for check in json.load(sys.stdin)]
except (ValueError, TypeError, KeyError):
    print("unknown")
    sys.exit(0)
if not buckets:
    print("none")
elif any(b in ("fail", "cancel") for b in buckets):
    print("fail")
elif any(b == "pending" for b in buckets):
    print("pending")
elif all(b in ("pass", "skipping") for b in buckets):
    print("pass")
else:
    print("unknown")
'
    return 0
  fi
  # 검사가 0개면 gh pr checks 가 목록 대신 오류를 낸다. rollup 개수로 「검사 없음」만 확정한다.
  rollup_len=$(gh pr view "$PR" --json statusCheckRollup -q '.statusCheckRollup|length' 2>/dev/null || true)
  if [ "$rollup_len" = "0" ]; then
    echo none
  else
    echo unknown
  fi
}

canonical_path() {
  (cd "$1" 2>/dev/null && pwd -P) || printf '%s\n' "$1"
}

same_path() {
  [ "$(canonical_path "$1")" = "$(canonical_path "$2")" ]
}

# 미추적 파일을 개별로 센다. 상태 조회에 실패하면 1 이상을 돌려 보존 쪽으로 판정한다.
uncommitted_count() {
  local out
  if ! out=$(git -C "$1" status --porcelain --untracked-files=all 2>/dev/null); then
    echo unknown
    return 0
  fi
  if [ -z "$out" ]; then
    echo 0
  else
    printf '%s\n' "$out" | wc -l | tr -d ' '
  fi
}

worktree_is_clean() {
  [ "$(uncommitted_count "$1")" = "0" ]
}

find_worktree_by_branch() {
  local branch="$1"
  git worktree list --porcelain | awk -v ref="refs/heads/${branch}" '
    $1 == "worktree" { path = substr($0, 10) }
    $1 == "branch" && $2 == ref { print path; exit }
  '
}

is_linked_worktree() {
  local git_dir
  git_dir=$(git -C "$1" rev-parse --git-dir 2>/dev/null || true)
  case "$git_dir" in
    */.git/worktrees/*|*.git/worktrees/*) return 0 ;;
    *) return 1 ;;
  esac
}

sync_default_worktree() {
  local path="$1"
  if ! worktree_is_clean "$path"; then
    add_preserved "$path: dirty default worktree; run git -C '$path' status, then git -C '$path' merge --ff-only origin/$DEFAULT_REF"
    return 1
  fi

  echo "[pr-finalize] default worktree fast-forward: $path" >&2
  if ! git -C "$path" merge --ff-only "origin/$DEFAULT_REF" >&2; then
    add_preserved "$path: non-fast-forward default sync; inspect git -C '$path' status/log before manual resolution"
    return 1
  fi

  SYNCED_DEFAULT_PATH="$path"
  SYNCED_DEFAULT_HEAD=$(git -C "$path" rev-parse HEAD 2>/dev/null || true)
  DEFAULT_SYNC="worktree:$path"
  return 0
}

# 기본 브랜치를 쓰는 worktree 가 없으면 작업 폴더를 기본 브랜치로 바꾸지 않는다.
# 로컬 기본 브랜치 참조만 체크아웃 없이 fast-forward 한다. 그래야 원래 저장소가 나중에
# 기본 브랜치로 전환할 수 있다. 로컬 기본 브랜치가 없으면 만들지 않고, 분기된 커밋은 덮어쓰지 않는다.
sync_default_ref_without_checkout() {
  local ref="refs/heads/$DEFAULT_REF"
  local local_head
  if ! local_head=$(git rev-parse --verify -q "$ref"); then
    DEFAULT_SYNC="skipped (no local $DEFAULT_REF branch)"
    return 0
  fi
  if [ -z "$ORIGIN_DEFAULT_HEAD" ]; then
    add_preserved "$ref: origin/$DEFAULT_REF unresolved; local $DEFAULT_REF not updated"
    return 1
  fi
  if [ "$local_head" != "$ORIGIN_DEFAULT_HEAD" ]; then
    if ! git merge-base --is-ancestor "$local_head" "$ORIGIN_DEFAULT_HEAD"; then
      add_preserved "$ref: local $DEFAULT_REF has commits not on origin/$DEFAULT_REF; not updated (inspect git log origin/$DEFAULT_REF..$DEFAULT_REF)"
      return 1
    fi
    echo "[pr-finalize] $DEFAULT_REF 을 쓰는 worktree 없음 — $ref 만 체크아웃 없이 fast-forward" >&2
    if ! git update-ref -m "pr-finalize: fast-forward to origin/$DEFAULT_REF" "$ref" "$ORIGIN_DEFAULT_HEAD" "$local_head"; then
      add_preserved "$ref: update-ref failed; local $DEFAULT_REF not updated"
      return 1
    fi
  fi
  DEFAULT_SYNC="ref:$ref"
  SYNCED_DEFAULT_HEAD="$ORIGIN_DEFAULT_HEAD"
  return 0
}

# product-acceptance 여정 증거(.dcness-work/product-journey/)는 git 이 추적하지 않아
# worktree remove 가 함께 지운다. 삭제 전에 default worktree 로 복사하고, 같은 경로에
# 내용이 다른 파일이 이미 있으면 덮어쓰지 않고 feature worktree 삭제를 보류한다.
# 내용이 같은 파일은 앞선 실행이 복사한 것이므로 충돌로 보지 않는다.
preserve_journey_evidence() {
  local feature_path="$1"
  local anchor="$2"
  local src="$feature_path/.dcness-work/product-journey"
  local dest="$anchor/.dcness-work/product-journey"
  local conflict

  if [ ! -d "$src" ] || [ -z "$(ls -A "$src")" ]; then
    return 0
  fi
  conflict=$(cd "$src" && find . \( -type f -o -type l \) | while IFS= read -r rel; do
    if { [ -e "$dest/$rel" ] || [ -L "$dest/$rel" ]; } && ! cmp -s "$src/$rel" "$dest/$rel"; then
      printf '%s\n' "${rel#./}"
      break
    fi
  done)
  if [ -n "$conflict" ]; then
    add_preserved "$feature_path: product-journey evidence already exists at $dest/$conflict; feature worktree kept so no evidence is overwritten"
    return 1
  fi
  if ! mkdir -p "$dest" || ! cp -Rp "$src/." "$dest/"; then
    add_preserved "$feature_path: product-journey evidence copy to $dest failed; feature worktree kept"
    return 1
  fi
  add_cleaned "product-journey evidence moved to $dest"
  return 0
}

# 폴더 안에 등록된 다른 worktree 가 있으면 참. 상위 폴더를 지우면 함께 지워진다.
contains_other_worktree() {
  git worktree list --porcelain | awk -v prefix="$1/" '$1 == "worktree" && index(substr($0, 10), prefix) == 1 { found = 1 } END { exit !found }'
}

main_worktree_path() {
  git worktree list --porcelain | awk '$1 == "worktree" { print substr($0, 10); exit }'
}

worktree_lock_reason() {
  local target
  target=$(canonical_path "$1")
  git worktree list --porcelain | while IFS= read -r line; do
    case "$line" in
      "worktree "*) current=$(canonical_path "${line#worktree }") ;;
      locked*)
        if [ "$current" = "$target" ]; then
          reason="${line#locked}"
          printf 'locked%s\n' "$reason"
          break
        fi
        ;;
    esac
  done
}

# 작업 브랜치 끝 커밋이 머지를 확인한 커밋(merged_head)과 같을 때만 로컬 브랜치를 지운다.
# git branch -D 는 다른 worktree 에서 체크아웃·rebase·bisect 중인 브랜치를 거부한다. 원격 브랜치는 건드리지 않는다.
delete_merged_local_branch() {
  local branch="$1"
  local merged_head="$2"
  local tip
  if ! tip=$(git rev-parse --verify -q "refs/heads/$branch"); then
    return 0
  fi
  if [ -n "$(find_worktree_by_branch "$branch")" ]; then
    return 0
  fi
  if [ -n "$merged_head" ] && [ "$tip" = "$merged_head" ]; then
    if git branch -D "$branch" >/dev/null 2>&1; then
      add_cleaned "local branch $branch deleted (merged into $DEFAULT_REF)"
    else
      add_preserved "local branch $branch: git branch -D refused (in use by another worktree?); kept"
    fi
  else
    add_preserved "local branch $branch: tip differs from merged PR head; kept"
  fi
}

cleanup_merged_feature_worktree() {
  local feature_path
  local anchor
  local main_path
  local lock_reason

  if [ "$STATE" != "MERGED" ] || [ "$BRANCH" = "$DEFAULT_REF" ]; then
    return 0
  fi
  feature_path=$(find_worktree_by_branch "$BRANCH")
  if [ -z "$feature_path" ]; then
    delete_merged_local_branch "$BRANCH" "$HEAD_SHA"
    return 0
  fi
  if [ -n "$SYNCED_DEFAULT_PATH" ] && same_path "$feature_path" "$SYNCED_DEFAULT_PATH"; then
    return 0
  fi
  if ! is_linked_worktree "$feature_path"; then
    add_preserved "$feature_path: feature branch is checked out in the main worktree; branch switch is left to you"
    return 0
  fi
  if [ -z "$HEAD_SHA" ] || [ "$(git -C "$feature_path" rev-parse HEAD 2>/dev/null || true)" != "$HEAD_SHA" ]; then
    add_preserved "$feature_path: HEAD differs from merged PR head; kept"
    return 0
  fi
  if contains_other_worktree "$feature_path"; then
    add_preserved "$feature_path: contains another worktree; kept"
    return 0
  fi
  if ! worktree_is_clean "$feature_path"; then
    add_preserved "$feature_path: dirty merged feature worktree ($(uncommitted_count "$feature_path") uncommitted files)"
    return 0
  fi

  # 여정 증거 복사 대상: 기본 브랜치 worktree, 없으면 원래 저장소(main worktree).
  main_path=$(main_worktree_path)
  anchor="$SYNCED_DEFAULT_PATH"
  if [ -z "$anchor" ]; then
    anchor=$(find_worktree_by_branch "$DEFAULT_REF")
  fi
  if [ -z "$anchor" ]; then
    anchor="$main_path"
  fi

  if ! preserve_journey_evidence "$feature_path" "$anchor"; then
    return 0
  fi

  # 호출 세션의 현재 worktree 를 지우면 그 세션의 cwd 가 사라진다.
  # 세션이 원래 저장소로 이동한 뒤 같은 PR 로 다시 실행하면 이 worktree 와 로컬 브랜치를 정리한다.
  if [ -n "$CURRENT_WORKTREE" ] && same_path "$CURRENT_WORKTREE" "$feature_path"; then
    add_preserved "$feature_path: current worktree kept; move the session to $main_path (ExitWorktree remove for an EnterWorktree session), or run: cd '$main_path' && '$SCRIPT_DIR/pr-finalize.sh' $PR"
    return 0
  fi
  lock_reason=$(worktree_lock_reason "$feature_path")
  if [ -n "$lock_reason" ]; then
    add_preserved "$feature_path: $lock_reason; kept (owned by another session; ExitWorktree in that session removes it)"
    return 0
  fi
  if git -C "$anchor" worktree remove "$feature_path" >&2; then
    add_cleaned "$feature_path: removed merged feature worktree"
    delete_merged_local_branch "$BRANCH" "$HEAD_SHA"
  else
    add_preserved "$feature_path: git worktree remove failed"
  fi
}

prune_stale_worktrees() {
  local dry_run
  dry_run=$(git worktree prune --dry-run 2>&1 || true)
  if [ -z "$dry_run" ]; then
    return 0
  fi
  if git worktree prune >&2; then
    add_cleaned "stale worktree admin entries pruned: $(printf '%s' "$dry_run" | tr '\n' ' ')"
  else
    add_preserved "stale worktree admin entries: prune failed: $(printf '%s' "$dry_run" | tr '\n' ' ')"
  fi
}

post_merge_sync_and_cleanup() {
  local default_path

  echo "[pr-finalize] origin/$DEFAULT_REF ref 동기화" >&2
  if ! git fetch origin "$DEFAULT_REF" --quiet; then
    echo "[pr-finalize] ERROR: git fetch origin $DEFAULT_REF 실패 (네트워크 / 권한)" >&2
    exit 1
  fi
  ORIGIN_DEFAULT_HEAD=$(git rev-parse "origin/$DEFAULT_REF" 2>/dev/null || true)

  default_path=$(find_worktree_by_branch "$DEFAULT_REF")
  if [ -n "$default_path" ]; then
    sync_default_worktree "$default_path" || true
  else
    sync_default_ref_without_checkout || true
  fi

  cleanup_merged_feature_worktree
  prune_stale_worktrees
}

emit_final_summary() {
  if [ -z "$ORIGIN_DEFAULT_HEAD" ]; then
    ORIGIN_DEFAULT_HEAD=$(git rev-parse "origin/$DEFAULT_REF" 2>/dev/null || printf 'unknown')
  fi
  if [ -n "$SYNCED_DEFAULT_PATH" ] && [ -z "$SYNCED_DEFAULT_HEAD" ]; then
    SYNCED_DEFAULT_HEAD=$(git -C "$SYNCED_DEFAULT_PATH" rev-parse HEAD 2>/dev/null || true)
  fi
  echo "[pr-finalize] PR #$PR merged · $PR_URL · default_sync=${DEFAULT_SYNC:-not updated} · HEAD=${SYNCED_DEFAULT_HEAD:-none} · origin/$DEFAULT_REF=${ORIGIN_DEFAULT_HEAD:-unknown} · cleaned=$(format_items "$CLEANED_ITEMS") · preserved=$(format_items "$PRESERVED_ITEMS")"
}

# --- 이전 작업 폴더 정리 (--sweep) ---
# 세션 시작 hook 이 호출한다. GitHub 조회 없이 로컬 git 정보만 쓴다.
# 정리 조건 (모두 충족해야 정리):
#   - linked worktree 이고 호출한 현재 폴더가 아님. 기본 브랜치·detached HEAD 는 대상 아님
#   - 브랜치 끝 커밋이 origin/<default> 에 머지 커밋으로 반영됨
#     (origin/<default> 의 조상이면서 first-parent 줄기 위의 커밋이 아님)
#   - 같은 이름의 원격 브랜치가 같은 커밋을 가리킴 (push 하지 않은 새 브랜치 제외)
#   - 읽지 않은 인계 문서(.dcness-work/handoffs/next-session.md)가 없음
#   - 잠금(git worktree lock)이 없음. Claude Code 는 세션이 쓰는 폴더를 잠그므로 잠긴 폴더는 보존
#   - 최근 SWEEP_RECENT_MINUTES 분 안에 활동 흔적(HEAD·index·폴더 변경)이 없음
#   - 폴더 안에 다른 worktree 가 없음
#   - 미커밋 변경이 없음. 있으면 보존하고 위치·파일 수를 한 번만 알림
# 작업 폴더만 지운다. 로컬 브랜치는 지우지 않는다 (브랜치 정리는 PR 마감 경로만).
SWEEP_RECENT_MINUTES=60

append_line() {
  if [ -z "$1" ]; then
    printf '%s' "$2"
  else
    printf '%s\n%s' "$1" "$2"
  fi
}

on_first_parent_line() {
  local tip="$1"
  local head="$2"
  local last
  if [ "$tip" = "$head" ]; then
    return 0
  fi
  last=$(git rev-list --first-parent "$tip..$head" | tail -1)
  [ -n "$last" ] && [ "$(git rev-parse "$last^1" 2>/dev/null)" = "$tip" ]
}

merged_by_merge_commit() {
  git merge-base --is-ancestor "$1" "$2" 2>/dev/null && ! on_first_parent_line "$1" "$2"
}

recently_active() {
  local path="$1"
  local git_dir
  local f
  git_dir=$(git -C "$path" rev-parse --absolute-git-dir 2>/dev/null || true)
  for f in "$path" "$git_dir/HEAD" "$git_dir/index" "$git_dir/logs/HEAD"; do
    if [ -e "$f" ] && [ -n "$(find "$f" -maxdepth 0 -mmin "-$SWEEP_RECENT_MINUTES" 2>/dev/null)" ]; then
      return 0
    fi
  done
  return 1
}

list_worktrees_tsv() {
  git worktree list --porcelain | awk '
    function flush() { if (path != "") printf "%s\t%s\t%s\n", path, branch, lock }
    $1 == "worktree" { flush(); path = substr($0, 10); branch = ""; lock = "" }
    $1 == "branch" { branch = $2; sub(/^refs\/heads\//, "", branch) }
    $1 == "locked" { lock = ($0 == "locked") ? "locked" : substr($0, 8) }
    END { flush() }
  '
}

run_sweep() {
  local origin_head main_path current anchor common_dir notice_file old_notices new_notices examined
  local path branch lock tip count key worktrees tab
  # GitHub 를 조회하지 않으므로 origin/HEAD 로 기본 브랜치를 확인할 수 없으면 아무것도 지우지 않는다.
  DEFAULT_REF=$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || true)
  DEFAULT_REF="${DEFAULT_REF#origin/}"
  if [ -z "$DEFAULT_REF" ]; then
    return 0
  fi
  origin_head=$(git rev-parse --verify -q "origin/$DEFAULT_REF" || true)
  if [ -z "$origin_head" ]; then
    return 0
  fi
  main_path=$(main_worktree_path)
  current=$(git rev-parse --show-toplevel)
  anchor=$(find_worktree_by_branch "$DEFAULT_REF")
  anchor="${anchor:-$main_path}"
  common_dir=$(cd "$(git rev-parse --git-common-dir)" && pwd -P)
  notice_file="$common_dir/dcness-worktree-notices"
  old_notices=$(cat "$notice_file" 2>/dev/null || true)
  new_notices=""
  examined=""
  tab="$(printf '\t')"
  worktrees=$(list_worktrees_tsv)

  while IFS="$(printf '\t')" read -r path branch lock; do
    [ -n "$path" ] || continue
    if same_path "$path" "$main_path" || same_path "$path" "$current"; then
      continue
    fi
    if [ -z "$branch" ] || [ "$branch" = "$DEFAULT_REF" ] || [ ! -d "$path" ]; then
      continue
    fi
    tip=$(git rev-parse --verify -q "refs/heads/$branch" || true)
    if [ -z "$tip" ] || [ "$(git rev-parse --verify -q "refs/remotes/origin/$branch" || true)" != "$tip" ] \
      || ! merged_by_merge_commit "$tip" "$origin_head"; then
      continue
    fi
    if [ -n "$lock" ]; then
      continue
    fi
    if recently_active "$path" || [ -e "$path/.dcness-work/handoffs/next-session.md" ]; then
      continue
    fi
    if contains_other_worktree "$path"; then
      continue
    fi
    examined=$(append_line "$examined" "$path")
    count=$(uncommitted_count "$path")
    if [ "$count" != "0" ]; then
      key="$path$tab$tip$tab$count"
      new_notices=$(append_line "$new_notices" "$key")
      if ! printf '%s\n' "$old_notices" | grep -Fqx "$key"; then
        printf '%s\n' "머지된 작업 폴더에 미커밋 변경이 있어 보존: $path (브랜치 $branch, 파일 ${count}개)"
      fi
      continue
    fi
    if ! preserve_journey_evidence "$path" "$anchor"; then
      continue
    fi
    if git -C "$anchor" worktree remove "$path" >/dev/null 2>&1; then
      printf '%s\n' "머지된 작업 폴더 정리: $path (브랜치 $branch)"
    fi
  done <<EOF
$worktrees
EOF

  # 이번에 검사한 폴더의 기록만 바꾼다. 건너뛴 폴더(현재 폴더·잠금·최근 활동)의 기록은 유지한다.
  while IFS= read -r key; do
    [ -n "$key" ] || continue
    if ! printf '%s\n' "$examined" | grep -Fqx "${key%%"$tab"*}"; then
      new_notices=$(append_line "$new_notices" "$key")
    fi
  done <<EOF
$old_notices
EOF
  if [ -n "$new_notices" ]; then
    printf '%s\n' "$new_notices" > "$notice_file" 2>/dev/null || true
  else
    rm -f "$notice_file"
  fi
}

cleanup_merge_lock() {
  rc=$?
  if [ -n "$MERGE_LOCK_TOKEN" ]; then
    if [ -n "$MERGE_CLAIM_KEY" ]; then
      "$HELPER" merge-lock release \
        --token "$MERGE_LOCK_TOKEN" \
        --claim-key "$MERGE_CLAIM_KEY" \
        --state failed \
        --reason "pr-finalize exit $rc" >/dev/null 2>&1 || true
    else
      "$HELPER" merge-lock release \
        --token "$MERGE_LOCK_TOKEN" \
        --state failed \
        --reason "pr-finalize exit $rc" >/dev/null 2>&1 || true
    fi
  fi
}
trap cleanup_merge_lock EXIT

if [ "$PR" = "--sweep" ]; then
  run_sweep
  exit 0
fi

# PR 번호 자동 검출 — current branch
if [ -z "$PR" ]; then
  BRANCH=$(git rev-parse --abbrev-ref HEAD)
  if [ "$BRANCH" = "main" ]; then
    echo "[pr-finalize] ERROR: current branch = main. PR 번호 인자 박거나 feature branch 에서 호출" >&2
    exit 1
  fi
  PR=$(gh pr list --head "$BRANCH" --json number -q '.[0].number' 2>/dev/null)
  if [ -z "$PR" ] || [ "$PR" = "null" ]; then
    echo "[pr-finalize] ERROR: '$BRANCH' branch 의 open PR 없음. PR 먼저 생성 (gh pr create)" >&2
    exit 1
  fi
  echo "[pr-finalize] current branch '$BRANCH' → PR #$PR 자동 검출" >&2
fi

if [ -z "$BRANCH" ]; then
  PR_HEAD_REF=$(gh pr view "$PR" --json headRefName -q .headRefName 2>/dev/null || true)
  if [ -n "$PR_HEAD_REF" ]; then
    BRANCH="$PR_HEAD_REF"
  else
    BRANCH=$(git rev-parse --abbrev-ref HEAD)
  fi
fi
CURRENT_WORKTREE=$(git rev-parse --show-toplevel)

# default branch merge guard
DEFAULT_REF=$(gh repo view --json defaultBranchRef -q .defaultBranchRef.name 2>/dev/null || true)
if [ -z "$DEFAULT_REF" ]; then
  DEFAULT_REF=main
fi
require_default_base

# 이미 머지된 PR 이면 검사·머지 단계를 건너뛰고 동기화와 정리만 한다.
# 작업 폴더 안에서 마감한 세션이 원래 저장소로 이동한 뒤 같은 PR 로 다시 실행하는 경로다.
if [ "$(gh pr view "$PR" --json state -q .state 2>/dev/null || true)" = "MERGED" ]; then
  echo "[pr-finalize] PR #$PR 은 이미 머지됨 — 동기화와 작업 폴더 정리만 진행" >&2
  STATE=MERGED
  HEAD_SHA=$(gh pr view "$PR" --json headRefOid -q .headRefOid 2>/dev/null || true)
  PR_URL=$(gh pr view "$PR" --json url -q .url 2>/dev/null || true)
  record_pr_merged "$PR" "$PR_URL" "$HEAD_SHA"
  post_merge_sync_and_cleanup
  emit_final_summary
  exit 0
fi

# working tree dirty check
if [ -n "$(git status --porcelain)" ]; then
  echo "[pr-finalize] WARN: working tree dirty — fetch sync 영향은 없지만 다음 작업 시 충돌 위험" >&2
  git status --short >&2
  echo "[pr-finalize] 계속 진행 (dirty worktree 는 sync/cleanup preserved 로 보고) Y/n? " >&2
  read -r reply
  if [ "$reply" != "Y" ] && [ "$reply" != "y" ]; then
    exit 1
  fi
fi

# Peer mode guard (#641): unregistered branches return mode=serial and keep the
# existing finalize path unchanged. Registered peer claims acquire a repo-level
# mutex and check same-story task_index order before any merge attempt.
echo "[pr-finalize] peer merge guard 확인" >&2
MERGE_LOCK_JSON=$("$HELPER" merge-lock acquire --branch "$BRANCH" --pr "$PR") || {
  echo "[pr-finalize] ERROR: peer merge guard 실패" >&2
  printf '%s\n' "$MERGE_LOCK_JSON" >&2
  exit 1
}
MERGE_LOCK_MODE=$(printf '%s\n' "$MERGE_LOCK_JSON" | json_field mode)
if [ "$MERGE_LOCK_MODE" = "peer" ]; then
  MERGE_LOCK_TOKEN=$(printf '%s\n' "$MERGE_LOCK_JSON" | json_field token)
  MERGE_CLAIM_KEY=$(printf '%s\n' "$MERGE_LOCK_JSON" | json_field claim_key)
  echo "[pr-finalize] peer merge lock 획득 — claim $MERGE_CLAIM_KEY" >&2
  echo "[pr-finalize] lock 이후 base/PR 상태 재확인" >&2
  git fetch origin "$DEFAULT_REF" --quiet
  if ! gh pr update-branch "$PR" >&2; then
    echo "[pr-finalize] WARN: gh pr update-branch 실패 또는 불필요 — merge/check 단계에서 재검증" >&2
  fi
  if ! gh pr checks "$PR" >&2; then
    # 체크가 0개여도 같은 비정상 종료가 나므로 clean 아님으로 단정하지 않는다.
    echo "[pr-finalize] WARN: 현재 CI 상태가 clean 이 아니거나 보고된 체크가 없음 — --watch 단계에서 최종 판정" >&2
  fi
fi

# 검사한 commit 과 머지하는 commit 이 같아야 하므로 head 를 고정한다.
# 검사 대기 중 새 commit 이 push 되면 --match-head-commit 이 머지를 거부한다.
HEAD_SHA=$(gh pr view "$PR" --json headRefOid -q .headRefOid 2>/dev/null || true)
if [ -z "$HEAD_SHA" ] || [ "$HEAD_SHA" = "null" ]; then
  echo "[pr-finalize] ERROR: PR #$PR head commit 조회 실패 — 검사한 commit 을 특정할 수 없어 머지하지 않았습니다" >&2
  exit 1
fi

# Step 1: 머지 전에 PR 검사 결과 확인
# 기본 브랜치에 필수 검사가 지정되지 않은 저장소는 auto-merge 가 검사를 기다리지 않고
# 즉시 머지한다. 그래서 필수 검사 지정 여부와 관계없이 여기서 검사 결과를 먼저 판정한다.
# push 직후에는 검사가 아직 등록되지 않았을 수 있으므로 「검사 없음」과 「진행 중」은
# 짧게 재확인한 뒤 확정한다.
CHECK_RECHECKS=0
while :; do
  echo "[pr-finalize] PR #$PR 검사 결과 대기 (gh pr checks --watch)" >&2
  gh pr checks "$PR" --watch >&2 || true
  CHECK_VERDICT=$(check_verdict)
  case "$CHECK_VERDICT" in
    pass)
      echo "[pr-finalize] 모든 검사 통과 — 머지 진행" >&2
      break
      ;;
    none|pending)
      if [ "$CHECK_RECHECKS" -ge 3 ]; then
        if [ "$CHECK_VERDICT" = "none" ]; then
          echo "[pr-finalize] 보고된 검사 없음 — 기다릴 검사가 없어 머지 진행" >&2
          break
        fi
        echo "[pr-finalize] ERROR: 검사가 끝나지 않았습니다 — 머지하지 않았습니다. PR #$PR 은 열린 상태로 남습니다" >&2
        exit 1
      fi
      CHECK_RECHECKS=$((CHECK_RECHECKS + 1))
      echo "[pr-finalize] 검사가 아직 없거나 진행 중 — 5초 뒤 재확인 ($CHECK_RECHECKS/3)" >&2
      sleep 5
      ;;
    fail)
      echo "[pr-finalize] ERROR: CI FAIL — 실패하거나 취소된 검사가 있어 머지하지 않았습니다. PR #$PR 은 열린 상태로 남습니다" >&2
      exit 1
      ;;
    *)
      echo "[pr-finalize] ERROR: 검사 결과를 확인하지 못해 머지하지 않았습니다. 직접 확인: gh pr checks $PR" >&2
      exit 1
      ;;
  esac
done

# 승인 대기·dirty 확인·peer lock·검사 대기 사이에 PR base가 바뀌었을 수 있다.
# base 변경은 head commit 을 바꾸지 않아 --match-head-commit 으로 막히지 않으므로
# merge 명령 직전에 다시 fail-closed 검증한다.
echo "[pr-finalize] merge 직전 default branch base 재확인" >&2
require_default_base

# Step 2: 머지 (또는 리뷰 필수 등 남은 조건을 위한 auto-merge 예약)
# 기다릴 조건이 없으면 GitHub 가 auto-merge 예약(enablePullRequestAutoMerge)을 거부한다.
# 거부 메시지는 두 가지가 관측됐고, 둘 다 예약 없이 바로 머지할 수 있다는 뜻이다:
#   - "Pull request is in clean status" — PR 이 이미 검사 통과 + mergeable
#   - "Protected branch rules not configured for this branch" — base 에 보호 규칙 없음
# 이 두 경우만 검사한 head 로 즉시 머지 fallback 한다.
# 저장소 설정에서 auto-merge 가 꺼져 있으면 "Auto merge is not allowed for this repository"
# 로 거부된다. 이때는 PR 의 현재 머지 가능 상태를 확인해, 머지 가능할 때만 즉시 머지하고
# 충돌·리뷰 필요·검사 미통과 등은 원인을 구분해 알린 뒤 머지하지 않는다.
# 그 밖의 거부는 머지하지 않는다.
immediate_merge() {
  gh pr merge "$PR" --merge --match-head-commit "$HEAD_SHA" >&2 || {
    echo "[pr-finalize] ERROR: 즉시 머지 fallback 실패" >&2
    exit 1
  }
}

merge_when_auto_merge_not_allowed() {
  local state mergeable merge_state review
  state=$(gh pr view "$PR" --json mergeable,mergeStateStatus,reviewDecision \
    -q '"\(.mergeable) \(.mergeStateStatus) \(.reviewDecision // "NONE")"' 2>/dev/null || true)
  read -r mergeable merge_state review <<EOF
$state
EOF
  local reason=""
  if [ "$mergeable" = "CONFLICTING" ] || [ "$merge_state" = "DIRTY" ]; then
    reason="base 브랜치와 충돌합니다. 충돌을 해소한 뒤 다시 실행하세요"
  elif [ "$review" = "REVIEW_REQUIRED" ] || [ "$review" = "CHANGES_REQUESTED" ]; then
    reason="리뷰 승인이 필요합니다 (reviewDecision=$review)"
  elif [ "$merge_state" = "UNSTABLE" ]; then
    reason="통과하지 않은 검사가 있습니다 (mergeStateStatus=UNSTABLE)"
  elif [ "$merge_state" = "BEHIND" ]; then
    reason="base 브랜치보다 뒤처져 있습니다. base 를 반영한 뒤 다시 실행하세요"
  elif [ "$merge_state" = "BLOCKED" ]; then
    reason="필수 리뷰·검사 등 브랜치 보호 조건을 충족하지 않았습니다 (mergeStateStatus=BLOCKED)"
  elif [ "$merge_state" = "DRAFT" ]; then
    reason="초안(draft) PR 입니다"
  elif [ "$mergeable" != "MERGEABLE" ] || { [ "$merge_state" != "CLEAN" ] && [ "$merge_state" != "HAS_HOOKS" ]; }; then
    reason="머지 가능 상태를 확인하지 못했습니다 (mergeable=${mergeable:-?} mergeStateStatus=${merge_state:-?}). 잠시 뒤 다시 실행하세요"
  fi
  if [ -n "$reason" ]; then
    echo "[pr-finalize] ERROR: 저장소가 auto-merge 를 허용하지 않고, PR #$PR 은 지금 머지할 수 없습니다 — $reason. 머지하지 않았습니다" >&2
    exit 1
  fi
  echo "[pr-finalize] 저장소가 auto-merge 를 허용하지 않음 — PR 이 머지 가능 상태라 즉시 머지" >&2
  immediate_merge
}

echo "[pr-finalize] PR #$PR — 검사한 head ${HEAD_SHA} 로 머지 (auto-merge 토글 ON)" >&2
MERGE_ERR=$(gh pr merge "$PR" --auto --merge --match-head-commit "$HEAD_SHA" 2>&1 >/dev/null) || {
  if echo "$MERGE_ERR" | grep -q -e "clean status" -e "Protected branch rules not configured"; then
    echo "[pr-finalize] auto-merge 예약 불필요 ($MERGE_ERR) — 즉시 머지 fallback" >&2
    immediate_merge
  elif echo "$MERGE_ERR" | grep -q "Auto merge is not allowed"; then
    merge_when_auto_merge_not_allowed
  else
    echo "[pr-finalize] ERROR: auto-merge 토글 실패: $MERGE_ERR" >&2
    exit 1
  fi
}

# Step 3: 머지 완료 대기 (auto-merge 예약 시 GitHub 백그라운드)
echo "[pr-finalize] 머지 완료 대기" >&2
STATE=""
for i in 1 2 3 4 5 6 7 8; do
  STATE=$(gh pr view "$PR" --json state -q .state 2>/dev/null)
  if [ "$STATE" = "MERGED" ]; then
    break
  fi
  sleep 3
done

if [ "$STATE" != "MERGED" ]; then
  echo "[pr-finalize] WARN: PR #$PR 머지 안 됐음 (state=$STATE). branch protection 미충족 또는 review 필요 가능. 수동 확인:" >&2
  echo "  gh pr view $PR" >&2
  exit 1
fi

# Step 4: post-merge ledger 기록
PR_URL=$(gh pr view "$PR" --json url -q .url 2>/dev/null)
record_pr_merged "$PR" "$PR_URL" "$HEAD_SHA"

if [ -n "$MERGE_LOCK_TOKEN" ]; then
  "$HELPER" merge-lock complete \
    --token "$MERGE_LOCK_TOKEN" \
    --claim-key "$MERGE_CLAIM_KEY" \
    --pr "$PR" \
    --url "$PR_URL" >/dev/null
  MERGE_LOCK_TOKEN=""
  MERGE_CLAIM_KEY=""
fi

post_merge_sync_and_cleanup
emit_final_summary
