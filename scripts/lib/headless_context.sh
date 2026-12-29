# Shared helpers for dcNess headless Bash wrappers.

dcness_resolve_headless_context() {
  local prefix="$1"
  local project_root="$2"
  local script_dir="$3"
  local context=""
  local err_file=""
  local rc=0

  DCNESS_HEADLESS_CONTEXT_DEGRADED=0
  DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC=""
  RESOLVED_SID=""
  RESOLVED_RID=""
  CANONICAL_RUN_DIR=""

  err_file="$(mktemp "${TMPDIR:-/tmp}/dcness-headless-context.XXXXXX")"
  context="$(
    PYTHONPATH="$script_dir/.." python3 -c '
import sys
from harness.session_state import (
    auto_detect_run_id,
    auto_detect_session_id,
    diagnose_sid_rid_resolution,
    open_run_candidates,
)

sid = auto_detect_session_id()
rid = auto_detect_run_id()
if not sid or not rid:
    print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
    # 3 = run id is missing although this session has open runs.
    sys.exit(3 if sid and open_run_candidates(session_id=sid) else 1)
print(f"{sid}\t{rid}")
' 2>"$err_file"
  )"
  rc=$?
  DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC="$(cat "$err_file" 2>/dev/null || true)"
  rm -f "$err_file"

  if [ "$rc" -eq 0 ]; then
    if [ -n "$DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC" ]; then
      printf '%s\n' "$DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC" >&2
    fi
    IFS="$(printf '\t')" read -r RESOLVED_SID RESOLVED_RID <<EOF
$context
EOF
    export DCNESS_SESSION_ID="$RESOLVED_SID"
    export DCNESS_RUN_ID="$RESOLVED_RID"
    CANONICAL_RUN_DIR="$(
      PYTHONPATH="$script_dir/.." python3 - "$RESOLVED_SID" "$RESOLVED_RID" "$prefix" <<'PY'
import sys
from harness.session_state import run_dir

sid, rid, wrapper = sys.argv[1:]
# A direct call or a resumed worker can skip begin-step.
if wrapper.endswith(("-worker", "-implementation-chain")):
    from harness.session_state import _slot_for_run, worker_scope_error
    slot = _slot_for_run(sid, rid)
    error = worker_scope_error(slot, slot.get("current_step"))
    if error:
        sys.exit(error)
print(run_dir(sid, rid))
PY
    )" || exit 1
    RAW_LOG_DIR="$CANONICAL_RUN_DIR/headless-logs"
  elif [ "$rc" -eq 3 ] && [[ "$prefix" == *-validator ]]; then
    echo "[$prefix] STOPPED: DCNESS_RUN_ID is missing but this session has open runs. The review was not started and no model was called." >&2
    printf '%s\n' "$DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC" >&2
    echo "[$prefix] If this review belongs to none of them, close the runs you no longer use with end-run, then re-run." >&2
    exit 1
  else
    DCNESS_HEADLESS_CONTEXT_DEGRADED=1
    unset DCNESS_SESSION_ID
    unset DCNESS_RUN_ID
    DCNESS_SESSION_ID=""
    DCNESS_RUN_ID=""
    CANONICAL_RUN_DIR=""
    RAW_LOG_DIR="$project_root/.dcness-work/headless-logs/unattributed"
    echo "[$prefix] WARN: sid/rid unresolved; continuing degraded/unattributed. fallback log dir: $RAW_LOG_DIR" >&2
    if [ -n "$DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC" ]; then
      printf '%s\n' "$DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC" >&2
    fi
  fi

  export DCNESS_HEADLESS_CONTEXT_DEGRADED
  export CANONICAL_RUN_DIR
  mkdir -p "$RAW_LOG_DIR"
}

