"""hooks.py — Claude Code 훅 핸들러 (`docs/archive/conveyor-design.md` §7).

bash 훅 (`hooks/*.sh`) 이 stdin payload + cc_pid 를 본 모듈의 핸들러로 전달.
순수 Python 으로 catastrophic 검사 + by-pid 레지스트리 갱신을 처리.

핸들러:
    handle_session_start(stdin_data, cc_pid) -> exit_code
        SessionStart event. sid 추출 + by-pid 작성 + live.json 초기화.

    handle_pretooluse_agent(stdin_data, cc_pid) -> exit_code
        PreToolUse, tool=Agent. catastrophic 룰 검사.
        exit 0 = allow, exit 1 = block (stderr 메시지 + CC 가 호출 거부).

본 hook 코드 강제는 begin-step/current-step 일치와 implementation gate
(직전 module-architect PASS 또는 동등 설계 산출물)다.

규약:
    - 모든 실패 케이스 silent (exit 0) — CC 동작 방해 최소화
    - 단, catastrophic 위반은 exit 1 + stderr 메시지 (CC 사용자에게 가시)
    - stdin payload 파싱 실패 / sid 없음 / 잘못된 sid 등은 exit 0 (skip)
"""
from __future__ import annotations

import json
import os
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any, cast, Dict, Optional

from harness.agent_names import normalize_agent_type
from harness.guard_core import GuardContext, GuardDecision, HookRequest
from harness.session_state import (
    _active_worktree_root_for_prompt,
    cleanup_stale_pid_files,
    cleanup_stale_run_dirs,
    evaluate_order_gate_for_step,
    read_live,
    read_pid_current_run,
    session_dir,
    transition,
    valid_cc_pid,
    valid_session_id,
    write_pid_session,
)
from harness.ledger import read_events, read_step_completed
from harness.session_state_activation import is_project_active
from harness.session_state_fail_open import record_fail_open_event


__all__ = [
    "handle_session_start",
    "handle_pretooluse_agent",
    "handle_pretooluse_file_op",
    "handle_subagent_start",
    "handle_posttooluse_agent",
    "handle_posttooluse_failure_agent",
    "handle_subagent_stop",
    "handle_stop",
]


_STRICT_CONVEYOR_ENTRY_POINTS = frozenset({
    "design",
    "impl",
    "ux",
})


def _record_fail_open_safe(
    hook: str,
    category: str,
    detail: str = "",
    *,
    base_dir: Optional[Path] = None,
) -> None:
    record_fail_open_event(
        hook=hook,
        category=category,
        detail=detail,
        base_dir=base_dir,
    )


def _record_guard_hit_safe(
    guard: str,
    category: str,
    detail: str,
    *,
    sid: str = "",
    rid: str = "",
    base_dir: Optional[Path] = None,
) -> None:
    """Best-effort guard-hit telemetry. Never changes hook allow/block result."""
    try:
        from harness.guard_telemetry import record_guard_hit

        record_guard_hit(
            guard,
            category=category,
            detail=detail,
            source="plugin_hook",
            session_id=sid,
            run_id=rid,
            base_dir=base_dir,
        )
    except Exception:  # noqa: BLE001 # nosec B110
        pass


def _emit_guard_decision(
    decision: GuardDecision,
    *,
    prefix: str,
    base_dir: Optional[Path] = None,
) -> int:
    """Translate the shared decision to the existing hook/telemetry adapter."""
    if decision.allowed:
        return 0
    context = decision.context
    _record_guard_hit_safe(
        context.guard,
        context.category,
        decision.reason,
        sid=context.session_id,
        rid=context.run_id,
        base_dir=base_dir,
    )
    print(f"{prefix}{decision.reason}", file=sys.stderr)
    return decision.exit_code


# #272 W2 — prose robust extraction (어떤 nested 형식이든 first non-empty text)
# CC PostToolUse Agent 의 tool_response 형식 이력:
#   - 2026-05-01 도입 시 dict {"text": ...} 가정 (실측 X — 항상 fail)
#   - 2026-05-07 issue-232 가 list[{"type":"text","text":...}] 1형식 추가
#   - jajang #272/#273: 그래도 fail → 또 다른 nested 변형 추정
# 본 헬퍼는 *모든 dict/list 변형* depth-first 탐색해 first non-empty text-like 값
# 추출. CC schema 변동/undocumented format 대응. 후보 키 우선순위는 Anthropic
# content block 관례 (text > content > value > output).
_PROSE_TEXT_KEYS = ("text", "content", "value", "output")


def _extract_prose_text(obj: Any, _depth: int = 0) -> str:
    """tool_response → prose text. dict/list/str/nested 모두 robust.

    탐색 정책:
      - str: 그대로 반환 (strip 비어있으면 "")
      - dict: 우선순위 키 (`_PROSE_TEXT_KEYS`) 의 string value 만 채택 →
        그 다음 *dict/list value* 만 재귀 (string value 는 metadata 가능성
        — type="tool_result" 같은 필드 prose 로 오인 차단)
      - list: 각 item 재귀, first non-empty 반환
      - 기타: ""

    depth limit (16) — 무한 재귀 방어 (정상 payload 는 1~3 depth).
    """
    if _depth > 16:
        return ""
    if isinstance(obj, str):
        return obj if obj.strip() else ""
    if isinstance(obj, dict):
        # 우선순위 키 — 직접 매칭 (string value 만 prose 로 채택)
        for key in _PROSE_TEXT_KEYS:
            v = obj.get(key)
            if isinstance(v, str) and v.strip():
                return v
        # 그 외 — nested 컨테이너만 재귀 (string 값 = metadata 가능성, skip)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                r = _extract_prose_text(v, _depth + 1)
                if r:
                    return r
        return ""
    if isinstance(obj, list):
        for item in obj:
            r = _extract_prose_text(item, _depth + 1)
            if r:
                return r
        return ""
    return ""


def _extract_sid(payload: Dict[str, Any]) -> str:
    """OMC 3 변형 fallback."""
    return (
        payload.get("session_id")
        or payload.get("sessionId")
        or payload.get("sessionid")
        or ""
    )


def _mode_or_none(mode: Any) -> Optional[str]:
    return str(mode) if isinstance(mode, str) and mode else None


def _step_count_or_none(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    try:
        return int(str(raw))
    except ValueError:
        return None


def _agent_mode_label(agent: str, mode: Optional[str]) -> str:
    return f"{agent}:{mode}" if mode else agent


def _begin_step_cmd(agent: str, mode: Optional[str]) -> str:
    return f"dcness-helper begin-step {agent}{' ' + mode if mode else ''}"


def _end_step_cmd(agent: str, mode: Optional[str]) -> str:
    return f"dcness-helper end-step {agent}{' ' + mode if mode else ''}"


def _strict_conveyor_gate_message(
    *,
    sid: str,
    rid: str,
    base_dir: Optional[Path],
    slot: Dict[str, Any],
    subagent: str,
    mode: Optional[str],
    allow_implicit_start: bool = False,
) -> Optional[str]:
    """active run 안 Agent 직접 호출을 begin-step/current_step 기준으로 차단."""
    if not subagent:
        return None
    entry_point = slot.get("entry_point", "")
    if entry_point not in _STRICT_CONVEYOR_ENTRY_POINTS:
        return None
    if slot.get("completed_at"):
        return None

    requested = _agent_mode_label(subagent, mode)
    cur_step = slot.get("current_step")
    if not isinstance(cur_step, dict):
        if allow_implicit_start:
            return None
        return (
            "[진행 순서 검사] begin-step 누락 — active run"
            f"(entry_point={entry_point}, rid={rid[:8]}...) 안에서 Agent({requested}) "
            "직접 호출을 차단했습니다. 먼저 "
            f"`{_begin_step_cmd(subagent, mode)}` 실행 후 Agent를 다시 호출하세요."
        )

    step_agent = cur_step.get("agent")
    if not isinstance(step_agent, str) or not step_agent:
        return (
            "[진행 순서 검사] current_step.agent 공백 — active run"
            f"(entry_point={entry_point}, rid={rid[:8]}...) 의 step 상태가 불완전합니다. "
            f"`{_begin_step_cmd(subagent, mode)}` 로 올바른 step을 다시 설정한 뒤 "
            "Agent를 호출하세요."
        )
    step_mode = _mode_or_none(cur_step.get("mode"))
    current = _agent_mode_label(step_agent, step_mode)

    # #700 — 이름은 canonical 비교(namespaced 표기 무관, subagent 는 호출부에서 정규화 전달).
    # mode 는 Agent 도구가 실을 수 없어 항상 None 이므로, Agent 측 mode 가 *실제로 실린*
    # 경우에만 불일치 차단 — mode가 있는 current step이 영구 차단되던 결함 해소.
    norm_step_agent = normalize_agent_type(step_agent) or step_agent
    if norm_step_agent != subagent or (mode is not None and step_mode != mode):
        return (
            "[진행 순서 검사] begin-step/Agent 불일치 — current_step="
            f"{current}, requested Agent={requested}. 현재 step을 닫아야 하면 "
            f"`{_end_step_cmd(step_agent, step_mode)}` 를 먼저 호출하고, 다른 Agent를 "
            f"호출하려면 `{_begin_step_cmd(subagent, mode)}` 로 step을 재설정하세요."
        )

    prose_file = cur_step.get("prose_file")
    if isinstance(prose_file, str) and prose_file:
        return (
            "[진행 순서 검사] 이전 Agent 결과가 이미 staged 상태입니다 — "
            f"current_step={current}, prose_file={Path(prose_file).name}. "
            f"같은 Agent를 다시 호출하기 전에 `{_end_step_cmd(step_agent, step_mode)}` 로 "
            "현재 step을 먼저 기록하세요."
        )

    records = [
        record
        for record in read_step_completed(sid, rid, base_dir=base_dir)
        if isinstance(record, dict)
    ]
    if records:
        last = records[-1]
        last_agent = last.get("agent")
        last_mode = _mode_or_none(last.get("mode"))
        if last_agent == step_agent and last_mode == step_mode:
            count_at_begin = _step_count_or_none(cur_step.get("steps_count_at_begin"))
            current_count = len(records)
            if count_at_begin is None:
                return (
                    "[진행 순서 검사] current_step.steps_count_at_begin 부재 — "
                    f"`{_begin_step_cmd(subagent, mode)}` 로 현재 형식의 step을 다시 시작하세요."
                )
            if (
                current_count > count_at_begin
            ):
                return (
                    "[진행 순서 검사] 이전 step이 이미 ledger.jsonl 에 기록됐습니다 — "
                    f"logged_step={current}. 다음 Agent 호출 전 "
                    f"`{_begin_step_cmd(subagent, mode)}` 로 새 step을 먼저 시작하세요."
                )

    return None


def _resolve_rid(
    sid: str,
    cc_pid: Optional[int],
    *,
    base_dir: Optional[Path] = None,
) -> str:
    """rid 결정 — 메인이 begin-run 으로 남긴 by-pid-current-run 매핑만 쓴다.

    매핑이 없으면 빈 문자열이다. 세션의 다른 열린 run 을 추측해 고르지 않는다.
    매핑 없는 run(implementation chain 이 연 run 등)의 Agent 호출은 run 밖 호출로
    통과하고, 그 run 의 step 은 메인이 run id 를 붙인 begin-step/end-step 으로 기록한다.
    """
    if cc_pid is not None and valid_cc_pid(cc_pid):
        return read_pid_current_run(cc_pid, base_dir=base_dir)
    return ""


def handle_session_start(
    stdin_data: Optional[Dict[str, Any]] = None,
    cc_pid: Optional[int] = None,
    *,
    base_dir: Optional[Path] = None,
) -> int:
    """SessionStart 훅 처리.

    1. stdin 의 sessionId 추출
    2. regex 검증
    3. `.by-pid/{cc_pid}` ← sid 작성
    4. `.sessions/{sid}/live.json` 초기화 (없으면)
    5. 상태 위생 청소 — 프로세스가 죽은 pid 의 by-pid 파일 + 본 세션 run 슬롯(24h)
       + 전 세션 run 디렉토리(7d). 실패해도 세션 시작을 막지 않는다.

    실패 시 silent (exit 0).
    """
    if stdin_data is None:
        try:
            raw = sys.stdin.read()
            stdin_data = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError):
            return 0

    if not isinstance(stdin_data, dict):
        return 0

    sid = _extract_sid(stdin_data)
    if not valid_session_id(sid):
        return 0

    if cc_pid is None or not valid_cc_pid(cc_pid):
        return 0

    try:
        write_pid_session(cc_pid, sid, base_dir=base_dir)
        if not read_live(sid, base_dir=base_dir):
            transition(sid, "session_initialized", base_dir=base_dir)
    except (OSError, ValueError):
        return 0

    # 상태 위생 청소 — 세션 시작마다 1회. TTL 상수는 session_state 가 SSOT.
    # 청소 실패가 세션 시작을 막으면 안 되므로 fail-open.
    try:
        removed_pids = cleanup_stale_pid_files(base_dir=base_dir)
        removed_slots = transition(
            sid, "stale_runs_cleaned", base_dir=base_dir
        )
        removed_dirs = cleanup_stale_run_dirs(base_dir=base_dir)
        if removed_pids or removed_slots or removed_dirs:
            print(
                f"[session-start] 상태 청소 — by-pid {removed_pids}건, "
                f"run 슬롯 {removed_slots}건, run 디렉토리 {removed_dirs}건 제거",
                file=sys.stderr,
            )
    except Exception:  # nosec B110
        pass
    return 0


