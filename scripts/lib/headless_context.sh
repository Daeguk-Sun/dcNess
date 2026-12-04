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
)

sid = auto_detect_session_id()
rid = auto_detect_run_id()
if not sid or not rid:
    print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
    sys.exit(1)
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
      PYTHONPATH="$script_dir/.." python3 - "$RESOLVED_SID" "$RESOLVED_RID" <<'PY'
import sys
from harness.session_state import run_dir

print(run_dir(sys.argv[1], sys.argv[2]))
PY
    )"
    RAW_LOG_DIR="$CANONICAL_RUN_DIR/headless-logs"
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
# begin-step 을 열었으면(마감 시퀀스의 candidate freeze 등) 그 step 을 그대로 쓴다.
# 호출 전 SCRIPT_DIR·HELPER·AGENT·MODE 와 dcness_resolve_headless_context 결과가 있어야 한다.
dcness_ensure_validator_step() {
  local state=""

  [ "${DCNESS_HEADLESS_CONTEXT_DEGRADED:-0}" = "1" ] && return 0
  state="$(
    PYTHONPATH="$SCRIPT_DIR/..${PYTHONPATH:+:$PYTHONPATH}" \
      python3 - "$RESOLVED_SID" "$RESOLVED_RID" "$AGENT" "$MODE" <<'PY'
import sys
from harness import ledger

sid, rid, agent, mode = sys.argv[1:5]
last_started = None
for event in ledger.read_events(sid, rid):
    if event.get("event") == "step_started":
        last_started = event
    elif event.get("event") in {
        "step_completed",
        "step_aborted",
        "run_blocked",
        "run_finished",
    }:
        last_started = None
if (
    last_started is not None
    and last_started.get("agent") == agent
    and (last_started.get("mode") or "") == mode
):
    print("active")
else:
    print("missing")
PY
  )" || return $?
  [ "$state" = "active" ] && return 0
  if [ -n "$MODE" ]; then
    "$HELPER" begin-step "$AGENT" "$MODE" >/dev/null
  else
    "$HELPER" begin-step "$AGENT" >/dev/null
  fi
}

# Validator workspace status, read once per check. "??" lines (untracked files)
# are reported to the main session; every other line is compared and blocks.
dcness_validator_git_status() {
  git -C "$1" status --porcelain=v1 -uall 2>/dev/null \
    | sed '/^.. \.claude\/harness-state\//d' \
    | sed '/^.. \.dcness-work\/headless-logs\//d' || true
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

dcness_missing_build_phase_prose() {
  local phase=""

  [ -n "${CANONICAL_RUN_DIR:-}" ] || return 0
  for phase in build-test.md build-impl.md build-validate.md; do
    if [ ! -s "$CANONICAL_RUN_DIR/$phase" ]; then
      printf '%s\n' "$CANONICAL_RUN_DIR/$phase"
    fi
  done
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

dcness_build_outcome_requires_phase_prose() {
  local script_dir="$1"
  local prose_file="$2"
  local conclusion=""

  conclusion="$(dcness_prose_conclusion_enum "$script_dir" "$prose_file")" || return 0

  # Canonical phase prose is a clean/PASS invariant. Routed non-PASS outcomes
  # such as a pre-implementation environment escalation must still reach the
  # main orchestrator as their original terminal receipt.
  case "$conclusion" in
    PASS|"") return 0 ;;
    *) return 1 ;;
  esac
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

  if [ "$rc" -ne 0 ] && [ "${DCNESS_HEADLESS_CONTEXT_DEGRADED:-0}" = "1" ]; then
    echo "[$prefix] WARN: end-step recording skipped in degraded context (exit $rc); provider result is preserved. raw log: $raw_log" >&2
    {
      echo
      echo "[$prefix] WARN: end-step recording skipped in degraded context (exit $rc)."
      echo "[$prefix] Provider result was preserved; this run is UNATTRIBUTED."
    } >> "$raw_log"
    return 0
  fi

  return "$rc"
}

# 메인이 validator 출력 끝만 보고도 알아채도록, run 에 기록되지 않은 결과면 그 사실과
# 재실행 형태를 마지막에 둔다. 열린 run 후보는 바로 위 end-step 진단에 있다.
# run 은 메인이 대화 맥락(begin-run·chain 출력의 run id)으로 고른다. 실행은 막지 않는다.
dcness_report_unrecorded_validator_result() {
  local prefix="$1"

  [ "${DCNESS_HEADLESS_CONTEXT_DEGRADED:-0}" = "1" ] || return 0
  echo "[$prefix] NOT RECORDED: this result was not recorded in any run, so it is not close evidence. Open run candidates are listed above." >&2
  echo "[$prefix] To record it, re-run with the session id and run id from the same begin-run or chain output (or the same candidate line): DCNESS_SESSION_ID=<sid> DCNESS_RUN_ID=<rid> <same command>" >&2
}