dcness_write_headless_context_header() {
  local prefix="$1"
  local raw_log="$2"

  if [ "${DCNESS_HEADLESS_CONTEXT_DEGRADED:-0}" = "1" ]; then
    {
      echo "[$prefix] WARN: UNATTRIBUTED degraded execution."
      echo "[$prefix] sid/rid unresolved; provider launch continued without run attribution."
      echo "[$prefix] fallback raw log directory: $RAW_LOG_DIR"
      if [ -n "${DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC:-}" ]; then
        echo
        echo "----- SID/RID RESOLUTION DIAGNOSTIC -----"
        printf '%s\n' "$DCNESS_HEADLESS_CONTEXT_DIAGNOSTIC"
      fi
      echo
    } >> "$raw_log"
  fi
}

# 로컬 설정 파일의 비밀값을 저장할 로그와 보고에서 지운다. 실패해도 provider 결과는 유지한다.
# 호출 전 SCRIPT_DIR·PROJECT_ROOT 가 있어야 한다.
dcness_redact_secrets() {
  PYTHONPATH="$SCRIPT_DIR/..${PYTHONPATH:+:$PYTHONPATH}" \
    python3 -m harness.secret_redaction --project-root "$PROJECT_ROOT" "$@" >&2 \
    || echo "[dcness] WARN: secret values may remain in: $*" >&2
}

dcness_append_final_prose_to_raw_log() {
  local label="$1"
  local prose_file="$2"
  local raw_log="$3"

  {
    echo
    echo "----- $label / FINAL PROSE -----"
    cat "$prose_file" 2>/dev/null || true
  } >> "$raw_log"
}

# Claude Agent 경로는 begin-step 또는 SubagentStart 훅이 step 시작을 기록한다. headless
# validator 경로에는 그 훅이 없으므로 wrapper 가 같은 시작 기록을 남긴다. 시작 기록이 없는
# 완료 기록은 마감 판정이 증거로 인정하지 않는다. 호출자가 같은 agent/mode 로 이미
# begin-step 을 열었으면 같은 검토 대상일 때만 이어 쓴다. 앞선 wrapper 가 쓰다가 끝내지 못하고
# 종료된 step 은 이어 쓰지 않고 중단으로 닫아, 소요 시간이 새 시작부터 계산되게 한다.
# 호출 전 SCRIPT_DIR·HELPER·AGENT·MODE 와 dcness_resolve_headless_context 결과가 있어야 한다.
dcness_ensure_validator_step() {
  local state=""

  [ "${DCNESS_HEADLESS_CONTEXT_DEGRADED:-0}" = "1" ] && return 0
  state="$(
    PYTHONPATH="$SCRIPT_DIR/..${PYTHONPATH:+:$PYTHONPATH}" \
      python3 - "$RESOLVED_SID" "$RESOLVED_RID" "$AGENT" "$MODE" <<'PY'
import os
import sys
from harness.ledger import candidate_identity
from harness.session_state import _slot_for_run, transition

sid, rid, agent, mode = sys.argv[1:5]


def owner_state(owner):
    """이 step 을 함께 쓰는 wrapper: 없음 / 하나라도 살아 있으면 live / 모두 끝났으면 dead."""
    kind, _, pids = owner.partition(":")
    if kind != "headless":
        return ""
    for pid in pids.split(","):
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            continue
        except (OSError, ValueError):
            pass
        return "live"
    return "dead"


while True:
    step = _slot_for_run(sid, rid).get("current_step") or {}
    if step.get("agent") != agent or (step.get("mode") or "") != mode:
        break
    if agent == "impl-validator" or step.get("candidate_head"):
        current = candidate_identity(".")
        if not current and step.get("candidate_head"):
            sys.exit("검토할 커밋을 확인하지 못했습니다.")
        if any(step.get(k) != v for k, v in current.items()):
            transition(sid, "step_aborted", run_id=rid, agent=agent, mode=mode or None,
                       strict_identity=True, category="candidate_changed")
            break
    owner = str(step.get("lifecycle_owner") or "")
    if owner_state(owner) != "dead":
        print("active")
        break
    # 동시에 다시 시작한 다른 wrapper 가 먼저 닫고 새로 열었으면 그 step 을 다시 판단한다.
    transition(sid, "step_aborted", run_id=rid, agent=agent, mode=mode or None,
               category="interrupted", expected_owner=owner)
PY
  )" || return $?
  if [ "$state" != "active" ]; then
    if [ -n "$MODE" ]; then
      "$HELPER" begin-step "$AGENT" "$MODE" >/dev/null || return $?
    else
      "$HELPER" begin-step "$AGENT" >/dev/null || return $?
    fi
  fi
  # 등록했으면 end-step 이 이 wrapper 의 step 인지 확인할 수 있게 넘긴다.
  if PYTHONPATH="$SCRIPT_DIR/..${PYTHONPATH:+:$PYTHONPATH}" python3 -c '