def handle_pretooluse_agent(
    stdin_data: Optional[Dict[str, Any]] = None,
    cc_pid: Optional[int] = None,
    *,
    base_dir: Optional[Path] = None,
) -> int:
    """PreToolUse Agent 훅 처리 — catastrophic 룰 검사 (hooks.md 의 catastrophic-gate.sh).

    Returns:
        0: allow
        1: block (stderr 메시지 동반 — CC 가 호출 거부)
    """
    if stdin_data is None:
        try:
            raw = sys.stdin.read()
            stdin_data = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError) as exc:
            _record_fail_open_safe(
                "catastrophic-gate",
                "payload_unreadable",
                f"{type(exc).__name__}: {exc}",
                base_dir=base_dir,
            )
            return 0  # parse 실패 → silent allow

    if not isinstance(stdin_data, dict):
        _record_fail_open_safe(
            "catastrophic-gate",
            "payload_invalid",
            f"payload type={type(stdin_data).__name__}",
            base_dir=base_dir,
        )
        return 0

    try:
        request = HookRequest.from_payload(
            stdin_data,
            guard="catastrophic-gate",
            agent_source="requested",
        )
    except ValueError as exc:
        _record_fail_open_safe(
            "catastrophic-gate",
            "payload_invalid",
            str(exc),
            base_dir=base_dir,
        )
        return 0

    sid = request.context.session_id
    if not valid_session_id(sid):
        _record_fail_open_safe(
            "catastrophic-gate",
            "payload_missing_session",
            "missing or invalid session id",
            base_dir=base_dir,
        )
        return 0  # sid 없음 → 검사 불가, allow

    tool_input = request.tool_input
    subagent = tool_input.get("subagent_type", "") or ""
    mode = tool_input.get("mode", "") or ""
    # #700 — 게이트 비교는 canonical 이름으로 일관화. namespaced(`dcness:build-worker`)가
    # raw 비교에서 진행 순서 검사 불일치로 차단되던 것을 정규화로 해소(A). 그리고
    # 진행 순서 검사가 namespaced 를 통과시키는 이상, 뒤따르는 catastrophic 게이트(build-worker/
    # impl-validator/module-architect)도 norm 으로 비교해야 namespaced 우회를 막는다(codex P1).
    # active_agent / pending 기록은 raw subagent 유지(식별 원본 보존). 단 게이트의 *판정 로직*
    # (module-architect PASS 또는 design_doc 요구)은 build-worker order gate 로 유지한다.
    norm_subagent = request.context.agent or str(subagent)

    rid = _resolve_rid(sid, cc_pid, base_dir=base_dir)

    if not rid:
        return 0  # active run 외부 — 그 외 agent 는 통과

    # active run의 mode 없는 foreground Agent는 current_step 없음을 허용하고
    # SubagentStart에서 실제 spawn 후 시작한다. 명시적 modeful/current step이
    # 있으면 Agent·mode mismatch, staged result, stale step을 실행 전 차단한다.
    step_mode = None
    auto_start = False
    background = bool(
        tool_input.get("run_in_background", False)
        or tool_input.get("background", False)
    )
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        active = live.get("active_runs", {}) if isinstance(live, dict) else {}
        slot = active.get(rid, {}) if isinstance(active, dict) else {}
        if isinstance(slot, dict):
            # #709 — begin-step 이 기록한 current_step.mode 를 effective mode fallback 으로
            # 쓰기 위해 같은 slot read 에서 함께 추출(중복 read 회피). 단 fallback 의 신뢰
            # 근거가 "진행 순서 검사가 begin-step↔Agent 정합을 보장" 이므로, strict
            # entry_point 일 때만 step_mode 를 채운다 — 일반 run 은 그 정합이 없어
            # 다른 step 의 mode 가 면제로 새는 것을 원천 차단(게이트 약화 방향 방어).
            if slot.get("entry_point", "") in _STRICT_CONVEYOR_ENTRY_POINTS:
                cur_step = slot.get("current_step")
                if isinstance(cur_step, dict):
                    step_mode = _mode_or_none(cur_step.get("mode"))
                else:
                    close_sequence_role = (
                        slot.get("entry_point") == "impl"
                        and slot.get("acceptance_required") is True
                        and norm_subagent
                        in {"impl-validator", "product-acceptance"}
                    )
                    auto_start = not close_sequence_role
            strict_msg = _strict_conveyor_gate_message(
                sid=sid,
                rid=rid,
                base_dir=base_dir,
                slot=slot,
                subagent=norm_subagent,
                mode=_mode_or_none(mode),
                allow_implicit_start=auto_start,
            )
            if strict_msg:
                return _emit_guard_decision(
                    GuardDecision.block(
                        GuardContext(
                            guard="catastrophic-gate",
                            category="strict_conveyor",
                            session_id=sid,
                            run_id=rid,
                            agent=norm_subagent,
                            tool="Agent",
                        ),
                        strict_msg,
                    ),
                    prefix="",
                    base_dir=base_dir,
                )
    except (OSError, ValueError) as exc:
        _record_fail_open_safe(
            "catastrophic-gate",
            "state_read_error",
            f"{type(exc).__name__}: {exc}",
            base_dir=base_dir,
        )
        pass  # state 읽기 실패는 fail-open — hook 버그발 과차단 회피.

    # provider-agnostic 순서 게이트 (#859) — Claude Agent 경로는 여기서, headless
    # provider 는 `dcness-helper begin-step` 에서 같은 함수를 호출한다.
    # #709 — effective mode = tool_input.mode ∪ current_step.mode. Agent 도구 스키마에
    # mode 파라미터가 없는 CC 빌드에선 tool_input.mode 가 안 실리므로 begin-step 이
    # 기록한 current_step.mode 를 fallback 으로 본다.
    effective_mode = _mode_or_none(mode) or step_mode
    try:
        order_gate_msg = evaluate_order_gate_for_step(
            sid, rid, norm_subagent, effective_mode, base_dir=base_dir,
        )
    except Exception as exc:  # noqa: BLE001
        _record_fail_open_safe(
            "catastrophic-gate",
            "order_gate_exception",
            f"{type(exc).__name__}: {exc}",
            base_dir=base_dir,
        )
        order_gate_msg = None
    if order_gate_msg:
        return _emit_guard_decision(
            GuardDecision.block(
                GuardContext(
                    guard="catastrophic-gate",
                    category="order_gate",
                    session_id=sid,
                    run_id=rid,
                    agent=norm_subagent,
                    tool="Agent",
                ),
                order_gate_msg,
            ),
            prefix="",
            base_dir=base_dir,
        )

    # tech-reviewer 재호출 (design 진입 후) 은 *tech-reviewer 전용* 코드 강제로
    # 차단하지 않는다 (#609). tech-review 는 design 진입 *전* 단방향 선행 단계라
    # 재호출이 거의 필요 없지만, 재호출 자체는 docs/tech-review.md + 증거물만 쓰는 read-mostly
    # 작업 — 회복 비용 비대칭이 없어 catastrophic 이 아니다. 따라서 "재호출 비권장" 은 자연어
    # 관례 (skill/agent prose) 로 두고 재호출 여부는 메인/사용자 자율 판단 (forcing function 을
    # 코드 강제하지 않는 대원칙 — CLAUDE.md). design 도중 미검증 새 외부 의존 발견 =
    # NEW_DEP_ESCALATE 4안.
    #   ※ 자유 재호출은 active run *밖* (메인 루프 / 루프 finalize 후) 에서 일어난다 —
    #   그 경우 rid 부재 또는 finalize 분기로 게이트가 발화하지 않는다. active
    #   run *안* 에서는 위 진행 순서 검사가 *모든* off-sequence agent
    #   (tech-reviewer 포함) 에 lifecycle identity/mode 정합을 요구한다 — 이는 tech-reviewer 전용 차단이 아닌
    #   일반 loop 무결성 룰이라 #609 범위 밖이고, 루프 도중 의존 검증은 NEW_DEP_ESCALATE 로 간다.

    # PreToolUse 는 lifecycle event 를 확정하지 않는다. all-matching hook 이 병렬로
    # 평가되므로 sibling deny 전에 step_started/active_agent 를 쓰면 실제 spawn 없는
    # orphan step 이 된다. 여기서는 SubagentStart/PostToolUse correlation intent 만 둔다.
    if rid and subagent:
        tuid = stdin_data.get("tool_use_id", "") or ""
        if tuid:
            try:
                # issue #598 — set 전 동시성 감지 (이미 미완 pending 있으면 경고).
                _warn_concurrent_subagent(
                    sid, rid, tuid, subagent, base_dir=base_dir
                )
                transition(
                    sid, "pending_agent_set", run_id=rid,
                    tool_use_id=tuid, sub_type=subagent, mode=effective_mode,
                    background=background, auto_start=auto_start,
                    base_dir=base_dir,
                )
            except (OSError, ValueError):
                pass  # 실패해도 Agent 호출 통과 — lifecycle 기록만 누락.

    return 0


