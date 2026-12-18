#!/usr/bin/env bash
# dcNess SessionEnd 훅 — 세션 종료 시 그 세션 메인이 연 run 을 닫는다
#
# 트리거: Claude Code SessionEnd event (세션 종료 시점)
# stdin: CC payload (session_id 포함)
# 동작: harness/hooks.py 의 handle_session_end 호출
#   - Stop 훅과 같은 대상·보류 판정. 진행 중 step 이나 마감 순서 미충족 run 은 열어 둔다
#   - 턴 종료(Stop)는 PR 마감 전일 수 있어 닫지 않고, 세션 종료 때만 닫는다
#
# 실패 시 silent (exit 0) — SessionEnd 는 세션 종료를 막지 않는다.

set -uo pipefail

export PYTHONPATH="${CLAUDE_PLUGIN_ROOT:-.}:${PYTHONPATH:-}"

# 활성화 게이트 — 현재 프로젝트가 dcness whitelist 에 없으면 pass-through.
python3 -m harness.session_state is-active >/dev/null 2>&1 || exit 0

CC_PID=$PPID

python3 -m harness.hooks session-end --cc-pid "$CC_PID" 2>>/tmp/dcness-hook-stderr.log || true
exit 0