import sys
from harness.session_state import transition
sid, rid, agent, mode, pid = sys.argv[1:6]
transition(sid, "step_identity_bound", run_id=rid, agent=agent, mode=mode or None,
           lifecycle_owner="headless:" + pid)
' "$RESOLVED_SID" "$RESOLVED_RID" "$AGENT" "$MODE" "$$" 2>/dev/null; then
    export DCNESS_STEP_OWNER="headless:$$"
  fi
}

# macOS 에서 wrapper 가 사는 동안 유휴 절전을 막는다. 명령이 없는 환경에서는 아무 일도 하지 않는다.
dcness_keep_awake() {
  command -v caffeinate >/dev/null 2>&1 || return 0
  caffeinate -i -w "$$" </dev/null >/dev/null 2>&1 &
}

# 이 작업 폴더에서 이어진 직전 impl-validator receipt 를 재리뷰 prompt 입력으로 출력한다. 없으면 출력 없음.
dcness_previous_receipt_note() {
  [ "${DCNESS_HEADLESS_CONTEXT_DEGRADED:-0}" = "1" ] && return 0
  PYTHONPATH="$SCRIPT_DIR/..${PYTHONPATH:+:$PYTHONPATH}" python3 -c '
import sys
from harness.ledger import previous_receipt_note
note = previous_receipt_note(*sys.argv[1:3])
if note:
    print(note + "\n")
' "$AGENT" "$PROJECT_ROOT" 2>/dev/null || :
}

# Print one hash of the workspace: git status lines, HEAD, staged content,
# unstaged tracked content and, with scope "untracked", untracked files
# (content for regular files, link target for symlinks). git status marks stay
# the same when a provider edits a file that was already modified, staged or
# untracked, so callers compare this hash. Scope "tracked" leaves untracked
# files out. Harness-owned records are excluded. Returns non-zero when any git
# read fails; callers must not treat that as "no change".
# Compared as the parent git sees it: line-ending conversion and clean filters
# apply, a submodule counts by its commit and dirty mark, and an untracked
# nested repository counts as one entry.
dcness_workspace_fingerprint() (
  set -o pipefail
  root="$1"
  scope="${2:-tracked}"
  excludes=(
    ":(exclude).claude/harness-state"
    ":(exclude).dcness-work/headless-logs"
    ":(exclude).dcness-work/provider-failure-cache"
    ":(exclude).dcness-work/story-run*"
  )
  untracked_mode=no
  [ "$scope" != "untracked" ] || untracked_mode=all
  status="$(git --no-optional-locks -C "$root" status --porcelain=v1 \
    --untracked-files="$untracked_mode" -- . "${excludes[@]}" | git hash-object --stdin)" || exit 1
  if ! head="$(git -C "$root" rev-parse -q --verify HEAD)"; then
    # Only a branch ref that does not exist yet (no first commit) is "unborn";
    # any other failure is a read failure.
    ref="$(git -C "$root" symbolic-ref -q HEAD)" || exit 1
    existing="$(git -C "$root" for-each-ref --format='%(refname)' "$ref")" || exit 1
    [ -z "$existing" ] || exit 1
    head="unborn"
  fi
  staged="$(git -C "$root" diff --cached --binary --no-ext-diff --no-textconv \
    -- . "${excludes[@]}" | git hash-object --stdin)" || exit 1
  unstaged="$(git -C "$root" diff --binary --no-ext-diff --no-textconv \
    -- . "${excludes[@]}" | git hash-object --stdin)" || exit 1
  untracked=""
  if [ "$scope" = "untracked" ]; then
    untracked="$(git -C "$root" ls-files -z --others --exclude-standard -- . "${excludes[@]}" \
      | _dcness_hash_files "$root")" || exit 1
  fi
  printf '%s %s %s %s %s\n' "$status" "$head" "$staged" "$unstaged" "$untracked"
)