def _warn_concurrent_subagent(
    sid: str,
    rid: str,
    new_tuid: str,
    subagent: str,
    *,
    base_dir: Optional[Path] = None,
) -> None:
    """issue #598 — PreToolUse Agent 가 *이미 미완 pending* 상태에서 새 Agent 를
    발사하면 동시 sub-agent (loop 실행 절차 순차 전제 위반) 로 보고 stderr 진단 (비차단).

    self-attribution (file-op payload agent_type) 덕에 boundary 식별은 안전하지만,
    dcness loop 실행 절차는 step 당 agent 1개 순차 전제라 동시 발사는 메인
    로직 버그 신호일 수 있어 가시화한다. 차단·inject 아님 (권고 — 측정+경고).
    """
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        active = live.get("active_runs", {})
        slot = active.get(rid, {}) if isinstance(active, dict) else {}
        pending = slot.get("pending_agents") if isinstance(slot, dict) else None
        if not isinstance(pending, dict):
            return
        others = [tid for tid in pending if tid != new_tuid]
        if others:
            print(
                f"[hook concurrency] 동시 sub-agent 감지 — 이미 미완 Agent "
                f"{len(others)}개(pending) 상태에서 '{subagent}' 추가 발사. dcness "
                f"loop 실행 절차는 step 당 agent 1개 순차 전제. self-attribution 으로 "
                f"권한 식별은 안전하나 순차 전제 위반 여부 점검 권장.",
                file=sys.stderr,
            )
    except Exception:  # noqa: BLE001 # nosec B110
        pass


# ── DCN-CHG-20260501-01 — sub-agent path 강제 (agent_boundary.py 권한 경계) ─


def _main_pr_precheck(
    request: HookRequest,
    cwd: Path,
    *,
    off: bool,
    base_dir: Optional[Path] = None,
) -> int:
    """메인 Claude 의 PR 생성·수정 명령 직전에 PR 본문·제목을 검사한다.

    sub-agent 의 PR 생성·수정은 외부 상태 변경 차단이 이미 막는다. `.no-dcness-guard`
    표시와 dcNess 자체 저장소는 file-guard 의 다른 검사와 같이 건너뛴다.
    """
    if off:
        return 0
    from harness import pr_precheck

    def fail_open(category: str, detail: str) -> None:
        _record_fail_open_safe("file-guard", category, detail, base_dir=base_dir)

    tool_name = request.context.tool
    if tool_name == "Bash":
        reason = pr_precheck.check_bash_command(
            request.tool_input.get("command", "") or "", cwd=cwd, on_fail_open=fail_open
        )
    else:
        reason = pr_precheck.check_mcp_tool(
            tool_name, request.tool_input, on_fail_open=fail_open
        )
    if not reason:
        return 0
    return _emit_guard_decision(
        GuardDecision.block(request.context.with_category("pr_precheck"), reason),
        prefix="[pr-precheck] ",
        base_dir=base_dir,
    )


def handle_pretooluse_file_op(
    stdin_data: Optional[Dict[str, Any]] = None,
    cc_pid: Optional[int] = None,
    *,
    base_dir: Optional[Path] = None,
) -> int:
    """PreToolUse Edit/Write/Read/Bash — agent_boundary 강제.

    payload `agent_type`으로 식별된 sub-agent만 검사한다. 이 값이 없는 메인 Claude
    payload는 governance Document Sync 게이트가 별도 보호하므로 본 훅을 통과한다.
    동시 sub-agent가 공유하는 `live.json.active_agent`는 권한 입력으로 사용하지 않는다.
    """
    from harness.agent_boundary import (
        check_bash_mutation,
        check_github_mcp_mutation,
        check_read_allowed,
        check_write_allowed,
        extract_bash_paths,
        is_infra_project,
        is_opt_out,
        unresolved_bash_python_writes,
    )
    from harness.session_state import impl_scope_paths_for_run

    if stdin_data is None:
        try:
            raw = sys.stdin.read()
            stdin_data = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError) as exc:
            _record_fail_open_safe(
                "file-guard",
                "payload_unreadable",
                f"{type(exc).__name__}: {exc}",
                base_dir=base_dir,
            )
            return 0

    if not isinstance(stdin_data, dict):
        _record_fail_open_safe(
            "file-guard",
            "payload_invalid",
            f"payload type={type(stdin_data).__name__}",
            base_dir=base_dir,
        )
        return 0

    try:
        request = HookRequest.from_payload(stdin_data, guard="file-guard")
    except ValueError as exc:
        _record_fail_open_safe(
            "file-guard",
            "payload_invalid",
            str(exc),
            base_dir=base_dir,
        )
        return 0

    sid = request.context.session_id
    if not valid_session_id(sid):
        _record_fail_open_safe(
            "file-guard",
            "payload_missing_session",
            "missing or invalid session id",
            base_dir=base_dir,
        )
        return 0

    try:
        read_live(sid, base_dir=base_dir)
    except (OSError, ValueError) as exc:
        _record_fail_open_safe(
            "file-guard",
            "state_read_error",
            f"{type(exc).__name__}: {exc}",
            base_dir=base_dir,
        )
        return 0
    # issue #598 — acting agent 는 payload agent_type(자기 식별, 동시 sub 안전) 우선,
    # payload self-attribution이 없으면 메인 호출로 판정한다.
    acting_agent = request.context.agent
    tool_name = request.context.tool
    tool_input = request.tool_input
    cwd = Path.cwd()
    # 로컬 lint-build-test 우회 차단 — 메인과 sub-agent 공통. push 는 메인만 하지만
    # hook 파일 쓰기는 누구든 할 수 있다.
    if not (is_opt_out(cwd) or is_infra_project(cwd)):
        from harness import local_check_guard

        bypass = local_check_guard.check_tool(tool_name, tool_input, cwd=cwd)
        if bypass:
            return _emit_guard_decision(
                GuardDecision.block(request.context.with_category("local_check_bypass"), bypass),
                prefix="[local-check] ",
                base_dir=base_dir,
            )
    if not acting_agent:
        # 메인 Claude — 파일 경계는 governance 가 보호한다. PR 본문·제목만 여기서 검사한다.
        return _main_pr_precheck(
            request, cwd, off=is_opt_out(cwd) or is_infra_project(cwd), base_dir=base_dir
        )

    rid = _resolve_rid(sid, cc_pid, base_dir=base_dir)
    task_scope_paths: tuple[str, ...] = ()
    if acting_agent == "build-worker" and rid:
        task_scope_paths = impl_scope_paths_for_run(
            sid, rid, base_dir=base_dir
        )
    context = GuardContext(
        guard="file-guard",
        session_id=sid,
        run_id=rid,
        agent=acting_agent,
        tool=tool_name,
    )

    # #597 codex P2 (round6) — mutation 검사도 file-guard 우회(.no-dcness-guard / infra)를 존중.
    # path 검사(check_write_allowed/check_read_allowed)는 내부에서 opt-out/infra 를 이미 해제하지만,
    # check_bash_mutation/check_github_mcp_mutation 은 cwd 무관 순수 함수라 별도 가드 필요.
    mutation_guard_off = is_opt_out(cwd) or is_infra_project(cwd)

    # boundary 검사 — 차단 시 guard receipt와 stderr를 남기고 즉시 return.
    if tool_name == "Read":
        fp = tool_input.get("file_path", "") or ""
        if fp:
            reason = check_read_allowed(acting_agent, fp, cwd=cwd)
            if reason:
                return _emit_guard_decision(
                    GuardDecision.block(context.with_category("read_boundary"), reason),
                    prefix="[agent-boundary] ",
                    base_dir=base_dir,
                )
    elif tool_name in ("Edit", "Write", "NotebookEdit"):
        fp = tool_input.get("file_path", "") or ""
        if fp:
            reason = check_write_allowed(
                acting_agent,
                fp,
                cwd=cwd,
                task_scope_paths=task_scope_paths,
            )
            if reason:
                return _emit_guard_decision(
                    GuardDecision.block(context.with_category("write_boundary"), reason),
                    prefix="[agent-boundary] ",
                    base_dir=base_dir,
                )
    elif tool_name == "Bash":
        cmd = tool_input.get("command", "") or ""
        # 외부 상태 변경 (git push / gh pr 변경) — sub-agent 차단 (#597 커밋5).
        # opt-out/infra 면 우회 (path 검사와 동일 우회 시맨틱).
        if not mutation_guard_off:
            reason = check_bash_mutation(cmd)
            if reason:
                return _emit_guard_decision(
                    GuardDecision.block(context.with_category("bash_mutation"), reason),
                    prefix="[agent-boundary][Bash] ",
                    base_dir=base_dir,
                )
        unresolved = [] if mutation_guard_off else unresolved_bash_python_writes(cmd)
        if unresolved:
            # 대상 미확정 python 쓰기는 경계 검사를 거치지 않는다 — 조용히 넘기지 않고 기록 (#1269).
            _record_fail_open_safe(
                "file-guard",
                "bash_python_target_unresolved",
                "; ".join(unresolved),
                base_dir=base_dir,
            )
        for fp in extract_bash_paths(cmd):
            # shell_context=True — Bash 추출 경로의 $VAR/$()/backtick 셸 확장 토큰 차단
            # (#694 codex P2). Edit/Write 의 literal 경로 검사(위)는 기본 False 라 영향 없음.
            reason = check_write_allowed(
                acting_agent,
                fp,
                cwd=cwd,
                shell_context=True,
                task_scope_paths=task_scope_paths,
            )
            if reason:
                return _emit_guard_decision(
                    GuardDecision.block(
                        context.with_category("bash_write_boundary"),
                        reason,
                        evidence=(fp,),
                    ),
                    prefix="[agent-boundary][Bash] ",
                    base_dir=base_dir,
                )
    elif tool_name.startswith("mcp__github__"):
        # GitHub MCP PR/repo 외부 상태 변경 (merge_pull_request / push_files 등) — 차단 (#597 커밋5).
        # opt-out/infra 면 우회.
        reason = None if mutation_guard_off else check_github_mcp_mutation(tool_name)
        if reason:
            return _emit_guard_decision(
                GuardDecision.block(context.with_category("mcp_mutation"), reason),
                prefix="[agent-boundary][MCP] ",
                base_dir=base_dir,
            )
    return 0


def _emit_hook_context(event_name: str, messages: list[str]) -> None:
    if not messages:
        return
    output = {
        "hookSpecificOutput": {
            "hookEventName": event_name,
            "additionalContext": " / ".join(messages),
        }
    }
    print(json.dumps(output, ensure_ascii=False))


def _pending_agent_for_tool(
    sid: str,
    rid: str,
    tool_use_id: str,
    *,
    base_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        active = live.get("active_runs", {})
        slot = active.get(rid, {}) if isinstance(active, dict) else {}
        pending = slot.get("pending_agents", {}) if isinstance(slot, dict) else {}
        record = pending.get(tool_use_id) if isinstance(pending, dict) else None
        return dict(record) if isinstance(record, dict) else None
    except Exception:  # noqa: BLE001 # nosec B110
        return None


def _completed_agent_tool_use(
    sid: str,
    rid: str,
    tool_use_id: str,
    *,
    base_dir: Optional[Path] = None,
) -> bool:
    if not tool_use_id:
        return False
    try:
        return any(
            event.get("event") == "step_completed"
            and event.get("tool_use_id") == tool_use_id
            for event in read_events(sid, rid, base_dir=base_dir)
        )
    except Exception:  # noqa: BLE001 # nosec B110
        return False


def _agent_response_status(tool_response: Any) -> str:
    if isinstance(tool_response, dict):
        status = tool_response.get("status")
        return status if isinstance(status, str) else ""
    return ""


def _clear_pending_exact(
    sid: str,
    rid: str,
    tool_use_id: str,
    *,
    base_dir: Optional[Path] = None,
) -> None:
    if not tool_use_id:
        return
    try:
        transition(
            sid,
            "pending_agent_cleared",
            run_id=rid,
            tool_use_id=tool_use_id,
            require_exact=True,
            base_dir=base_dir,
        )
    except Exception:  # noqa: BLE001 # nosec B110
        pass


def _clear_active_agent_if_matches(
    sid: str,
    agent: str,
    *,
    base_dir: Optional[Path] = None,
) -> None:
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        active_agent = normalize_agent_type(live.get("active_agent") or "") or ""
        if active_agent and active_agent == agent:
            transition(sid, "active_agent_set", base_dir=base_dir, agent=None)
    except Exception:  # noqa: BLE001 # nosec B110
        pass


def _abort_agent_step(
    sid: str,
    rid: str,
    pending: Dict[str, Any],
    *,
    category: str,
    detail: str,
    base_dir: Optional[Path] = None,
) -> bool:
    agent = normalize_agent_type(pending.get("sub_type") or "") or ""
    try:
        transition(
            sid,
            "step_aborted",
            run_id=rid,
            agent=agent,
            mode=_mode_or_none(pending.get("mode")),
            tool_use_id=pending.get("tool_use_id"),
            agent_id=pending.get("agent_id"),
            category=category,
            detail=detail,
            strict_identity=True,
            base_dir=base_dir,
        )
        return True
    except (OSError, ValueError):
        return False


def _subagent_start_context(
    agent: str,
    payload: Dict[str, Any],
    *,
    sid: str = "",
    rid: str = "",
    base_dir: Optional[Path] = None,
) -> list[str]:
    lines: list[str] = []
    cwd_raw = payload.get("cwd")
    cwd = Path(cwd_raw) if isinstance(cwd_raw, str) and cwd_raw else Path.cwd()
    worktree_root = _active_worktree_root_for_prompt(cwd=cwd)
    if worktree_root:
        lines.append(
            "[WORKTREE] 이 호출의 작업 루트는 "
            f"`{worktree_root}`입니다. main repo 경로 대신 이 절대경로를 사용하세요."
        )
    if agent == "build-worker":
        try:
            from harness.prev_tasks import chain_id_from_state
            from harness.prev_tasks import read as read_previous_tasks

            # 요약은 chain 이 현재 run 의 build-worker step 에 기록한 chain state 것만
            # 전달한다. hook 이 상속한 env 는 현재 run 의 소속을 보장하지 않으므로 쓰지
            # 않는다. 기록이 없는 호출(run 밖, 독립 /impl)에는 요약을 넘기지 않는다.
            chain_state = _current_step_chain_state(sid, rid, base_dir=base_dir) if sid and rid else None
            previous = read_previous_tasks(
                cwd=cwd, chain_id=chain_id_from_state(chain_state)
            )
            if previous:
                lines.append(f"[PREVIOUS_TASKS]\n{previous}")
        except Exception:  # noqa: BLE001 # nosec B110
            pass
    return lines


def handle_subagent_start(
    stdin_data: Optional[Dict[str, Any]] = None,
    cc_pid: Optional[int] = None,
    *,
    base_dir: Optional[Path] = None,
) -> int:
    """SubagentStart — actual spawn identity를 bind하고 hook-owned step을 시작한다."""
    if stdin_data is None:
        try:
            raw = sys.stdin.read()
            stdin_data = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError):
            return 0
    if not isinstance(stdin_data, dict):
        return 0
    sid = _extract_sid(stdin_data)
    agent_id = stdin_data.get("agent_id") or ""
    agent = normalize_agent_type(stdin_data.get("agent_type") or "") or ""
    if not valid_session_id(sid) or not agent_id or not agent:
        return 0
    rid = _resolve_rid(sid, cc_pid, base_dir=base_dir)
    context = _subagent_start_context(
        agent, stdin_data, sid=sid, rid=rid or "", base_dir=base_dir
    )
    if not rid:
        # worktree 안내는 run 과 무관한 호출 cwd 사실이므로 run 밖 호출에도 전달한다.
        _emit_hook_context("SubagentStart", context)
        return 0

    try:
        if any(
            event.get("agent_id") == agent_id
            and event.get("event") in {"step_started", "step_aborted", "step_completed"}
            for event in read_events(sid, rid, base_dir=base_dir)
        ):
            _emit_hook_context("SubagentStart", context)
            return 0
    except Exception:  # noqa: BLE001 # nosec B110
        pass

    try:
        pending = transition(
            sid,
            "pending_agent_spawned",
            run_id=rid,
            agent=agent,
            agent_id=agent_id,
            base_dir=base_dir,
        )
    except (OSError, ValueError):
        pending = None
    if not isinstance(pending, dict):
        context.append(
            "[lifecycle 복구] SubagentStart와 일치하는 PreToolUse intent가 없어 "
            "step_started를 기록하지 않았습니다. 현재 run 상태를 확인하세요."
        )
        _emit_hook_context("SubagentStart", context)
        return 0
    mode = _mode_or_none(pending.get("mode"))
    tool_use_id = pending.get("tool_use_id") or ""
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        slot = live.get("active_runs", {}).get(rid, {})
        current = slot.get("current_step") if isinstance(slot, dict) else None
        if isinstance(current, dict):
            transition(
                sid,
                "step_identity_bound",
                run_id=rid,
                agent=agent,
                mode=mode,
                tool_use_id=tool_use_id,
                agent_id=agent_id,
                lifecycle_owner="hook",
                base_dir=base_dir,
            )
        elif pending.get("auto_start") and mode is None:
            transition(
                sid,
                "step_started",
                run_id=rid,
                agent=agent,
                mode=None,
                tool_use_id=tool_use_id,
                agent_id=agent_id,
                lifecycle_owner="hook",
                strict_identity=True,
                base_dir=base_dir,
            )
        else:
            raise ValueError("modeful Agent requires explicit begin-step")
        transition(
            sid,
            "active_agent_set",
            agent=agent,
            mode=mode,
            base_dir=base_dir,
        )
    except (OSError, ValueError) as exc:
        context.append(
            "[lifecycle 복구] SubagentStart identity mismatch — "
            f"step_started 미기록: {exc}"
        )
    _emit_hook_context("SubagentStart", context)
    return 0