# Hash the NUL-separated untracked paths on stdin as they are on disk: bytes
# for regular files, the link target for symlinks (never followed), and a
# marker for a missing path or another file type.
_dcness_hash_files() {
  python3 -c '
import hashlib
import os
import stat
import sys

root = os.fsencode(sys.argv[1])
digest = hashlib.sha256()
for rel in sorted({p for p in sys.stdin.buffer.read().split(b"\0") if p}):
    path = os.path.join(root, rel)
    digest.update(rel + b"\0")
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        digest.update(b"missing\0")
        continue
    if stat.S_ISLNK(mode):
        digest.update(b"link\0" + os.readlink(path) + b"\0")
    elif stat.S_ISREG(mode):
        digest.update(b"file\0")
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        digest.update(b"\0")
    else:
        digest.update(b"other\0")
print(digest.hexdigest())
' "$1"
}

# True when the workspace differs from a fingerprint taken earlier, or when
# either fingerprint could not be read.
dcness_workspace_fingerprint_changed() {
  local before="$1"
  local after="$2"
  [ -z "$before" ] || [ -z "$after" ] || [ "$before" != "$after" ]
}

# Validator workspace status, read once per check. "??" lines (untracked files)
# are reported to the main session; every other line is compared and blocks.
# Returns non-zero when git status fails, so the caller can block.
dcness_validator_git_status() {
  local status=""
  status="$(git -C "$1" status --porcelain=v1 -uall 2>/dev/null)" || return 1
  printf '%s\n' "$status" \
    | sed '/^.. \.claude\/harness-state\//d' \
    | sed '/^.. \.dcness-work\/headless-logs\//d'
}

dcness_validator_blocking_lines() {
  printf '%s\n' "$1" | sed '/^?? /d'
}

# Print untracked files that appeared or disappeared during a validator run.
# Build tools run by validation commands can create files without the
# validator writing them, so the main session judges each file.
dcness_report_validator_untracked_change() {
  local label="$1"
  local before=""
  local after=""
  local raw_log="$4"
  local added=""
  local removed=""

  before="$(printf '%s\n' "$2" | sed -n 's/^?? //p' | LC_ALL=C sort)"
  after="$(printf '%s\n' "$3" | sed -n 's/^?? //p' | LC_ALL=C sort)"

  added="$(LC_ALL=C comm -13 <(printf '%s\n' "$before") <(printf '%s\n' "$after") | sed '/^$/d')"
  removed="$(LC_ALL=C comm -23 <(printf '%s\n' "$before") <(printf '%s\n' "$after") | sed '/^$/d')"
  [ -n "$added$removed" ] || return 0
  {
    if [ -n "$added" ]; then
      echo "[$label] UNTRACKED_REMAINING: untracked files appeared during the validator run (tracked files unchanged)."
      printf '%s\n' "$added"
    fi
    if [ -n "$removed" ]; then
      echo "[$label] UNTRACKED_REMOVED: untracked files present before the validator run are gone."
      printf '%s\n' "$removed"
    fi
    echo "[$label] Before using this validator result, judge each file: build tool output from validation commands can stay (report files and grounds, suggest .gitignore to the user); a file the validator wrote or removed, or a file that changes what was validated, breaks the read-only contract and goes to the user."
  } | tee -a "$raw_log" >&2
}

# Tell the implementation worker the limits applied to this attempt.
dcness_worker_time_info() {
  python3 - "$1" "$2" <<'PY'
import sys
from datetime import datetime, timedelta

total, idle = int(sys.argv[1]), int(sys.argv[2])
start = datetime.now().astimezone()
end = start + timedelta(seconds=total)
print(f"attempt started at: {start:%Y-%m-%dT%H:%M:%S%z}")
print(f"attempt ends at: {end:%Y-%m-%dT%H:%M:%S%z}")
print(f"attempt time limit: {total} seconds")
print(f"no-progress limit (no output or git status change): {idle} seconds")
print(
    "Use the system clock if you need the remaining time. "
    "Verify thoroughly without skipping required checks to save time, "
    "and finish once the completion criteria are met."
)
PY
}