def handle_posttooluse_agent(
    stdin_data: Optional[Dict[str, Any]] = None,
    cc_pid: Optional[int] = None,
    *,
    base_dir: Optional[Path] = None,
) -> int:
    """PostToolUse Agent — completed foreground prose만 receipt로 확정한다."""
    if stdin_data is None:
        try:
            raw = sys.stdin.read()
            stdin_data = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError):
            return 0
    if not isinstance(stdin_data, dict):
        return 0
    sid = _extract_sid(stdin_data)
    if not valid_session_id(sid):
        return 0
    rid = _resolve_rid(sid, cc_pid, base_dir=base_dir)
    tool_use_id = stdin_data.get("tool_use_id") or ""
    if not rid or not tool_use_id:
        return 0
    if _completed_agent_tool_use(
        sid, rid, tool_use_id, base_dir=base_dir
    ):
        return 0

    pending = _pending_agent_for_tool(
        sid, rid, tool_use_id, base_dir=base_dir
    )
    status = _agent_response_status(stdin_data.get("tool_response"))
    diagnostics: list[str] = []

    if status == "async_launched":
        # #1227 — Claude Code launches Agents asynchronously even without
        # run_in_background. The launch is not a result: keep the step and pending
        # identity open so SubagentStop records the final message.
        if isinstance(pending, dict):
            agent = normalize_agent_type(pending.get("sub_type") or "") or ""
            _emit_hook_context(
                "PostToolUse",
                [
                    f"[lifecycle] {agent} 비동기 실행 — 종료 시 SubagentStop이 "
                    "최종 응답으로 receipt를 자동 기록합니다. 별도 end-step 호출은 "
                    "필요하지 않습니다."
                ],
            )
        return 0

    if status != "completed":
        if isinstance(pending, dict):
            _abort_agent_step(
                sid,
                rid,
                pending,
                category="unknown_status",
                detail=f"unexpected Agent status: {status or '<missing>'}",
                base_dir=base_dir,
            )
        _clear_pending_exact(sid, rid, tool_use_id, base_dir=base_dir)
        diagnostics.append(
            "[lifecycle 복구] Agent status가 completed가 아니어서 receipt를 기록하지 "
            f"않았습니다(status={status or '<missing>'})."
        )
        _emit_hook_context("PostToolUse", diagnostics)
        return 0

    if not isinstance(pending, dict) or not pending.get("agent_id"):
        diagnostics.append(
            "[lifecycle 복구] PostToolUse identity mismatch — spawn identity가 없어 "
            "receipt를 기록하지 않았습니다."
        )
        _clear_pending_exact(sid, rid, tool_use_id, base_dir=base_dir)
        _emit_hook_context("PostToolUse", diagnostics)
        return 0

    raw_response = stdin_data.get("tool_response")
    try:
        prose_text = _extract_prose_text(raw_response)
    except Exception as exc:  # noqa: BLE001
        prose_text = ""
        diagnostics.append(f"prose 추출 예외: {type(exc).__name__}: {exc}")
    diagnostics.extend(
        _finish_agent_step(sid, rid, pending, prose_text, base_dir=base_dir)
    )
    _emit_hook_context("PostToolUse", diagnostics)
    return 0


def _finish_agent_step(
    sid: str,
    rid: str,
    pending: Dict[str, Any],
    prose_text: str,
    *,
    base_dir: Optional[Path] = None,
) -> list[str]:
    """Close a spawned Agent step from its final prose.

    PostToolUse(completed) and SubagentStop both land here, so a foreground result
    and an asynchronous launch that finishes later share the identity check and
    receipt shape (#1227). Returns the lines to surface to the main agent.
    """
    tool_use_id = pending.get("tool_use_id") or ""
    agent = normalize_agent_type(pending.get("sub_type") or "") or ""
    mode = _mode_or_none(pending.get("mode"))
    agent_id = pending.get("agent_id") or ""
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        slot = live.get("active_runs", {}).get(rid, {})
        current = slot.get("current_step") if isinstance(slot, dict) else None
        expected = (agent, mode, tool_use_id, agent_id)
        actual = (
            current.get("agent"),
            current.get("mode"),
            current.get("tool_use_id"),
            current.get("agent_id"),
        ) if isinstance(current, dict) else None
        if actual != expected:
            raise ValueError(f"identity mismatch expected={expected!r} current={actual!r}")
    except (OSError, ValueError) as exc:
        _clear_pending_exact(sid, rid, tool_use_id, base_dir=base_dir)
        return [f"[lifecycle 복구] {exc}; receipt append를 거부했습니다."]

    if not prose_text.strip():
        _abort_agent_step(
            sid,
            rid,
            pending,
            category="empty_prose",
            detail="completed Agent response did not contain non-empty prose",
            base_dir=base_dir,
        )
        _clear_pending_exact(sid, rid, tool_use_id, base_dir=base_dir)
        _clear_active_agent_if_matches(sid, agent, base_dir=base_dir)
        return [
            "[lifecycle 복구] completed Agent 응답의 prose가 비어 step_aborted로 "
            "종료했고 step_completed는 기록하지 않았습니다."
        ]

    try:
        from harness.signal_io import write_prose

        base = session_dir(sid, base_dir=base_dir) / "runs"
        occurrence = len(
            [
                event
                for event in read_step_completed(sid, rid, base_dir=base_dir)
                if event.get("agent") == agent and event.get("mode") == mode
            ]
        )
        prose_path = write_prose(
            agent,
            rid,
            prose_text,
            mode=mode,
            base_dir=base,
            occurrence=occurrence,
        )
        transition(
            sid,
            "step_completed",
            run_id=rid,
            agent=agent,
            mode=mode,
            enum="PROSE_LOGGED",
            prose=prose_text,
            prose_path=prose_path,
            provider="claude-main",
            tool_use_id=tool_use_id,
            agent_id=agent_id,
            strict_identity=True,
            base_dir=base_dir,
        )
    except Exception as exc:  # noqa: BLE001
        return [
            "[lifecycle 복구] prose/receipt 기록 실패 — "
            f"{type(exc).__name__}: {exc}"
        ]

    _clear_pending_exact(sid, rid, tool_use_id, base_dir=base_dir)
    _clear_active_agent_if_matches(sid, agent, base_dir=base_dir)
    return [
        f"[lifecycle] {agent}{':' + mode if mode else ''} step이 "
        "자동 기록되었습니다. 별도 end-step 호출은 필요하지 않습니다."
    ]


def handle_posttooluse_failure_agent(
    stdin_data: Optional[Dict[str, Any]] = None,
    cc_pid: Optional[int] = None,
    *,
    base_dir: Optional[Path] = None,
) -> int:
    """PostToolUseFailure Agent — matching started step을 abort하고 복구 진단을 준다."""
    if stdin_data is None:
        try:
            raw = sys.stdin.read()
            stdin_data = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError):
            return 0
    if not isinstance(stdin_data, dict):
        return 0
    sid = _extract_sid(stdin_data)
    if not valid_session_id(sid):
        return 0
    rid = _resolve_rid(sid, cc_pid, base_dir=base_dir)
    tool_use_id = stdin_data.get("tool_use_id") or ""
    if not rid or not tool_use_id:
        return 0
    pending = _pending_agent_for_tool(
        sid, rid, tool_use_id, base_dir=base_dir
    )
    aborted = False
    agent = ""
    if isinstance(pending, dict):
        agent = normalize_agent_type(pending.get("sub_type") or "") or ""
        aborted = _abort_agent_step(
            sid,
            rid,
            pending,
            category="tool_failure",
            detail=str(stdin_data.get("error") or "Agent tool failed"),
            base_dir=base_dir,
        )
    _clear_pending_exact(sid, rid, tool_use_id, base_dir=base_dir)
    if agent:
        _clear_active_agent_if_matches(sid, agent, base_dir=base_dir)
    state = "step_aborted 기록" if aborted else "spawn 전 실패 또는 identity 불일치"
    _emit_hook_context(
        "PostToolUseFailure",
        [
            "[lifecycle 복구] Agent 실패로 step_completed를 기록하지 않았습니다. "
            f"{state}; run 상태와 오류를 확인한 뒤 같은 task를 재시도하세요."
        ],
    )
    return 0


def _pending_agent_for_agent_id(
    sid: str,
    rid: str,
    agent_id: str,
    *,
    base_dir: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        slot = live.get("active_runs", {}).get(rid, {})
        pending = slot.get("pending_agents", {}) if isinstance(slot, dict) else {}
        for record in pending.values() if isinstance(pending, dict) else ():
            if isinstance(record, dict) and record.get("agent_id") == agent_id:
                return dict(record)
    except Exception:  # noqa: BLE001 # nosec B110
        pass
    return None


def _record_subagent_stop(
    stdin_data: Dict[str, Any],
    sid: str,
    cc_pid: Optional[int],
    *,
    base_dir: Optional[Path] = None,
) -> None:
    """Record the spawned step from SubagentStop's final message (#1227).

    Asynchronous Agent launches never reach PostToolUse(completed), so this is
    their only completion point. Without ``last_assistant_message`` the step is
    left for PostToolUse rather than guessed.
    """
    agent_id = stdin_data.get("agent_id") or ""
    final_message = stdin_data.get("last_assistant_message")
    if not agent_id or not isinstance(final_message, str):
        return
    rid = _resolve_rid(sid, cc_pid, base_dir=base_dir)
    if not rid:
        return
    pending = _pending_agent_for_agent_id(sid, rid, agent_id, base_dir=base_dir)
    if pending is None:
        return
    for line in _finish_agent_step(sid, rid, pending, final_message, base_dir=base_dir):
        print(line, file=sys.stderr)


def handle_subagent_stop(
    stdin_data: Optional[Dict[str, Any]] = None,
    cc_pid: Optional[int] = None,
    *,
    base_dir: Optional[Path] = None,
) -> int:
    """SubagentStop 훅 — sub-agent 종료 시 live.json.active_agent 신뢰 clear (issue #598).

    PostToolUse Agent 매칭(취약 — 메인 ctx 에서 발화, agent_id 가 없을 수 있음)보다
    신뢰도 높은 SubagentStop(sub 종료 직발, agent_id+agent_type 동반)으로 단일 슬롯
    clear 를 승격한다. PostToolUse Agent 의 clear 는 그대로 유지 (이중 안전망, 멱등).

    match-guard: `live.active_agent == payload agent_type` 일 때만 clear — 동시
    sub-agent 환경에서 다른 agent 의 슬롯을 오클리어하지 않는다. agent_type이
    없으면 소유자를 확인할 수 없으므로 clear하지 않는다.

    차단 권한 사용 안 함 — 항상 `exit 0`. SubagentStop 에 `stop_hook_active` 가
    없고 본 핸들러는 block(decision) 도 안 쓰므로 무한 루프 무관.
    """
    if stdin_data is None:
        try:
            raw = sys.stdin.read()
            stdin_data = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError):
            return 0

    if not isinstance(stdin_data, dict):
        return 0

    sid = _extract_sid(stdin_data)
    if not valid_session_id(sid):
        return 0

    _record_subagent_stop(stdin_data, sid, cc_pid, base_dir=base_dir)

    # issue #598 — namespaced(`dcness:build-worker`) 정규화 후 match-guard 비교.
    agent_type = normalize_agent_type(stdin_data.get("agent_type", "") or "") or ""
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        active_agent = live.get("active_agent") or ""
        if not active_agent:
            return 0  # 이미 clear됨 (PostToolUse Agent 선처리 / sub 아님) — noop
        # match-guard — agent_type 있으면 일치할 때만 clear. 부재 시 best-effort.
        # 양쪽 모두 정규화해 namespaced 표기 불일치로 인한 미clear 방지.
        if not agent_type:
            return 0
        if (normalize_agent_type(active_agent) or "") != agent_type:
            return 0
        transition(sid, "active_agent_set", base_dir=base_dir, agent=None)
    except (OSError, ValueError):
        pass  # clear 실패해도 sub 종료엔 영향 X (PostToolUse Agent 가 백업 clear)
    return 0


def _read_or_empty(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8") if path.exists() else ""
    except OSError:
        return ""


def _current_step_chain_state(
    sid: str,
    rid: str,
    *,
    base_dir: Optional[Path] = None,
) -> Optional[str]:
    """chain 이 현재 run 의 build-worker step 에 기록한 story-run state 경로. 없으면 None."""
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        active = live.get("active_runs", {}) if isinstance(live, dict) else {}
        slot = active.get(rid, {}) if isinstance(active, dict) else {}
        current = slot.get("current_step") if isinstance(slot, dict) else None
    except (OSError, ValueError):
        return None
    if not isinstance(current, dict) or current.get("agent") != "build-worker":
        return None
    state = current.get("chain_state")
    return state if isinstance(state, str) and state else None


def _run_design_doc_exists(
    sid: str,
    rid: str,
    *,
    base_dir: Optional[Path] = None,
) -> bool:
    """현재 run 슬롯에 기록된 design_doc 이 디스크에 실존하는지 (#701).

    begin-run `--design-doc` 으로 기록된 머지된 설계 문서는 build-worker gate 의
    같은-run module-architect PASS 등가 사전 조건 증거다. 경로 규약 검증은
    기록 시점(run_started transition fail-fast)에 끝났고, 여기서는 실존만 재확인한다 (기록
    후 삭제 방어). 기록 부재 / state 읽기 실패는 종전과 동일하게 차단 측
    (fail-strict).
    """
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        active = live.get("active_runs", {}) if isinstance(live, dict) else {}
        slot = active.get(rid, {}) if isinstance(active, dict) else {}
        doc = slot.get("design_doc") if isinstance(slot, dict) else None
        if not isinstance(doc, str) or not doc:
            return False
        return Path(doc).is_file()
    except (OSError, ValueError):
        return False


def _run_lane(
    sid: str,
    rid: str,
    *,
    base_dir: Optional[Path] = None,
) -> Optional[str]:
    """현재 run 슬롯에 기록된 lane(설계도 유무) 반환 (#714).

    /impl 2축 모델의 lane 은 begin-run `--lane lite|standard` 로 run 슬롯에
    기록된다. implementation gate 는 lane="lite"(설계도 없는 direct 경로) 를 설계 산출물
    사전 조건 면제 신호로 인정한다. 기록 부재 / state 읽기 실패는 None 반환 →
    종전 차단 경로(설계 산출물 요구)로 떨어진다 (면제 누수 차단, fail-strict).
    """
    try:
        live = read_live(sid, base_dir=base_dir) or {}
        active = live.get("active_runs", {}) if isinstance(live, dict) else {}
        slot = active.get(rid, {}) if isinstance(active, dict) else {}
        lane = slot.get("lane") if isinstance(slot, dict) else None
        return lane if isinstance(lane, str) else None
    except (OSError, ValueError):
        return None


# ── Stop hook (issue #382) ────────────────────────────────────────────


def handle_stop(
    stdin_data: Optional[Dict[str, Any]] = None,
    cc_pid: Optional[int] = None,
    *,
    base_dir: Optional[Path] = None,
    close_run: bool = False,
) -> int:
    """Stop hook — 메인 응답 종료 시 열린 run 의 end-run 누락을 안내한다.

    배경 (issue #382): /impl / /impl-loop / /design 등 loop run
    종료 후 메인 Claude 가 `end-run` 까먹는 회귀 반복 발생. loop-procedure.md 의
    end-run 호출 prose 의무로는 본능 (PR merge 후 "작업 끝" 인지) 패배.

    Stop hook 으로 *코드 강제 승격*:
    1. stop_hook_active=true → 무한 루프 방지, skip
    2. active_runs[rid] 슬롯 부재 또는 completed_at(end-run 완료) → skip. finalized-only
       상태는 run_finished 가 없으면 end-run 후보로 유지하고, run_finished 가 있으면
       이미 종료로 skip
    3. live.json.current_step 이 마지막 step 이후 새 begin-step 을 가리키면
       진행 중 → skip. 새 begin-step 판정은 begin 당시 step_completed 개수와
       현재 개수의 짝으로 확인한다.
    4. 위 모두 통과 → run 을 닫지 않고 end-run 누락 안내만 stderr 에 남긴다.
       예전에는 여기서 end-run 을 자동 호출했다. 턴 종료가 PR 마감 전(머지 승인·CI 대기)인
       경우가 많아, run 이 먼저 닫히고 뒤의 재검증·커밋이 run 기록 밖에 남는 일이 실측됐다.

    중간 step 이 통과한 뒤 다음 step 에 들어가지 않은 상태로 Stop 을 받으면 run 을 열어 둔다.
    메인에 계속 진행을 요구하지 않고 end-run 누락 안내도 하지 않는다. 다음 step 이 사용자 확인인
    흐름에서 run 이 닫히면 이후 begin-step 이 실패하기 때문이다. 마감 검증 순서(리뷰 통과 뒤
    같은 commit 에서 제품 검수 통과)를 지키지 않은 run 도 block 없이 열어 둔다
    (`_holds_auto_end_run`).

    review.md 본문 echo 는 *기존 prose 의무* (loop-procedure.md 의 Step 8 review 결과 인지 +
    run-review.md 의 Step 1 리포트 출력 + commands/impl.md 의 종료 조건) 에 의존.

    return: 항상 0 (block 쓴 경우에도 0 — CC 가 stdout JSON 으로 block 분기 인식).
    """
    if stdin_data is None:
        try:
            raw = sys.stdin.read()
            stdin_data = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError):
            return 0

    if not isinstance(stdin_data, dict):
        return 0

    # 무한 루프 가드 (Claude Code 공식 docs §"Stop hook runs forever")
    if stdin_data.get("stop_hook_active"):
        return 0

    # 지연 import — session_state 가 무거움
    try:
        from harness.session_state import read_live
        from harness.ledger import read_step_completed
        from harness.session_state_cli import _cli_end_run
    except Exception:
        return 0

    # Stop: 대상 run 은 훅 입력의 세션 id 와 메인 프로세스가 begin-run 으로 남긴 run 매핑으로만
    # 정한다. 열린 run 을 탐색해 고르거나 환경변수의 다른 세션 run 을 보지 않는다 (#1397).
    # SessionEnd: 그 세션에서 더 할 작업이 없으므로 그 세션의 열린 run 을 모두 본다.
    # 같은 세션에서 run 을 여러 개 열면 메인 매핑은 마지막 run 만 가리키기 때문이다.
    sid = _extract_sid(stdin_data)
    if not valid_session_id(sid):
        return 0
    if not close_run and (cc_pid is None or not valid_cc_pid(cc_pid)):
        return 0
    try:
        live = read_live(sid, base_dir=base_dir) if base_dir else read_live(sid)
    except Exception:
        return 0
    if not live:
        return 0
    active = live.get("active_runs", {}) if isinstance(live, dict) else {}
    if not isinstance(active, dict):
        return 0
    if close_run:
        rids = [rid for rid in list(active) if isinstance(rid, str)]
    elif cc_pid is not None:
        rid = read_pid_current_run(cc_pid, base_dir=base_dir)
        rids = [rid] if rid else []
    else:
        return 0

    for rid in rids:
        if not _run_is_closable(sid, rid, active, read_step_completed, base_dir=base_dir):
            continue
        if not close_run:
            # 턴 종료는 PR 마감을 뜻하지 않는다. 리뷰 통과 뒤 머지 승인 대기·CI 대기 중에
            # 닫으면 이후 재검증과 커밋이 run 기록 밖에 남는다. 이 기록은 디버그 로그에만
            # 남고 메인에게 전달되지 않는다. 메인은 다음 begin-run 안내로 열린 run 을 본다.
            print(
                f"[stop-hook] run {rid} 이 열려 있고 end-run 을 아직 호출하지 않았습니다.",
                file=sys.stderr,
            )
            continue
        # 세션 종료 — 메인이 잊은 run 을 닫는다.
        saved_env = {key: os.environ.get(key) for key in ("DCNESS_SESSION_ID", "DCNESS_RUN_ID")}
        try:
            import argparse as _ap
            os.environ["DCNESS_SESSION_ID"] = sid
            os.environ["DCNESS_RUN_ID"] = rid
            _cli_end_run(_ap.Namespace())
            print(f"[session-end] run {rid} end-run 호출", file=sys.stderr)
        except Exception as exc:
            print(f"[session-end] run {rid} end-run FAIL — {exc}", file=sys.stderr)
        finally:
            for key, value in saved_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
    return 0