# Read the shared deterministic conclusion contract.
dcness_prose_conclusion_enum() {
  local script_dir="$1"
  local prose_file="$2"

  PYTHONPATH="$script_dir/..${PYTHONPATH:+:$PYTHONPATH}" \
    python3 - "$prose_file" "${3:-}" <<'PY'
import sys
from pathlib import Path

from harness.report_conclusion import parse_report

result = parse_report(Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace"),
                      agent=sys.argv[2] or None)
if result.error:
    print(result.error, file=sys.stderr)
    sys.exit(1)
print(result.conclusion)
PY
}

# Report contract failures are agent output errors, not provider infrastructure failures.
dcness_validate_report_conclusion() {
  dcness_prose_conclusion_enum "$1" "$2" "$3" > /dev/null || return 76
}

# Hand the worker's own conclusion enum back to the caller that forked it. The
# implementation chain reads this instead of trusting the wrapper exit code
# alone, so a worker that stops at a non-PASS conclusion is not reported as a
# completed implementation. Empty output means "could not be read".
dcness_export_stage_conclusion() {
  local script_dir="$1"
  local prose_file="$2"

  [ -n "${DCNESS_STAGE_CONCLUSION_FILE:-}" ] || return 0
  dcness_prose_conclusion_enum "$script_dir" "$prose_file" \
    > "$DCNESS_STAGE_CONCLUSION_FILE" 2>/dev/null || :
  return 0
}

dcness_record_end_step() {
  local prefix="$1"
  local provider="$2"
  local helper="$3"
  local agent="$4"
  local mode="$5"
  local prose_file="$6"
  local raw_log="$7"
  local rc=0

  dcness_validate_report_conclusion "$SCRIPT_DIR" "$prose_file" "$agent" || return 76

  if [ -n "$mode" ]; then
    "$helper" end-step "$agent" "$mode" --provider "$provider" --prose-file "$prose_file"
    rc=$?
  else
    "$helper" end-step "$agent" --provider "$provider" --prose-file "$prose_file"
    rc=$?
  fi

  [ "$rc" -ne 0 ] || return 0

  # A recording failure must not suppress the findings.
  PYTHONPATH="$SCRIPT_DIR/..${PYTHONPATH:+:$PYTHONPATH}" \
    python3 - "$prose_file" "$agent" "$provider" >&2 <<'PY'
import sys
from pathlib import Path

from harness.report_conclusion import parse_report

prose = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
if parse_report(prose, agent=sys.argv[2]).needs_full_review(sys.argv[2], sys.argv[3]):
    print(prose)
PY

  if [ "${DCNESS_HEADLESS_CONTEXT_DEGRADED:-0}" = "1" ]; then
    echo "[$prefix] WARN: end-step recording skipped in degraded context (exit $rc); provider result is preserved. raw log: $raw_log" >&2
    {
      echo
      echo "[$prefix] WARN: end-step recording skipped in degraded context (exit $rc)."
      echo "[$prefix] Provider result was preserved; this run is UNATTRIBUTED."
    } >> "$raw_log"
    return 0
  fi

  echo "[$prefix] NOT RECORDED: end-step failed (exit $rc). raw log: $raw_log" >&2
  return "$rc"
}

# 메인이 validator 출력 끝만 보고도 알아채도록, run 에 기록되지 않은 결과면 그 사실과
# 재실행 형태를 마지막에 둔다. 열린 run 후보가 있으면 바로 위 end-step 진단에 있다.
# run 은 메인이 대화 맥락(begin-run·chain 출력의 run id)으로 고른다.
dcness_report_unrecorded_validator_result() {
  local prefix="$1"

  [ "${DCNESS_HEADLESS_CONTEXT_DEGRADED:-0}" = "1" ] || return 0
  echo "[$prefix] NOT RECORDED: this result was not recorded in any run, so it is not close evidence. Open run candidates, if any, are listed above." >&2
  echo "[$prefix] To record it, re-run with the session id and run id from the same begin-run or chain output (or the same candidate line): DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid> <same command>" >&2
}