def _run_is_closable(
    sid: str,
    rid: str,
    active: Dict[str, Any],
    read_step_completed: Any,
    *,
    base_dir: Optional[Path],
) -> bool:
    """run 을 지금 닫을 수 있는지 판정한다. 진행 중·이미 닫힘·마감 순서 미충족이면 False."""
    slot = active.get(rid)
    if not isinstance(slot, dict):
        return False  # begin-run 미호출
    if slot.get("completed_at"):
        # end-run 으로 이미 닫힌 run. 종료 뒤 같은 run 에 쌓인 추가 검증 기록은 판정하지 않는다.
        return False
    if slot.get("finalized_at"):
        # 이슈 #587 — finalize-run 됐어도 run_finished 가 없으면 run-review 목록에서 안 보인다.
        # ledger 에 run_finished 가 이미 있으면 닫힌 것, 없으면 닫을 대상이다.
        try:
            _ev = read_events(sid, rid, base_dir=base_dir)
            if any(e.get("event") == "run_finished" for e in _ev):
                return False
        except Exception:
            return False  # 판정 실패 시 보수적으로 skip
    # end-step 완료 매칭 검사 (false positive 회피)
    # begin-step 은 current_step.steps_count_at_begin 에 당시 완료 step 개수를 기록한다.
    # 이 값이 현재 완료 step 개수 이상이면 해당 begin-step 이 아직 end-step 으로
    # 닫히지 않은 상태다 (#1035).
    try:
        steps = read_step_completed(sid, rid, base_dir=base_dir)
    except Exception:
        return False
    if not steps:
        return False  # step 0개 — begin-step 안 부른 상태
    last = steps[-1]
    cur_step = slot.get("current_step")
    if isinstance(cur_step, dict):
        steps_count_at_begin = _step_count_or_none(cur_step.get("steps_count_at_begin"))
        if steps_count_at_begin is None:
            return False  # 현재 schema가 아닌 슬롯은 닫지 않음
        if steps_count_at_begin >= len(steps):
            return False  # begin-step 후 end-step 미호출 — 진행 중
    # 마감 검증 순서 미충족이나 중간 step 통과 시 run 을 열어 둔다.
    return not _holds_auto_end_run(
        sid=sid, rid=rid, slot=slot, active=active,
        last_agent=last.get("agent"), last_mode=last.get("mode"),
        base_dir=base_dir,
    )

def handle_session_end(
    stdin_data: Optional[Dict[str, Any]] = None,
    *,
    cc_pid: Optional[int] = None,
    base_dir: Optional[Path] = None,
) -> int:
    """SessionEnd hook — 세션이 끝날 때 그 세션 메인이 연 run 을 닫는다.

    Stop 훅과 같은 대상·보류 판정을 쓰되, 닫을 수 있는 run 은 실제로 end-run 한다.
    진행 중인 step 이 있거나 마감 검증 순서를 지키지 않은 run 은 열어 둔다.
    """
    return handle_stop(stdin_data, cc_pid=cc_pid, base_dir=base_dir, close_run=True)


# 중간 step 의 통과 결론 — run 이 다음 step 으로 이어지므로 end-run 누락 안내를 보류한다.
_CONTINUE_ENUMS: frozenset[str] = frozenset({
    "PASS", "UX_FLOW_READY", "UX_FLOW_PATCHED", "UX_REFINE_READY",
    # build-worker 검증 실행 불가 — 메인 게이트 대행이 MUST 인 결론. 누락 시 메인 침묵
    # Stop 에서 auto end-run 으로 run 이 대행 없이 닫힌다 (#705 리뷰 — impl-loop-routing 짝).
    "VALIDATION_BLOCKED",
})
# 종료 agent — 본 agent 의 PASS는 run 끝 = end-run 누락 안내 대상.
_TERMINAL_AGENTS: frozenset[str] = frozenset({"impl-validator"})


def _current_tracked_candidate(
    candidate_root: str,
) -> Optional[tuple[str, str, bool]]:
    """Return HEAD/tree/clean from the workspace frozen by ``begin-step``."""
    root = Path(candidate_root)
    if not root.is_absolute():
        return None
    commands = (
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
        ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        ["git", "-C", str(root), "rev-parse", "HEAD^{tree}"],
    )
    results = []
    try:
        for command in commands:
            results.append(
                subprocess.run(  # nosec B603, B607
                    command,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=5,
                )
            )
    except (OSError, subprocess.SubprocessError):
        return None
    if any(result.returncode != 0 for result in results):
        return None
    top_level, status, head, tree = results
    try:
        resolved_top_level = Path(top_level.stdout.strip()).resolve()
        resolved_root = root.resolve()
    except (OSError, RuntimeError):
        return None
    if resolved_top_level != resolved_root:
        return None
    return head.stdout.strip(), tree.stdout.strip(), not status.stdout.strip()


def _merged_after_close_receipts(
    sid: str, rid: str, frozen_head: str, *, base_dir: Optional[Path]
) -> bool:
    """Return True when ``pr_merged`` of ``frozen_head`` follows the last acceptance receipt."""
    try:
        from harness.ledger import read_events

        events = read_events(sid, rid, base_dir=base_dir)
    except Exception:
        return False
    acceptance_index = max(
        (
            index
            for index, event in enumerate(events)
            if event.get("event") == "step_completed"
            and event.get("agent") == "product-acceptance"
            and event.get("mode") in {"STORY_ACCEPTANCE", "EPIC_ACCEPTANCE"}
        ),
        default=None,
    )
    if acceptance_index is None:
        return False
    return any(
        event.get("event") == "pr_merged" and event.get("head_sha") == frozen_head
        for event in events[acceptance_index + 1 :]
    )


def _receipt_label(step: Dict[str, Any]) -> str:
    mode = step.get("mode")
    return f"{step.get('agent')}{'/' + str(mode) if mode else ''}"


def _close_validation_sequence_status(
    sid: str,
    rid: str,
    *,
    base_dir: Optional[Path],
) -> Optional[tuple[str, str]]:
    """Return the frozen close-sequence status when candidate receipts exist.

    ``None`` preserves compatibility with runs created before candidate identity
    was recorded. New close sequences are terminal only when the latest validator
    and acceptance receipts refer to the same non-empty HEAD/tree/workspace
    root and both prose conclusions are PASS.

    A run marked ``acceptance_required`` is a close run, so missing identity is
    reported instead of silently passing — and it is reported distinctly from an
    actual mismatch, because the two have different causes and different fixes.
    """
    try:
        from harness.ledger import read_step_completed

        steps = read_step_completed(sid, rid, base_dir=base_dir)
    except Exception:
        return None

    closing_run = False
    try:
        slot = (read_live(sid, base_dir=base_dir) or {}).get("active_runs", {}).get(rid)
        closing_run = isinstance(slot, dict) and slot.get("acceptance_required") is True
    except Exception:  # nosec B110
        closing_run = False

    validator = next(
        (
            step
            for step in reversed(steps)
            if step.get("agent") == "impl-validator" and step.get("mode") is None
        ),
        None,
    )
    acceptance = next(
        (
            step
            for step in reversed(steps)
            if step.get("agent") == "product-acceptance"
            and step.get("mode") in {"STORY_ACCEPTANCE", "EPIC_ACCEPTANCE"}
        ),
        None,
    )
    receipts = tuple(
        step for step in (validator, acceptance) if isinstance(step, dict)
    )
    has_identity = any(
        step.get("candidate_head")
        or step.get("candidate_tree")
        or step.get("candidate_root")
        for step in receipts
    )
    if not has_identity and not closing_run:
        return None
    if not isinstance(validator, dict):
        return (
            "validator_missing",
            "frozen validation sequence required next receipt missing: impl-validator",
        )

    # 같은 run 에 시작 기록이 없는 완료 기록은 마감 판정 증거로 쓰지 않는다.
    # 시작과 완료가 서로 다른 run 에 나뉘면 그 receipt 의 candidate 를 신뢰할 수 없다.
    try:
        started = {
            (event.get("agent"), event.get("mode"))
            for event in read_events(sid, rid, base_dir=base_dir)
            if event.get("event") == "step_started"
        }
    except Exception:  # nosec B110
        started = None
    if started is not None:
        orphans = [
            _receipt_label(step)
            for step in receipts
            if (step.get("agent"), step.get("mode")) not in started
        ]
        if orphans:
            return (
                "receipt_start_missing",
                "close receipts without a matching step_started in this run are not "
                f"close evidence: {', '.join(orphans)}",
            )

    def conclusion_for(step: dict) -> Optional[str]:
        prose_file = step.get("prose_file")
        try:
            prose = Path(str(prose_file)).read_text(
                encoding="utf-8", errors="ignore"
            )
        except OSError:
            return None
        from harness.report_conclusion import parse_report
        result = parse_report(prose, agent=step.get("agent"))
        return result.conclusion or result.error

    validator_conclusion = conclusion_for(validator)
    if validator_conclusion != "PASS":
        return (
            "validator_failed",
            "holistic impl-validator is not terminal PASS: "
            f"{validator_conclusion or '결론 없음'} (prose: {validator.get('prose_file')})",
        )
    if not isinstance(acceptance, dict):
        return (
            "acceptance_missing",
            "frozen validation sequence required next receipt missing: "
            "product-acceptance",
        )

    def identity_of(step: dict) -> tuple[Any, Any, Any]:
        return (
            step.get("candidate_head"),
            step.get("candidate_tree"),
            step.get("candidate_root"),
        )

    # 부분 기록도 미기록으로 본다. 불일치 진단은 양쪽 식별자가 온전할 때만 쓰며,
    # 그래야 "서로 다른 트리를 평가했다" 는 진단이 실제 그 경우만 가리킨다.
    incomplete = [
        _receipt_label(step)
        for step in (validator, acceptance)
        if not all(isinstance(value, str) and value for value in identity_of(step))
    ]
    if incomplete:
        return (
            "receipt_identity_unrecorded",
            "close receipts have no complete candidate HEAD/tree/workspace recorded: "
            f"{', '.join(incomplete)} — reopen the review and acceptance steps on a "
            "run started with --acceptance-required so begin-step freezes the candidate",
        )

    identity = identity_of(validator)
    if identity != identity_of(acceptance):
        return (
            "receipt_mismatch",
            "validator and acceptance candidate HEAD/tree/workspace receipts "
            "do not match",
        )
    acceptance_conclusion = conclusion_for(acceptance)
    if acceptance_conclusion != "PASS":
        return (
            "acceptance_failed",
            "product-acceptance is not terminal PASS: "
            f"{acceptance_conclusion or '결론 없음'} (prose: {acceptance.get('prose_file')})",
        )

    frozen_head = cast(str, identity[0])
    frozen_tree = cast(str, identity[1])
    frozen_root = cast(str, identity[2])
    current = _current_tracked_candidate(frozen_root)
    if current is None:
        # pr-finalize 는 merge 뒤 feature worktree 를 지운다. 두 receipt 뒤에 기록된
        # pr_merged 의 merge head 가 고정한 candidate HEAD 와 같으면 검증한 commit 이
        # 그대로 merge 된 것이므로, 지워진 worktree 를 다시 확인하지 않고 닫는다.
        # 경로가 남아 있으면 probe 실패로 그대로 본다.
        if not Path(frozen_root).exists() and _merged_after_close_receipts(
            sid, rid, frozen_head, base_dir=base_dir
        ):
            return ("pass", "frozen candidate merged; workspace removed after merge")
        return (
            "workspace_unverified",
            "frozen candidate workspace identity could not be confirmed",
        )
    current_head, current_tree, tracked_clean = current
    if not tracked_clean or (current_head, current_tree) != (
        frozen_head,
        frozen_tree,
    ):
        return (
            "current_drift",
            "current tracked HEAD/tree changed after validation sequence freeze",
        )
    return ("pass", "same frozen candidate; both terminal PASS")


def _holds_auto_end_run(
    *,
    sid: str,
    rid: str,
    slot: Dict[str, Any],
    active: Dict[str, Any],
    last_agent: Optional[str],
    last_mode: Optional[str],
    base_dir: Optional[Path],
) -> bool:
    """Stop 시점에 end-run 누락 안내를 보류해야 하는지 판정한다.

    1. 마감 검증 순서(close validation sequence)를 지키지 않은 run 은 block 없이 보류한다.
       run 을 닫지 않는 것으로 순서는 보호되고, 진단은 stderr 에만 남긴다.
    2. 마지막 step 이 종료 agent 가 아니고 결론이 다음 step 진입 가능 enum 이면 아무것도
       출력하지 않고 보류한다. 메인이 사용자 답을 기다리며 멈춘 것일 수 있다.

    반환:
        True  — 안내 보류. 호출자는 return 0.
        False — 호출자는 end-run 누락 안내를 남긴다.
    """
    if not last_agent:
        return False
    close_sequence = _close_validation_sequence_status(
        sid, rid, base_dir=base_dir
    )
    if close_sequence is not None:
        status, detail = close_sequence
        if status == "pass":
            return False
        # run 을 닫지 않는 것만으로 마감 순서는 보호된다. 메인이 사용자 결정을 기다리며
        # 멈춘 턴일 수 있으므로 block 으로 추가 턴을 만들지 않고 진단만 stderr 에 남긴다.
        # 다음 행동은 메인이 판정 prose 와 마감 절차 문서를 읽고 정한다.
        print(
            "[stop-hook] close validation sequence 미충족 — "
            f"{detail}. 마감 조건(같은 candidate 에서 impl-validator PASS 뒤 "
            "product-acceptance PASS)이 충족되지 않아 run 을 열어 둡니다. "
            f"(판정 대상 session={sid}, run={rid})",
            file=sys.stderr,
        )
        return True
    from harness import ledger
    from harness.report_conclusion import parse_report

    receipts = ledger.read_step_completed(sid, rid, base_dir=base_dir)
    if receipts:
        prose_path = Path(str(receipts[-1].get("prose_file")))
    else:
        mode_suffix = f"-{last_mode}" if last_mode else ""
        prose_path = Path(str(slot.get("run_dir") or "")) / f"{last_agent}{mode_suffix}.md"
    result = parse_report(_read_or_empty(prose_path), agent=last_agent)
    if result.error:
        print(json.dumps({"decision": "block", "reason": result.error}))
        return True
    # 종료 agent 의 통과는 run 끝이다. 단 CODEBASE_SANITY 와 마감 검수 대상 run 의
    # impl-validator 는 다음 검증 step 이 남아 있어 종료로 보지 않는다.
    if (
        last_agent in _TERMINAL_AGENTS
        and last_mode != "CODEBASE_SANITY"
        and slot.get("acceptance_required") is not True
        and result.conclusion == "PASS"
    ):
        return False
    # 종료 agent 의 PASS 가 아닌 결론(FAIL 등)은 같은 run 에서 재작업을 이어가도록 열어 둔다.
    if last_agent in _TERMINAL_AGENTS:
        return True
    return result.conclusion in _CONTINUE_ENUMS


# ── CLI 진입점 (bash 훅 → python -m harness.hooks <subcommand>) ─────


def _main(argv: Optional[list] = None) -> int:
    import argparse
    import os

    parser = argparse.ArgumentParser(
        prog="python3 -m harness.hooks",
        description="dcNess Claude Code 훅 진입점",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ss = sub.add_parser("session-start", help="SessionStart 훅 처리")
    p_ss.add_argument("--cc-pid", type=int, default=None)

    p_ag = sub.add_parser("pretooluse-agent", help="PreToolUse Agent 훅 처리")
    p_ag.add_argument("--cc-pid", type=int, default=None)

    p_fo = sub.add_parser("pretooluse-file-op",
                          help="PreToolUse Edit/Write/Read/Bash agent_boundary 강제")
    p_fo.add_argument("--cc-pid", type=int, default=None)

    p_pa = sub.add_parser("posttooluse-agent",
                          help="PostToolUse Agent — foreground lifecycle 완료")
    p_pa.add_argument("--cc-pid", type=int, default=None)

    p_paf = sub.add_parser(
        "posttooluse-failure-agent",
        help="PostToolUseFailure Agent — lifecycle abort/복구 진단",
    )
    p_paf.add_argument("--cc-pid", type=int, default=None)

    p_sast = sub.add_parser(
        "subagent-start",
        help="SubagentStart 훅 — actual spawn lifecycle 시작",
    )
    p_sast.add_argument("--cc-pid", type=int, default=None)

    p_se = sub.add_parser("session-end", help="SessionEnd 훅 — 세션 종료 시 열린 run 종료")
    p_se.add_argument("--cc-pid", type=int, default=None)

    p_st = sub.add_parser("stop",
                          help="Stop 훅 — 메인 응답 종료 시 end-run 누락 안내")
    p_st.add_argument("--cc-pid", type=int, default=None)

    p_sas = sub.add_parser("subagent-stop",
                           help="SubagentStop 훅 — sub 종료 시 active_agent clear (issue #598)")
    p_sas.add_argument("--cc-pid", type=int, default=None)

    args = parser.parse_args(argv)

    # cc_pid 미명시 시 PPID 사용 (bash 훅 의 PPID = CC main)
    cc_pid = args.cc_pid if args.cc_pid is not None else os.getppid()

    # #597 codex P2 (round5) — fail-open 보장:
    # PreToolUse blocking hook 은 *정책 위반* 일 때만 process exit 2 (wrapper 차단 신호).
    # handler 가 return 1 (정책 위반) → exit 2. handler 내부 예외 (import 외 런타임) → exit 0 (fail-open).
    # 이로써 RC=2=정책차단 / RC=0=allow·fail-open / RC=1(파이썬 크래시·import 실패)=wrapper 가 fail-open.
    # (과거엔 정책위반·크래시 모두 RC=1 이라, wrapper 가 둘 다 exit 2 로 과차단했음 — hook 버그가 전 호출 차단.)
    blocking = args.cmd in ("pretooluse-agent", "pretooluse-file-op")
    try:
        if args.cmd == "session-start":
            rc = handle_session_start(cc_pid=cc_pid)
        elif args.cmd == "pretooluse-agent":
            rc = handle_pretooluse_agent(cc_pid=cc_pid)
        elif args.cmd == "pretooluse-file-op":
            rc = handle_pretooluse_file_op(cc_pid=cc_pid)
        elif args.cmd == "posttooluse-agent":
            rc = handle_posttooluse_agent(cc_pid=cc_pid)
        elif args.cmd == "posttooluse-failure-agent":
            rc = handle_posttooluse_failure_agent(cc_pid=cc_pid)
        elif args.cmd == "subagent-start":
            rc = handle_subagent_start(cc_pid=cc_pid)
        elif args.cmd == "stop":
            rc = handle_stop(cc_pid=cc_pid)
        elif args.cmd == "session-end":
            rc = handle_session_end(cc_pid=cc_pid)
        elif args.cmd == "subagent-stop":
            rc = handle_subagent_stop(cc_pid=args.cc_pid)
        else:
            rc = 0
    except Exception as exc:  # noqa: BLE001 — hook 버그가 도구 호출을 과차단하지 않게 fail-open
        import traceback
        traceback.print_exc()
        if is_project_active():
            _record_fail_open_safe(
                args.cmd,
                "handler_exception",
                f"{type(exc).__name__}: {exc}",
            )
        return 0
    # 정책 위반(rc==1)은 blocking hook 에서만 exit 2. 그 외(비-blocking / allow) 는 0.
    if blocking and rc == 1:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(_main())