dcness_worker_boundary() {
  GUARD_BASE_HEAD="$GUARD_BASE_HEAD" PYTHONPATH="$SCRIPT_DIR/.." python3 - "$AGENT" "$PROJECT_ROOT" <<'PY'
import json
import os
import subprocess
import sys
from pathlib import Path

from harness.agent_boundary import check_write_allowed, takes_effect_without_commit
from harness.session_state import impl_scope_paths_for_run

agent = sys.argv[1]
root = Path(sys.argv[2])
guard_base_head = os.environ.get("GUARD_BASE_HEAD", "").strip()
sid = os.environ.get("DCNESS_SESSION_ID", "")
rid = os.environ.get("DCNESS_RUN_ID", "")
task_scope_paths = (
    impl_scope_paths_for_run(sid, rid)
    if sid and rid
    else ()
)


def git_paths(*args):
    proc = subprocess.run(
        ["git", "-C", str(root), *args, "-z"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if proc.returncode != 0:
        if os.environ.get("DCNESS_BOUNDARY_RECHECK"):
            sys.exit("Cannot verify the preserved changes; boundary remains blocked.")
        return set()
    return {
        item.decode("utf-8", "surrogateescape")
        for item in proc.stdout.split(b"\0")
        if item
    }


paths = set()
paths |= git_paths("diff", "--no-renames", "--name-only", "--diff-filter=ACMRTD")
paths |= git_paths("diff", "--no-renames", "--cached", "--name-only", "--diff-filter=ACMRTD")
if guard_base_head:
    paths |= git_paths("diff", "--no-renames", "--name-only", "--diff-filter=ACMRTD", f"{guard_base_head}..HEAD")
else:
    # An unborn starting HEAD means every indexed file is new, even after a retry.
    paths |= git_paths("ls-files", "--cached")
    if subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], stdout=subprocess.DEVNULL).returncode == 0:
        paths |= git_paths("ls-tree", "-r", "--name-only", "HEAD")
if sid and rid and os.environ.get("DCNESS_START_PLAN"):
    from harness.session_state import worker_plan_snapshot

    repair = bool(os.environ.get("DCNESS_BOUNDARY_RECHECK"))
    plan, stamp = worker_plan_snapshot(sid, rid, git_state=repair)
    expected = os.environ["DCNESS_REPAIR_PLAN" if repair else "DCNESS_START_PLAN"]
    if plan and (not stamp or stamp != expected):
        print("BLOCK\t" + json.dumps(f"{plan}: worker cannot change its plan", ensure_ascii=False)[1:-1])
    elif plan and repair:
        paths.discard(plan)
# Untracked, unstaged, uncommitted files never enter the project history, and
# build tools (compiler daemons, caches) create them without the worker. Only
# untracked files that take effect without a commit (outside the project root
# or INFRA) stay a hard block; the rest go to the main session for judgment.
untracked = git_paths("ls-files", "--others", "--exclude-standard") - paths
paths |= untracked

# Every record starts with its kind, so a file name cannot change the verdict.
for path in sorted(paths):
    if path.startswith(".claude/harness-state/"):
        continue
    if path.startswith(".dcness-work/headless-logs/"):
        continue
    if path.startswith(".dcness-work/provider-failure-cache/"):
        continue
    if path.startswith(".dcness-work/story-run"):
        continue
    reason = check_write_allowed(
        agent,
        path,
        cwd=root,
        task_scope_paths=task_scope_paths,
    )
    if not reason:
        continue
    detail = json.dumps(f"{path}: {reason}", ensure_ascii=False)[1:-1]
    if path in untracked and not takes_effect_without_commit(path, cwd=root):
        print(f"DEFER\t{detail}")
        continue
    print(f"BLOCK\t{detail}")
PY
}
