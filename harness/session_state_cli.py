"""CLI handlers for ``python3 -m harness.session_state``."""
from __future__ import annotations

import importlib
import json
import shlex
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any, Dict, Optional

def _parent_state_module():
    module = sys.modules.get("harness.session_state")
    if module is not None and hasattr(module, "read_live"):
        return module
    main = sys.modules.get("__main__")
    if main is not None and hasattr(main, "read_live"):
        return main
    import harness.session_state as module

    return module


_state = _parent_state_module()
_PPID_LOOKUP_TIMEOUT_SEC = _state._PPID_LOOKUP_TIMEOUT_SEC
_VALID_DESIGN_STAGES = _state._VALID_DESIGN_STAGES
_VALID_LANES = _state._VALID_LANES
_clear_default_base_cache = _state._clear_default_base_cache
_default_base = _state._default_base
_now_iso = _state._now_iso
_resolve_state_root_for_cwd = _state._resolve_state_root_for_cwd
_validate_design_doc = _state._validate_design_doc
auto_detect_run_id = _state.auto_detect_run_id
auto_detect_session_id = _state.auto_detect_session_id
clear_pid_current_run = _state.clear_pid_current_run
current_session_id = _state.current_session_id
diagnose_sid_rid_resolution = _state.diagnose_sid_rid_resolution
evaluate_order_gate_for_step = _state.evaluate_order_gate_for_step
format_open_run_candidates = _state.format_open_run_candidates
generate_run_id = _state.generate_run_id
get_cc_pid_via_ppid_chain = _state.get_cc_pid_via_ppid_chain
journey_deferred = _state.journey_deferred
read_live = _state.read_live
read_pid_current_run = _state.read_pid_current_run
run_dir = _state.run_dir
StateFormatError = _state.StateFormatError
session_dir = _state.session_dir
transition = _state.transition
valid_cc_pid = _state.valid_cc_pid
valid_session_id = _state.valid_session_id
write_pid_current_run = _state.write_pid_current_run
write_pid_session = _state.write_pid_session
_activation = importlib.import_module("harness.session_state_activation")
disable_project = _activation.disable_project
enable_project = _activation.enable_project
is_project_active = _activation.is_project_active
_resolve_project_root = _activation._resolve_project_root
whitelist_path = _activation.whitelist_path

_fail_open = importlib.import_module("harness.session_state_fail_open")
collect_fail_open_summary = _fail_open.collect_fail_open_summary
format_fail_open_warning = _fail_open.format_fail_open_warning
record_fail_open_event = _fail_open.record_fail_open_event

_status = importlib.import_module("harness.session_state_status")
collect_status_diagnostics = _status.collect_status_diagnostics
format_status_report = _status.format_status_report
_is_self_repo = _status._is_self_repo

# peer parallelism (wave board + merge lock) handlers live in a cohesive
# sibling module; import them here because this dispatcher owns the CLI parser.
from harness.session_state_cli_wave import (  # noqa: E402
    _cli_merge_lock as _cli_merge_lock,
    _cli_normalize_scope as _cli_normalize_scope,
    _cli_wave_claim as _cli_wave_claim,
    _cli_wave_heartbeat as _cli_wave_heartbeat,
    _cli_wave_plan as _cli_wave_plan,
    _cli_wave_reclaim as _cli_wave_reclaim,
    _cli_wave_release as _cli_wave_release,
    _cli_wave_status as _cli_wave_status,
    _current_branch_fallback as _current_branch_fallback,
    _current_merge_lock as _current_merge_lock,
    _current_wave_board as _current_wave_board,
    _json_stdout as _json_stdout,
    _merge_order_base_ref as _merge_order_base_ref,
    _repo_root_from_state_root as _repo_root_from_state_root,
)

# step completion + run finalization handlers live in a cohesive sibling
# module; import them here because _cli_end_run and the parser dispatch to them.
from harness.session_state_cli_finalize import (  # noqa: E402
    _YOLO_FALLBACKS as _YOLO_FALLBACKS,
    _append_step_status as _append_step_status,
    _cli_auto_resolve as _cli_auto_resolve,
    _cli_end_step as _cli_end_step,
    _cli_finalize_run as _cli_finalize_run,
    _extract_prose_summary as _extract_prose_summary,
    _find_prose_fallback as _find_prose_fallback,
    _latest_step_per_role as _latest_step_per_role,
    _record_design_run_if_applicable as _record_design_run_if_applicable,
)

# ── CLI (python3 -m harness.session_state <subcommand>) ─────────────

def _cli_init_session(args: Any) -> int:
    """SessionStart 훅이 호출. by-pid 작성 + live.json 초기화."""
    if not valid_session_id(args.sid):
        print(f"[session_state] invalid sid: {args.sid!r}", file=sys.stderr)
        return 1
    if not valid_cc_pid(args.cc_pid):
        print(f"[session_state] invalid cc_pid: {args.cc_pid!r}", file=sys.stderr)
        return 1
    write_pid_session(args.cc_pid, args.sid)
    if not read_live(args.sid):
        transition(args.sid, "session_initialized")
    return 0


def _cli_begin_run(args: Any) -> int:
    """sid auto-detect → rid 생성 → run_started transition + by-pid-current-run."""
    sid = auto_detect_session_id()
    if not sid:
        print(diagnose_sid_rid_resolution(mode="sid"), file=sys.stderr)
        return 1
    rid = generate_run_id()
    issue_num = args.issue_num if args.issue_num is not None else None
    design_doc = getattr(args, "design_doc", None)
    lane = getattr(args, "lane", None)
    stage = getattr(args, "stage", None)
    acceptance_required = bool(getattr(args, "acceptance_required", False))
    # 새 run 을 열어도 같은 세션의 이전 run 은 닫히지 않는다. 메인이 판단하도록 사실만 보여 준다.
    try:
        open_runs = format_open_run_candidates(session_id=sid)
    except Exception:  # nosec B110 — 안내 출력 실패가 run 시작을 막지 않는다
        open_runs = ""
    if open_runs:
        helper = Path(__file__).resolve().parents[1] / "scripts" / "dcness-helper"
        print(
            "[begin-run] 이 세션에 아직 열린 run 이 있음. 새 run 을 열어도 닫히지 않음:\n"
            f"{open_runs}\n"
            "더 쓰지 않는 run 은 닫음: "
            f"cd {shlex.quote(str(Path.cwd()))} && "
            f"DCNESS_SESSION_ID={sid} DCNESS_RUN_ID=<rid> {shlex.quote(str(helper))} end-run",
            file=sys.stderr,
        )
    try:
        transition(
            sid, "run_started", run_id=rid, entry_point=args.entry_point,
            issue_num=issue_num, design_doc=design_doc, lane=lane, stage=stage,
            acceptance_required=acceptance_required,
        )
    except ValueError as exc:
        print(f"[begin-run] FAIL — {exc}", file=sys.stderr)
        return 1
    cc_pid = get_cc_pid_via_ppid_chain()
    if cc_pid is not None:
        write_pid_current_run(cc_pid, rid)
    print(rid)
    return 0


def _cli_end_run(args: Any) -> int:
    """sid+rid auto-detect → run_completed transition + clear by-pid-current-run."""
    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
        return 1

    # finalize-run 미호출 시 자동 실행 — 모델이 Step 7 건너뛴 경우 안전망.
    try:
        import argparse as _ap
        _live = read_live(sid)
        _active = _live.get("active_runs", {}) if _live else {}
        _slot = _active.get(rid, {}) if isinstance(_active, dict) else {}
        if not _slot.get("finalized_at"):
            print(
                "[session_state] finalize-run 미호출 감지 — auto-running finalize-run --auto-review",
                file=sys.stderr,
            )
            _fake = _ap.Namespace(
                expected_steps=None,
                auto_review=True,
            )
            _cli_finalize_run(_fake)
    except Exception as exc:
        print(f"[session_state] end-run finalize guard FAIL — {exc}", file=sys.stderr)

    transition(sid, "run_completed", run_id=rid)
    _record_design_run_if_applicable(sid, rid)
    try:
        warning = format_fail_open_warning(collect_fail_open_summary(cwd=Path.cwd()))
        if warning:
            print(warning, file=sys.stderr)
    except Exception:  # nosec B110
        pass
    # 호출 프로세스의 현재 run 매핑은 방금 닫은 run 을 가리킬 때만 지운다. DCNESS_RUN_ID 로
    # 다른 run 을 닫을 때 호출자가 begin-run 으로 연 run 의 매핑을 지우지 않는다 (#1397).
    cc_pid = get_cc_pid_via_ppid_chain()
    if cc_pid is not None and read_pid_current_run(cc_pid) == rid:
        clear_pid_current_run(cc_pid)
    return 0


def _cli_journey_deferred(args: Any) -> int:
    """issue #1224 — 검수 분리 결정을 run 상태에 기록하고 조회한다.

    환경 미충족으로 자동 검수 여정을 분리하기로 한 결정은 마감 게이트와
    product-acceptance 의 판정 입력이다. 대화 맥락에만 두면 세션이 바뀔 때
    유실되고, 실행된 적 없는 여정이 덮는 수용 기준을 통과한 것으로 취급돼
    이슈가 조용히 잘못 닫힌다.

    Usage:
        dcness-helper journey-deferred record --journey-id <id> [--journey-id <id> ...]
        dcness-helper journey-deferred list

    Exit codes:
        0 — 정상. `list` 는 JSON 배열을 stdout 으로 낸다 (기록 없으면 `[]`).
        1 — sid/rid 미해결 또는 run 상태를 읽을 수 없음. 빈 목록과 구분된다.
    """
    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
        return 1

    action = getattr(args, "journey_action", "list")
    if action == "record":
        journey_ids = [
            value.strip()
            for value in (getattr(args, "journey_id", None) or [])
            if value and value.strip()
        ]
        if not journey_ids:
            print(
                "[journey-deferred] FAIL — --journey-id 가 필요합니다",
                file=sys.stderr,
            )
            return 1
        try:
            recorded = transition(
                sid,
                "journey_deferred_recorded",
                run_id=rid,
                journey_ids=journey_ids,
            )
        except (KeyError, ValueError, StateFormatError) as exc:
            print(f"[journey-deferred] FAIL — {exc}", file=sys.stderr)
            return 1
        print(json.dumps(recorded, ensure_ascii=False))
        return 0

    deferred = journey_deferred(sid, rid)
    if deferred is None:
        print(
            "[journey-deferred] FAIL — run 상태를 읽을 수 없습니다. 기록 없음과 "
            "다른 상태이므로 분리 결정이 유실되지 않았는지 확인하십시오",
            file=sys.stderr,
        )
        return 1
    print(json.dumps(deferred, ensure_ascii=False))
    return 0


def _cli_accept_boundary_block(args: Any) -> int:
    """issue #1314 — headless boundary BLOCK 결과를 사용자가 받아들였음을 기록한다.

    BLOCK 기록이 있는 run 은 순서 차단 훅이 다음 step 을 막는다. 사용자가 workspace
    변경을 확인하고 받아들이면 그 결정과 근거를 ledger 에 남기고 같은 run 을 잇는다.
    새 run 을 열면 같은 candidate 의 수렴·검증·검수 기록이 서로 다른 run 에 나뉜다.

    Usage:
        dcness-helper accept-boundary-block --reason "<수용 근거>"
    """
    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
        return 1
    reason = (getattr(args, "reason", "") or "").strip()
    if not reason:
        print(
            "[accept-boundary-block] FAIL — --reason 에 사용자가 받아들인 근거가 필요합니다",
            file=sys.stderr,
        )
        return 1
    try:
        accepted = transition(
            sid, "boundary_block_accepted", run_id=rid, reason=reason
        )
    except (KeyError, ValueError, StateFormatError) as exc:
        print(f"[accept-boundary-block] FAIL — {exc}", file=sys.stderr)
        return 1
    print(json.dumps(accepted, ensure_ascii=False))
    return 0


def _cli_post_task_begin(args: Any) -> int:
    """issue #472 — `/impl-loop` 종료 후 메인 자율 작업 영역 진입 marker.

    /impl-loop task 영역 (begin-run → build-worker → impl-validator → end-run) *외*
    자율 작업 (이슈 등록 / cleanup / 분석) 의 turn 을 task ROI 측정과 분리하기
    위한 marker. 본 호출 후 JSONL parser / run_review 가 marker timestamp 이후
    turn 을 *post-task 영역* 으로 분리 측정 → task당 평균 turn 왜곡 (jajang #446
    2차 측정 task3 사례 99 vs 81 = 18 turn 차이) 해소.

    동작:
    1. sid auto-detect (없으면 silent 0 — /impl-loop 외 호출 가능)
    2. live.json 에 `post_task_markers` list append (timestamp + reason)
    3. stdout = 메인이 자율 진입 self-aware 메시지

    Usage:
        dcness-helper post-task-begin [--reason "이슈 등록 / cleanup / 분석"]

    Exit codes:
        0 — 정상 (marker 있음) 또는 sid 미해결 (silent skip)
    """
    sid = auto_detect_session_id()
    if not sid:
        print(
            "[post-task-begin] sid 미해결 — marker skip "
            "(SessionStart 훅 미실행 또는 비활성 프로젝트)",
            file=sys.stderr,
        )
        return 0

    reason = (getattr(args, "reason", "") or "").strip()
    try:
        transition(sid, "post_task_marked", reason=reason)
        live = read_live(sid)
        markers = live.get("post_task_markers", [])
        now = markers[-1]["at"]
    except Exception as exc:
        print(f"[post-task-begin] live.json update FAIL — {exc}", file=sys.stderr)
        return 0

    print("=== post-task area begin (issue #472) ===")
    print(f"timestamp: {now}")
    print(f"session_id: {sid}")
    print(f"marker count: {len(markers)}")
    if reason:
        print(f"reason: {reason}")
    print(
        "본 marker 후 turn 영역 = /impl-loop task 영역 외 (자율 이슈 등록 / "
        "cleanup / 분석 등). 측정 도구가 marker timestamp 이후 turn 분리."
    )
    print("=== /post-task area begin ===")
    return 0


def _cli_next_task(args: Any) -> int:
    """issue #471 — multi-task 사이 영역 (review echo + 다음 task 진입) 자동화.

    이전 run end-run + 새 run begin-run + previous review.md 본문 stdout 통합 →
    /impl-loop driver 의 task 경계 ~27 turn 영역을 1 helper 호출로 압축.

    동작:
    1. 현재 sid 해결 (없으면 exit 1)
    2. 이전 run (있으면) end-run 자동 호출 (finalize guard + run_completed + clear)
    3. 이전 run 의 review.md 본문 stdout (메인이 echo 만, 본문은 디스크 보존)
    4. 새 run begin-run + by-pid-current-run 갱신
    5. stdout = previous review + 새 run_id + 새 run_dir

    Usage:
        dcness-helper next-task [--entry-point impl] [--design-doc <path>]

    Exit codes:
        0 — 정상 (이전 run finalize + 새 run 발급)
        1 — sid 미해결 / design_doc 검증 실패
    """
    sid = auto_detect_session_id()
    if not sid:
        print(diagnose_sid_rid_resolution(mode="sid"), file=sys.stderr)
        return 1

    entry_point = getattr(args, "entry_point", "impl") or "impl"
    issue_num = getattr(args, "issue_num", None)
    design_doc = getattr(args, "design_doc", None)
    acceptance_required = bool(getattr(args, "acceptance_required", False))
    if acceptance_required and entry_point != "impl":
        print(
            "[next-task] begin-run FAIL — acceptance_required is only valid "
            f"for entry_point=impl (got {entry_point!r})",
            file=sys.stderr,
        )
        return 1
    if design_doc is not None:
        # 이전 run end-run(비가역) *전* 선검증 — 경로 오타로 이전 run 만 닫히고
        # 새 run 발급이 실패하는 어긋남(prev review echo 영구 소실) 방지.
        try:
            design_doc = _validate_design_doc(design_doc)
        except ValueError as exc:
            print(f"[next-task] begin-run FAIL — {exc}", file=sys.stderr)
            return 1

    prev_rid = auto_detect_run_id()
    prev_review_path: Optional[Path] = None
    if prev_rid:
        try:
            prev_run_dir = run_dir(sid, prev_rid)
            prev_review_path = prev_run_dir / "review.md"
        except (ValueError, OSError):
            prev_review_path = None
        # end-run 자동 호출 (in-process, _cli_end_run 의 finalize guard 가 알아서 처리)
        try:
            import argparse as _ap
            _cli_end_run(_ap.Namespace())
        except Exception as exc:
            print(f"[next-task] end-run FAIL — {exc}", file=sys.stderr)

    new_rid = generate_run_id()
    try:
        transition(
            sid, "run_started", run_id=new_rid, entry_point=entry_point,
            issue_num=issue_num, design_doc=design_doc,
            acceptance_required=acceptance_required,
        )
    except Exception as exc:
        print(f"[next-task] begin-run FAIL — {exc}", file=sys.stderr)
        return 1
    cc_pid = get_cc_pid_via_ppid_chain()
    if cc_pid is not None:
        write_pid_current_run(cc_pid, new_rid)
    try:
        new_run_dir_path = run_dir(sid, new_rid, create=True)
    except (ValueError, OSError):
        new_run_dir_path = Path("(unknown)")

    print("=== next-task transition ===")
    print(f"[previous] run_id: {prev_rid or '(없음)'}")
    if prev_review_path and prev_review_path.is_file():
        try:
            content = prev_review_path.read_text(encoding="utf-8", errors="ignore")
            print(f"\n[previous review.md ({prev_review_path.name})]")
            print(content)
        except OSError as exc:
            print(f"[next-task] previous review.md read FAIL — {exc}", file=sys.stderr)
    elif prev_rid:
        print(
            "[previous review.md 부재 — finalize-run --auto-review 가 review 생성 "
            "안 했거나 run-dir 누락]"
        )

    print(f"\n[new] run_id: {new_rid}")
    print(f"[new] run_dir: {new_run_dir_path}")
    print(f"[new] entry_point: {entry_point}")
    if design_doc:
        print(f"[new] design_doc: {design_doc}")
    if acceptance_required:
        print("[new] acceptance_required: true")
    print("=== next-task transition ===")
    return 0


def _prev_tasks_chain_id(args: Any, *, from_current_step: bool = False) -> Optional[str]:
    """--chain-id(빈 값·형식 오류는 미해결) → (append 만) 현재 run step 의 chain state → DCNESS_CHAIN_ID.

    append 는 SubagentStart 가 요약을 읽은 기준(현재 step 의 chain state)과 같은 chain 에 쓴다.
    step 에 chain state 가 기록돼 있으면 그 파일만 믿는다. 파일을 읽지 못해도 상속한 env 로
    대체하지 않는다. env 는 기록 자체가 없을 때만 쓴다.
    """
    from harness.prev_tasks import chain_id_from_state, resolve_chain_id, valid_chain_id

    explicit = getattr(args, "chain_id", None)
    if explicit is not None:
        return valid_chain_id(explicit)
    if from_current_step:
        recorded = _current_step_chain_state()
        if recorded:
            return chain_id_from_state(recorded)
    return resolve_chain_id()


def _current_step_chain_state() -> Optional[str]:
    """현재 run 의 build-worker step 에 chain 이 기록한 story-run state 경로. 없으면 None."""
    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        return None
    try:
        slot = (read_live(sid) or {}).get("active_runs", {}).get(rid, {})
    except (OSError, ValueError):
        return None
    current = slot.get("current_step") if isinstance(slot, dict) else None
    if not isinstance(current, dict) or current.get("agent") != "build-worker":
        return None
    state = current.get("chain_state")
    return state if isinstance(state, str) and state else None


def _cli_prev_tasks_append(args: Any) -> int:
    """#525 — build-worker 가 phase 3 종료 시 자기 task 산출 요약 한 줄 append.

    Usage: dcness-helper prev-tasks-append <slug> "<산출 요약 한 줄>"

    다음 task 진입 시 SubagentStart hook 또는 headless worker wrapper가
    [PREVIOUS_TASKS]로 첫 prompt에 직접 포함. task 간 인터페이스 misalign 완화.
    """
    from harness.prev_tasks import append

    chain_id = _prev_tasks_chain_id(args, from_current_step=True)
    if not chain_id:
        print("[prev-tasks] skipped — chain unresolved (요약을 남길 /impl-loop chain 없음)", file=sys.stderr)
        return 0
    path = append(args.slug, args.summary, cwd=Path.cwd(), chain_id=chain_id)
    print(f"[prev-tasks] appended → {path}", file=sys.stderr)
    return 0


def _cli_prev_tasks_reset(args: Any) -> int:
    """#525 — impl-loop chain 시작 시 누적 초기화 (skill 진입 1회 권장).

    Usage: dcness-helper prev-tasks-reset
    """
    from harness.prev_tasks import reset

    chain_id = _prev_tasks_chain_id(args)
    if not chain_id:
        print("[prev-tasks] skipped — chain unresolved (다른 chain 요약은 지우지 않음)", file=sys.stderr)
        return 0
    reset(cwd=Path.cwd(), chain_id=chain_id)
    print(f"[prev-tasks] reset chain {chain_id}", file=sys.stderr)
    return 0


def _cli_retired_runtime_analysis(args: Any) -> int:
    """Keep removed public command names on an explicit migration path."""
    if args.cmd == "guard-telemetry":
        replacement = "dcNess source checkout의 `python3 scripts/loop_diagnose.py`"
    else:
        replacement = "완료된 run의 `/run-review`"
    print(
        f"[dcness-helper] {args.cmd}는 plugin runtime에서 제거되었습니다; "
        f"대신 {replacement}를 사용하세요.",
        file=sys.stderr,
    )
    return 2


def _cli_begin_step(args: Any) -> int:
    """sid+rid auto-detect → step_started transition."""
    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
        return 1
    mode = args.mode if args.mode else None
    try:
        from harness.signal_io import validate_mode_name

        validate_mode_name(mode)
    except ValueError as exc:
        print(f"[begin-step] FAIL — {exc}", file=sys.stderr)
        return 1
    # #700 — agent 이름 canonical 정규화. transition 도 내부 정규화하지만
    # ledger checkpoint까지 같은 표기로 일관시킨다.
    from harness.agent_names import normalize_agent_type
    agent = normalize_agent_type(args.agent) or args.agent
    candidate: dict[str, str] = {}
    try:
        live = read_live(sid) or {}
        slot = live.get("active_runs", {}).get(rid, {})
        close_agent = (agent == "impl-validator" and mode is None) or (
            agent == "product-acceptance"
            and mode in {"STORY_ACCEPTANCE", "EPIC_ACCEPTANCE"}
        )
        close_role = (
            isinstance(slot, dict)
            and slot.get("entry_point") == "impl"
            and slot.get("acceptance_required") is True
            and close_agent
        )
        if close_agent and not close_role:
            # 마감 시퀀스라면 여기서 candidate 를 얼려야 하는데 run 표시가 없다.
            # 조용히 건너뛰면 종료 게이트가 한참 뒤에 다른 모습으로 실패한다.
            print(
                "[begin-step] WARN — run 에 마감 표시가 없어 candidate "
                "HEAD/tree/workspace 를 기록하지 않습니다. story/epic 마감 시퀀스라면 "
                "begin-run 또는 next-task 를 --acceptance-required 로 다시 열고 "
                "리뷰·검수 step 을 여십시오",
                file=sys.stderr,
            )
        if close_role:
            status = subprocess.run(  # nosec B603, B607
                ["git", "status", "--porcelain", "--untracked-files=no"],
                cwd=Path.cwd(),
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            if status.returncode != 0 or status.stdout.strip():
                print(
                    "[begin-step] FAIL — close validation sequence requires a clean "
                    "tracked candidate before review/acceptance launch",
                    file=sys.stderr,
                )
                return 1
            head = subprocess.run(  # nosec B603, B607
                ["git", "rev-parse", "HEAD"],
                cwd=Path.cwd(),
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            tree = subprocess.run(  # nosec B603, B607
                ["git", "rev-parse", "HEAD^{tree}"],
                cwd=Path.cwd(),
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            root = subprocess.run(  # nosec B603, B607
                ["git", "rev-parse", "--show-toplevel"],
                cwd=Path.cwd(),
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            if (
                head.returncode != 0
                or tree.returncode != 0
                or root.returncode != 0
                or not root.stdout.strip()
            ):
                print(
                    "[begin-step] FAIL — close validation sequence candidate identity "
                    "or workspace root could not be resolved",
                    file=sys.stderr,
                )
                return 1
            candidate = {
                "candidate_head": head.stdout.strip(),
                "candidate_tree": tree.stdout.strip(),
                "candidate_root": str(Path(root.stdout.strip()).resolve()),
            }
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"[begin-step] FAIL — candidate freeze probe: {exc}", file=sys.stderr)
        return 1
    try:
        gate_message = evaluate_order_gate_for_step(
            sid,
            rid,
            agent,
            mode,
            candidate_head=candidate.get("candidate_head"),
            candidate_tree=candidate.get("candidate_tree"),
            candidate_root=candidate.get("candidate_root"),
        )
    except Exception as exc:  # noqa: BLE001
        record_fail_open_event(
            hook="begin-step-order-gate",
            category="gate_exception",
            detail=f"{type(exc).__name__}: {exc}",
        )
        gate_message = None
    if gate_message:
        print(gate_message, file=sys.stderr)
        return 1
    try:
        chain_state_arg = getattr(args, "chain_state", "")
        chain_state = (
            str(Path(chain_state_arg).resolve()) if chain_state_arg else None
        )
        transition(
            sid, "step_started", run_id=rid, agent=agent, mode=mode,
            chain_state=chain_state, **candidate
        )
    except (OSError, ValueError) as exc:
        print(f"[begin-step] FAIL — {exc}", file=sys.stderr)
        return 1

    print("ok")

    return 0


def _cli_run_dir(args: Any) -> int:
    """현재 active run 의 run_dir 절대 경로 stdout (DCN-CHG-20260430-21).

    skill prompt 가 prose-file path 를 /tmp 대신 run-dir 안에 쓸 때 사용.
    멀티세션 격리 + stale prose 회피.
    """
    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
        return 1
    rd = run_dir(sid, rid)
    print(str(rd))
    return 0


def _cli_sanity_receipt_dir(args: Any) -> int:
    """Print the primary-worktree receipt dir for a repo or linked worktree."""
    project_root = Path(args.project_root).expanduser().resolve()
    state_root = _resolve_state_root_for_cwd(str(project_root))
    persistent_project_root = state_root.parent.parent
    print(persistent_project_root / ".dcness-work" / "codebase-sanity")
    return 0


def _cli_run_status(args: Any) -> int:
    """현재 (또는 --run-id) run 의 ledger 기반 진행 상태 요약 (이슈 #587).

    compaction/resume 후 메인 Claude 가 긴 prose 재주입 없이 ledger 만 보고
    task / phase / last event / next action / evidence pointer 를 복원한다.
    """
    sid = auto_detect_session_id()
    rid = getattr(args, "run_id", None) or auto_detect_run_id()
    if not sid or not rid:
        print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
        return 1
    from harness import ledger

    print(ledger.render_status(sid, rid))
    return 0


def _cli_design_records(args: Any) -> int:
    """Durable `docs/metrics/design-runs.jsonl` 조회 (#833)."""
    from harness import design_run_records

    argv: list[str] = ["--repo", args.repo]
    if getattr(args, "json", False):
        argv.append("--json")
    if getattr(args, "limit", None) is not None:
        argv.extend(["--limit", str(args.limit)])
    return design_run_records.main(argv)


def _cli_chain_view(args: Any) -> int:
    """impl-loop chain 진행 뷰 자동 렌더 → JSON stdout (#755).

    chain 모드에서 task 경계마다 메인이 진행 뷰를 손으로 다시 그리는 대신,
    story runner state(또는 task list + current index)를 입력받아 진행 뷰 표현 +
    Task operation 시퀀스 + 비용 분기를 산출한다. 진행 뷰 규칙 SSOT = impl-loop
    SKILL 의 "진행 뷰" 절 (본 helper 는 그 규칙을 코드로 옮길 뿐).

    **도구이지 게이트 아님** — state 를 읽기만 하고 쓰지 않으므로,
    미사용해도 chain 진행을 막지 않고 메인이 수동 rebuild 로 폴백할 수 있다.
    내부 helper (run-dir / run-status / wave-plan 류) — 새 공개 진입점 아님.
    """
    from harness import chain_view

    return chain_view.main(
        (
            ["--tasks", args.tasks]
            if getattr(args, "tasks", None) is not None
            else ["--state", args.state]
        )
        + [arg for task_id in getattr(args, "ui_task", []) for arg in ("--ui-task", task_id)]
        + (["--current", str(args.current)] if args.current is not None else [])
        + (["--prev", str(args.prev)] if args.prev is not None else [])
        + (["--initial"] if getattr(args, "initial", False) else [])
        + (["--compact"] if getattr(args, "compact", False) else [])
    )


def _cli_mockup_node_check(args: Any) -> int:
    """Read-only design reference node-id checker (#989)."""
    from harness.mockup_node_check import check_mockup_nodes

    payload = check_mockup_nodes(args.impl_paths, mockup_dir=args.mockup_dir)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload.get("ok") else 1


def _cli_ledger_event(args: Any) -> int:
    """ledger 에 *수동* checkpoint event 한 줄 기록 (pr_created/pr_merged/task_completed/blocked 등 — 이슈 #587).

    강제 아님 — 메인/skill 이 PR 생성·머지·차단 같은 checkpoint 를 *선택적* 으로
    남기는 경로.

    🔴 helper/hook-owned lifecycle event
    (run_started/step_started/step_aborted/step_completed/run_finished)
    는 거부한다 (codex review). 수동 CLI 로 receipt 필드 없는 가짜 step_completed 를
    넣으면 read_step_completed/list_runs/finalize-run 이 진짜 step 으로 취급해
    prose-as-SSOT invariant 가 깨진다 — lifecycle 은 begin-run/begin-step/end-step/
    end-run 코드 경로 전용.
    """
    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
        return 1
    from harness import ledger

    if args.event_type not in ledger.MANUAL_EVENT_TYPES:
        print(
            f"[session_state] ledger-event 는 수동 checkpoint 만 허용: "
            f"{sorted(ledger.MANUAL_EVENT_TYPES)}. "
            f"lifecycle event(run_started/step_started/step_aborted/step_completed/run_finished)는 "
            f"begin-run/begin-step/end-step/end-run 코드 경로 전용 — 수동 위조 차단.",
            file=sys.stderr,
        )
        return 1

    fields: Dict[str, Any] = {}
    for key in ("agent", "mode", "pr_number", "url", "issue_num", "reason", "head_sha"):
        val = getattr(args, key, None)
        if val is not None:
            fields[key] = val
    try:
        rec = transition(
            sid,
            "ledger_checkpoint",
            run_id=rid,
            event=args.event_type,
            **fields,
        )
    except ValueError as exc:
        print(f"[session_state] {exc}", file=sys.stderr)
        return 1
    print(json.dumps(rec, ensure_ascii=False))
    return 0


def _cli_enable(args: Any) -> int:
    """현재 cwd 의 main repo 를 whitelist 에 추가."""
    root = enable_project()
    print(f"[dcness] enabled: {root}")
    print(f"[dcness] whitelist: {whitelist_path()}")
    return 0


def _cli_disable(args: Any) -> int:
    """현재 cwd 의 main repo 를 whitelist 에서 제거."""
    root = disable_project()
    print(f"[dcness] disabled: {root}")
    return 0


def _cli_is_active(args: Any) -> int:
    """현재 cwd 활성 여부 — 활성=exit 0, 비활성=exit 1 (silent, hook 게이트용)."""
    return 0 if is_project_active() else 1


def _cli_is_self(args: Any) -> int:
    """현재 cwd 가 dcNess plugin 본체 repo 인지 여부 — self=exit 0, 아니면 1."""
    try:
        project_root = _resolve_project_root().resolve()
    except OSError:
        return 1
    return 0 if _is_self_repo(project_root) else 1


def _cli_hook_fail_open(args: Any) -> int:
    """hook wrapper 내부용 fail-open 이벤트 기록."""
    record_fail_open_event(
        hook=args.hook,
        category=args.category,
        detail=args.detail or "",
        severity=args.severity,
    )
    return 0


# ── status 진단표 (#520) ────────────────────────────────────────────
#
# `dcness-helper status` 를 PASS/WARN/FAIL/INFO/NA 진단표로 확장한다. 별도 doctor
# 진입점을 추가하지 않고 (사용자가 외울 표면 최소화), init-dcness 가 셋업과 상태 점검을
# 겸하게 한다. 진단 수집은 deterministic 코드 (추측 누락 차단), 출력 종합/권유는
# init-dcness skill prose 가 담당. routing doctor 의 PASS/FAIL 관용구를 따른다.
#
# 배포 항목을 새로 추가할 때 (init-dcness 의 git hook / CI workflow / Read 권한 등)
# 아래 검사 항목도 함께 갱신해야 한다 (docs/plugin/init-dcness.md 의무 명시).

_READ_PERM = "Read(~/.claude/plugins/cache/dcness/**)"
_GIT_HOOK_SHIMS = ("commit-msg", "post-checkout", "pre-push")
# thin-shim 식별: 세 hook 모두 plugin cache 경로를 동적 resolve 한다.
_SHIM_MARKERS = ("plugins/cache/dcness", "CLAUDE_PLUGIN_ROOT")
_CI_WORKFLOWS = (
    "git-naming-validation.yml",
    "pr-body-validation.yml",
    "doc-path-integrity.yml",
    "doc-sync.yml",
    "github-project-lifecycle.yml",
)
_CODEX_VALIDATOR_SKILLS = (
    "dcness-impl-validator",
    "dcness-architecture-validator",
)



def _cli_status(args: Any) -> int:
    """whitelist + 현재 cwd 활성 상태를 진단표로 출력 (#520)."""
    diag = collect_status_diagnostics()
    print(format_status_report(diag))
    return 0


def _cli_worktree_files(args: Any) -> int:
    """로컬 전용 하네스 파일을 linked worktree 에 연결 (harness.worktree_files)."""
    from harness.worktree_files import main as worktree_files_main

    return worktree_files_main(args.worktree_files_args)


def _cli_boundary_suggestions(args: Any) -> int:
    """Read-only `.dcness/boundary.json` add override suggestion (#910)."""
    from harness.boundary_suggestions import (
        collect_boundary_suggestions,
        format_boundary_suggestions,
    )

    report = collect_boundary_suggestions(Path(args.cwd) if args.cwd else None)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False))
    else:
        print(format_boundary_suggestions(report))
    return 0


def _cli_routing(args: Any) -> int:
    """Local provider 분기 CLI.

    Provider 분기 state 는 plugin-scoped local config 다. Repository 는 의도적으로
    provider 분기 config 를 들고 있지 않다.
    """
    from harness import agent_routing

    action = args.routing_cmd
    if action == "status":
        print(agent_routing.format_status())
        return 0
    if action == "doctor":
        print(agent_routing.format_status())
        problems = agent_routing.doctor()
        if problems:
            return 1
        print("[dcness routing] doctor: PASS")
        return 0
    if action == "enable-codex-validation":
        path = agent_routing.enable_codex_validation()
        print(f"[dcness routing] enabled Codex validation: {path}")
        print(agent_routing.format_status())
        return 0
    if action == "enable-role-split-routing":
        path = agent_routing.enable_role_split_routing()
        print(f"[dcness routing] enabled role-split routing: {path}")
        print(agent_routing.format_status())
        return 0
    if action == "disable-codex-validation":
        path = agent_routing.disable_codex_validation()
        print(f"[dcness routing] disabled Codex validation: {path}")
        print(agent_routing.format_status())
        return 0
    if action == "enable-headless-implementation":
        path = agent_routing.enable_headless_implementation()
        print(f"[dcness routing] enabled headless implementation chain: {path}")
        print(agent_routing.format_status())
        return 0
    if action == "enable-claude-headless-implementation":
        path = agent_routing.enable_claude_headless_implementation()
        print(f"[dcness routing] enabled Claude headless implementation: {path}")
        print(agent_routing.format_status())
        return 0
    if action == "set":
        try:
            path = agent_routing.set_provider(args.agent, args.provider)
        except ValueError as exc:
            print(f"[dcness routing] {exc}", file=sys.stderr)
            return 1
        print(f"[dcness routing] set {args.agent}={args.provider}: {path}")
        return 0
    if action == "set-implementation":
        try:
            path = agent_routing.set_implementation_provider(args.agent, args.provider)
        except ValueError as exc:
            print(f"[dcness routing] {exc}", file=sys.stderr)
            return 1
        print(
            f"[dcness routing] set implementation {args.agent}={args.provider}: {path}"
        )
        return 0
    if action == "resolve":
        try:
            actual_provider = getattr(
                args, "actual_implementation_provider", None
            )
            if actual_provider:
                if args.agent != "impl-validator":
                    raise ValueError(
                        "--actual-implementation-provider is only valid for "
                        "impl-validator"
                    )
                route = agent_routing.review_route_for_actual_provider(
                    actual_provider
                )
                if getattr(args, "explain", False):
                    print(json.dumps(route, ensure_ascii=False, sort_keys=True))
                else:
                    print(route["review_provider"])
                return 0
            provider = agent_routing.resolve_provider(
                args.agent,
                implementation_provider=getattr(args, "implementation_provider", None),
                main_provider=getattr(args, "main_provider", "claude") or "claude",
            )
        except ValueError as exc:
            print(f"[dcness routing] {exc}", file=sys.stderr)
            return 1
        print(provider)
        return 0
    print(f"[dcness routing] unknown command: {action}", file=sys.stderr)
    return 1


def _build_arg_parser() -> Any:
    import argparse

    from harness import parallel_wave

    parser = argparse.ArgumentParser(
        prog="python3 -m harness.session_state",
        description="dcNess 세션/run 격리 helper CLI",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-session", help="SessionStart 훅 보조")
    p_init.add_argument("sid")
    p_init.add_argument("cc_pid", type=int)
    p_init.set_defaults(func=_cli_init_session)

    p_br = sub.add_parser("begin-run", help="run_id 발급 + run_started transition")
    p_br.add_argument("entry_point")
    p_br.add_argument("--issue-num", type=int, default=None)
    p_br.add_argument(
        "--design-doc", default=None, dest="design_doc",
        help="이 run 이 참조하는 머지된 설계 문서 경로 — implementation gate 가 "
             "같은-run module-architect PASS 의 등가 사전 조건으로 인정",
    )
    p_br.add_argument(
        "--lane", default=None, choices=_VALID_LANES,
        help="/impl 구현 경로(설계도 유무: lite / standard, #714) — lane=lite 는 "
             "설계도 없는 direct 구현 경로로 implementation gate 설계 산출물 사전 조건 "
             "면제 신호. entry_point=impl 에서만 수용",
    )
    p_br.add_argument(
        "--stage", default=None, choices=_VALID_DESIGN_STAGES,
        help="/design 내부 stage 기록(#958) — design-ux 또는 design-system. "
             "entry_point=design 에서만 수용",
    )
    p_br.add_argument(
        "--acceptance-required", action="store_true",
        help="story/epic 마감 task run marker (#722) — impl-validator PASS 뒤 "
             "product-acceptance 전 Stop hook auto end-run 방지. entry_point=impl 전용",
    )
    p_br.set_defaults(func=_cli_begin_run)

    p_er = sub.add_parser("end-run", help="run_completed transition + clear by-pid-current-run")
    p_er.set_defaults(func=_cli_end_run)

    p_nt = sub.add_parser(
        "next-task",
        help="이전 run end-run + 새 run begin-run + previous review.md stdout (issue #471)",
    )
    p_nt.add_argument(
        "--entry-point", default="impl",
        help="새 run 의 entry_point (default: impl)",
    )
    p_nt.add_argument(
        "--design-doc", default=None, dest="design_doc",
        help="다음 task 가 참조하는 머지된 설계 문서 경로 (begin-run --design-doc 동일)",
    )
    p_nt.add_argument("--issue-num", type=int, default=None)
    p_nt.add_argument(
        "--acceptance-required", action="store_true",
        help="다음 task 가 story/epic 마감 acceptance 대상임을 기록 (#722)",
    )
    p_nt.set_defaults(func=_cli_next_task)

    p_jd = sub.add_parser(
        "journey-deferred",
        help="검수 분리 여정 식별자를 현재 run 에 기록/조회 (issue #1224)",
    )
    p_jd.add_argument(
        "journey_action", choices=("record", "list"),
        help="record = 분리 결정 기록, list = 저장된 목록을 JSON 배열로 출력",
    )
    p_jd.add_argument(
        "--journey-id", action="append", default=None, dest="journey_id",
        help="분리할 여정 식별자. record 에서 반복 지정 가능",
    )
    p_jd.set_defaults(func=_cli_journey_deferred)

    p_abb = sub.add_parser(
        "accept-boundary-block",
        help="headless boundary BLOCK 결과의 사용자 수용을 기록하고 같은 run 을 잇는다 (issue #1314)",
    )
    p_abb.add_argument(
        "--reason", required=True,
        help="사용자가 결과를 받아들인 근거",
    )
    p_abb.set_defaults(func=_cli_accept_boundary_block)

    p_ptb = sub.add_parser(
        "post-task-begin",
        help="/impl-loop 종료 후 메인 자율 작업 영역 진입 marker (issue #472)",
    )
    p_ptb.add_argument(
        "--reason", default="",
        help='자율 진입 사유 ("이슈 등록 / cleanup / 분석" 등)',
    )
    p_ptb.set_defaults(func=_cli_post_task_begin)

    p_in = sub.add_parser("insight", help="retired runtime self-analysis command")
    p_in.add_argument("agent_mode")
    p_in.add_argument("text")
    p_in.set_defaults(func=_cli_retired_runtime_analysis)

    p_gt = sub.add_parser("guard-telemetry", help="retired runtime aggregation command")
    p_gt.add_argument("--idle-days", type=int, default=30)
    p_gt.add_argument("--since-days", type=int, default=90)
    p_gt.add_argument("--saturation-days", type=int, default=30)
    p_gt.add_argument("--saturation-min-runs", type=int, default=3)
    p_gt.add_argument("--cwd", default="")
    p_gt.add_argument("--base-dir", default="")
    p_gt.add_argument("--json", action="store_true")
    p_gt.set_defaults(func=_cli_retired_runtime_analysis)

    # #525 — /impl-loop 직전 task 산출 요약 누적 (build-worker append → 다음 진입 emit)
    p_pta = sub.add_parser(
        "prev-tasks-append",
        help="#525 — build-worker task 산출 요약 append (다음 task [PREVIOUS_TASKS] emit)",
    )
    p_pta.add_argument("slug", help="task slug (예: 05-revival-button)")
    p_pta.add_argument("summary", help="산출 요약 한 줄")
    p_pta.add_argument("--chain-id", default=None, help="story-run chain_id (기본: DCNESS_CHAIN_ID)")
    p_pta.set_defaults(func=_cli_prev_tasks_append)

    p_ptr = sub.add_parser(
        "prev-tasks-reset",
        help="#525 — impl-loop chain 시작 시 누적 초기화 (skill 진입 1회)",
    )
    p_ptr.add_argument("--chain-id", default=None, help="story-run chain_id (기본: DCNESS_CHAIN_ID)")
    p_ptr.set_defaults(func=_cli_prev_tasks_reset)

    p_bs = sub.add_parser("begin-step", help="current_step + heartbeat 갱신")
    p_bs.add_argument("agent")
    p_bs.add_argument("mode", nargs="?", default="")
    p_bs.add_argument(
        "--chain-state",
        default="",
        help="/impl-loop story-run state 경로. 여정 수렴 step 의 쓰기 범위 계산에 쓴다.",
    )
    p_bs.set_defaults(func=_cli_begin_step)

    p_es = sub.add_parser(
        "end-step",
        help="prose 저장 (자유서술 방식 — stdout=PROSE_LOGGED, 이슈 #280/#284)",
    )
    p_es.add_argument("agent")
    p_es.add_argument("mode", nargs="?", default="")
    p_es.add_argument(
        "--prose-file", required=False, default=None,
        help="prose 본문 파일 경로 (미제공 시 hook auto-stage 경로 사용)",
    )
    p_es.add_argument(
        "--provider", required=False, default=None,
        help="실제 실행 provider 기록 (예: codex-headless / claude-headless / claude-main)",
    )
    p_es.set_defaults(func=_cli_end_step)

    p_rd = sub.add_parser("run-dir", help="현재 active run 의 run_dir 절대 경로 (DCN-30-21)")
    p_rd.set_defaults(func=_cli_run_dir)

    p_srd = sub.add_parser(
        "sanity-receipt-dir",
        help="linked worktree 정리 후에도 남는 primary-worktree Sanity receipt 경로",
    )
    p_srd.add_argument(
        "--project-root",
        default=".",
        help="활성 project/worktree root (기본 cwd)",
    )
    p_srd.set_defaults(func=_cli_sanity_receipt_dir)

    p_rs = sub.add_parser(
        "run-status",
        help="현재 run 의 phase/task/last event/next action/evidence 요약 (resume 복원 — 이슈 #587)",
    )
    p_rs.add_argument("--run-id", default=None, dest="run_id")
    p_rs.set_defaults(func=_cli_run_status)

    p_dr = sub.add_parser(
        "design-records",
        help="docs/metrics/design-runs.jsonl durable design run records 조회 (#833)",
    )
    p_dr.add_argument("--repo", default=".", help="활성 프로젝트 root (기본 cwd)")
    p_dr.add_argument("--json", action="store_true")
    p_dr.add_argument("--limit", type=int, default=None)
    p_dr.set_defaults(func=_cli_design_records)

    p_cv = sub.add_parser(
        "chain-view",
        help="impl-loop chain 진행 뷰 자동 렌더 JSON (story runner state 또는 task list → view/operations/strategy — #755)",
    )
    p_cv_source = p_cv.add_mutually_exclusive_group(required=True)
    p_cv_source.add_argument(
        "--tasks",
        help="task list JSON 경로 ('-' = stdin). {tasks:[{name,engine,closes?}], current?}",
    )
    p_cv_source.add_argument(
        "--state",
        help="story runner state JSON 경로. task 목록과 current 를 state 에서 읽는다.",
    )
    p_cv.add_argument(
        "--ui-task",
        action="append",
        default=[],
        help="--state 와 함께: UI checkpoint(canvas-design)를 여는 task id. 반복 가능.",
    )
    p_cv.add_argument(
        "--current",
        type=int,
        default=None,
        help="현재(in_progress) task 0-based index. 미지정 시 입력 JSON 의 current.",
    )
    p_cv.add_argument(
        "--prev",
        type=int,
        default=None,
        help="직전 완료 task 0-based index (transition, 반드시 current-1 인접). 미지정 시 current-1. 임의 점프는 --initial.",
    )
    p_cv.add_argument(
        "--initial",
        action="store_true",
        help="전체 task list 최초 생성 operation 산출 (transition 대신).",
    )
    p_cv.add_argument(
        "--compact",
        action="store_true",
        help="Task tool batch 전달용 단일 줄 JSON 출력.",
    )
    p_cv.set_defaults(func=_cli_chain_view)

    p_wp = sub.add_parser(
        "wave-plan",
        help="impl task 들의 opt-in 병렬 wave 계획 JSON (chain dry preview — #636)",
    )
    p_wp.add_argument("paths", nargs="+", help="impl 파일 / 디렉토리 / glob")
    p_wp.add_argument(
        "--max-parallel",
        type=int,
        default=parallel_wave.DEFAULT_MAX_PARALLEL_WORKERS,
        dest="max_parallel",
        help=f"동시성 상한 (default {parallel_wave.DEFAULT_MAX_PARALLEL_WORKERS})",
    )
    p_wp.add_argument(
        "--high-risk",
        default="",
        dest="high_risk",
        help="메인 dry-preview 고위험 판정 slug (콤마 구분) → 직렬 강제",
    )
    p_wp.add_argument(
        "--register",
        action="store_true",
        help="#641 peer mode opt-in: wave 후보 impl path 를 claim board 에 등록",
    )
    p_wp.add_argument(
        "--plan-id",
        default=None,
        dest="plan_id",
        help="claim board 등록 묶음 식별자 (선택)",
    )
    p_wp.set_defaults(func=_cli_wave_plan)

    p_ns = sub.add_parser(
        "normalize-scope",
        help="impl 문서 `### 수정 허용` bullet 형식 기계 교정 (#833)",
    )
    p_ns.add_argument("paths", nargs="+", help="impl 파일 / 디렉토리 / glob")
    p_ns.set_defaults(func=_cli_normalize_scope)

    p_mnc = sub.add_parser(
        "mockup-node-check",
        help="impl 디자인 참조의 data-node-id 가 확정 목업에 실존하는지 read-only 검증 (#989)",
    )
    p_mnc.add_argument("impl_paths", nargs="+", help="impl 파일 / 디렉토리 / glob")
    p_mnc.add_argument(
        "--mockup-dir",
        default="docs/design-variants",
        help="확정 목업 디렉토리 (default: docs/design-variants)",
    )
    p_mnc.set_defaults(func=_cli_mockup_node_check)

    p_wc = sub.add_parser(
        "wave-claim",
        help="#641 peer mode: canonical impl path claim (unregistered면 serial flow)",
    )
    p_wc.add_argument("impl_path")
    p_wc.add_argument("--session-id", default=None, dest="session_id")
    p_wc.add_argument("--run-id", default=None, dest="run_id")
    p_wc.add_argument("--worktree", default=None)
    p_wc.add_argument("--branch", default=None)
    p_wc.add_argument(
        "--stale-after",
        type=int,
        default=2 * 60 * 60,
        dest="stale_after",
        help="stale 판정 초 (default 7200). 자동 reclaim 은 하지 않음.",
    )
    p_wc.set_defaults(func=_cli_wave_claim)

    p_wh = sub.add_parser("wave-heartbeat", help="#641 peer claim heartbeat 갱신")
    p_wh.add_argument("key_or_path")
    p_wh.add_argument("--session-id", default=None, dest="session_id")
    p_wh.add_argument("--run-id", default=None, dest="run_id")
    p_wh.set_defaults(func=_cli_wave_heartbeat)

    p_wrel = sub.add_parser("wave-release", help="#641 peer claim 상태 기록")
    p_wrel.add_argument("key_or_path")
    p_wrel.add_argument(
        "--state",
        choices=("completed", "failed", "released"),
        default="released",
    )
    p_wrel.add_argument("--pr", type=int, default=None)
    p_wrel.add_argument("--url", default=None)
    p_wrel.add_argument("--reason", default="")
    p_wrel.set_defaults(func=_cli_wave_release)

    p_wre = sub.add_parser("wave-reclaim", help="#641 stale claim 명시 reclaim")
    p_wre.add_argument("key_or_path")
    p_wre.add_argument("--reason", required=True)
    p_wre.set_defaults(func=_cli_wave_reclaim)

    p_ws = sub.add_parser("wave-status", help="#641 peer claim board 현황")
    p_ws.add_argument("--json", action="store_true")
    p_ws.set_defaults(func=_cli_wave_status)

    p_ml = sub.add_parser("merge-lock", help="#641 peer PR finalize mutex")
    ml_sub = p_ml.add_subparsers(dest="merge_lock_cmd", required=True)
    p_mla = ml_sub.add_parser("acquire", help="peer claim 이 있으면 merge lock 획득")
    p_mla.add_argument("--branch", default=None)
    p_mla.add_argument("--pr", type=int, default=None)
    p_mla.add_argument("--owner", default=None)
    p_mla.set_defaults(func=_cli_merge_lock)
    p_mlr = ml_sub.add_parser("release", help="merge lock 해제")
    p_mlr.add_argument("--token", required=True)
    p_mlr.add_argument("--claim-key", default=None, dest="claim_key")
    p_mlr.add_argument("--state", choices=("released", "failed"), default="released")
    p_mlr.add_argument("--reason", default="")
    p_mlr.set_defaults(func=_cli_merge_lock)
    p_mlc = ml_sub.add_parser("complete", help="PR merged 후 claim completed + lock release")
    p_mlc.add_argument("--token", required=True)
    p_mlc.add_argument("--claim-key", required=True, dest="claim_key")
    p_mlc.add_argument("--pr", type=int, default=None)
    p_mlc.add_argument("--url", default=None)
    p_mlc.set_defaults(func=_cli_merge_lock)
    p_mlb = ml_sub.add_parser(
        "break",
        help="#641 peer merge lock stale 복구 (tokenless, stale 확인 후)",
    )
    p_mlb.add_argument(
        "--stale-after",
        type=int,
        default=2 * 60 * 60,
        dest="stale_after",
        help="stale 판정 초 (default 7200). fresh lock 은 해제하지 않음.",
    )
    p_mlb.add_argument("--owner", default=None)
    p_mlb.add_argument("--reason", default="")
    p_mlb.set_defaults(func=_cli_merge_lock)

    p_le = sub.add_parser(
        "ledger-event",
        help="ledger 에 임의 event 기록 (pr_created/pr_merged/task_completed/blocked 등 — 이슈 #587)",
    )
    p_le.add_argument("event_type")
    p_le.add_argument("--agent", default=None)
    p_le.add_argument("--mode", default=None)
    p_le.add_argument("--pr", type=int, default=None, dest="pr_number")
    p_le.add_argument("--url", default=None)
    p_le.add_argument("--issue", type=int, default=None, dest="issue_num")
    p_le.add_argument("--reason", default=None)
    p_le.add_argument("--head", default=None, dest="head_sha")
    p_le.set_defaults(func=_cli_ledger_event)

    p_en = sub.add_parser("enable", help="현재 cwd 의 main repo 활성화 (whitelist 추가)")
    p_en.set_defaults(func=_cli_enable)

    p_di = sub.add_parser("disable", help="현재 cwd 비활성화 (whitelist 제거)")
    p_di.set_defaults(func=_cli_disable)

    p_ia = sub.add_parser("is-active", help="활성 여부 (silent, exit 0/1) — hook 게이트용")
    p_ia.set_defaults(func=_cli_is_active)

    p_is = sub.add_parser("is-self", help="dcNess self repo 여부 (silent, exit 0/1)")
    p_is.set_defaults(func=_cli_is_self)

    p_hfo = sub.add_parser(
        "hook-fail-open",
        help="internal: enforcement hook fail-open diagnostic append",
    )
    p_hfo.add_argument("--hook", required=True)
    p_hfo.add_argument("--category", required=True)
    p_hfo.add_argument("--detail", default="")
    p_hfo.add_argument("--severity", default="WARN")
    p_hfo.set_defaults(func=_cli_hook_fail_open)

    p_st = sub.add_parser("status", help="whitelist + 현재 cwd 상태")
    p_st.set_defaults(func=_cli_status)

    p_bsug = sub.add_parser(
        "boundary-suggestions",
        help="#910 read-only: 비표준 소스 디렉터리 boundary override 후보 출력",
    )
    p_bsug.add_argument("--cwd", default="", help="검사할 프로젝트 cwd (기본 현재 cwd)")
    p_bsug.add_argument("--json", action="store_true")
    p_bsug.set_defaults(func=_cli_boundary_suggestions)

    p_wtf = sub.add_parser(
        "worktree-files",
        help="로컬 전용 하네스 파일을 linked worktree 에 연결 (sync [--all])",
    )
    p_wtf.add_argument("worktree_files_args", nargs=argparse.REMAINDER)
    p_wtf.set_defaults(func=_cli_worktree_files)

    p_rt = sub.add_parser(
        "routing",
        help="provider 분기 상태/설정 (local plugin data only)",
    )
    rt_sub = p_rt.add_subparsers(dest="routing_cmd", required=True)

    rt_status = rt_sub.add_parser("status", help="분기 config 출력")
    rt_status.set_defaults(func=_cli_routing)

    rt_doctor = rt_sub.add_parser("doctor", help="분기 config 검증")
    rt_doctor.set_defaults(func=_cli_routing)

    rt_enable = rt_sub.add_parser(
        "enable-codex-validation",
        help="impl-validator / architecture-validator 를 Codex 로 보냄",
    )
    rt_enable.set_defaults(func=_cli_routing)

    rt_role_split = rt_sub.add_parser(
        "enable-role-split-routing",
        help=(
            "추천 role split: build-worker=headless-chain, "
            "impl-validator=codex, "
            "architecture-validator=codex"
        ),
    )
    rt_role_split.set_defaults(func=_cli_routing)

    rt_disable = rt_sub.add_parser(
        "disable-codex-validation",
        help="validation agent 분기를 Claude 로 되돌림",
    )
    rt_disable.set_defaults(func=_cli_routing)

    rt_set = rt_sub.add_parser("set", help="특정 validation agent provider 설정")
    rt_set.add_argument("agent")
    rt_set.add_argument("provider", choices=("claude", "codex"))
    rt_set.set_defaults(func=_cli_routing)

    rt_enable_headless = rt_sub.add_parser(
        "enable-headless-implementation",
        help="implementation agent 를 Codex headless → Claude headless → Claude main 체인으로 보냄",
    )
    rt_enable_headless.set_defaults(func=_cli_routing)

    rt_enable_claude_headless = rt_sub.add_parser(
        "enable-claude-headless-implementation",
        help="implementation agent 를 Claude headless → Claude main 체인으로 보냄",
    )
    rt_enable_claude_headless.set_defaults(func=_cli_routing)

    rt_set_impl = rt_sub.add_parser(
        "set-implementation",
        help="특정 implementation agent provider 설정",
    )
    rt_set_impl.add_argument("agent")
    rt_set_impl.add_argument(
        "provider",
        choices=("claude", "claude-headless", "headless-chain"),
    )
    rt_set_impl.set_defaults(func=_cli_routing)

    rt_resolve = rt_sub.add_parser("resolve", help="agent provider resolve")
    rt_resolve.add_argument("agent")
    rt_resolve.add_argument(
        "--implementation-provider",
        choices=("claude", "claude-headless", "headless-chain"),
        default=None,
        help="impl-validator 기본값을 계산할 때 구현 provider camp 를 반영",
    )
    rt_resolve.add_argument(
        "--actual-implementation-provider",
        choices=("codex-headless", "claude-headless", "claude-main"),
        default=None,
        help="실제 구현 완료 receipt provider로 반대 진영 impl-validator를 계산",
    )
    rt_resolve.add_argument(
        "--main-provider",
        choices=("claude", "codex"),
        default="claude",
        help="implementation provider 가 없을 때 main 구현 provider camp",
    )
    rt_resolve.add_argument(
        "--explain",
        action="store_true",
        help="actual implementation provider review route를 JSON provenance로 출력",
    )
    rt_resolve.set_defaults(func=_cli_routing)

    p_fr = sub.add_parser(
        "finalize-run",
        help="현재 run 의 step status JSON 출력 (clean 판정용)",
    )
    p_fr.add_argument(
        "--expected-steps",
        type=int,
        default=None,
        help="정상 시퀀스 step 수 (예: /impl 5). 미만이면 stderr WARN (DCN-30-25)",
    )
    p_fr.add_argument(
        "--auto-review",
        action="store_true",
        help="finalize 직후 in-process 로 /run-review 호출 — STATUS JSON 뒤에 chained (DCN-30-29)",
    )
    # issue #392 — --accumulate / --no-accumulate flag 폐기 (auto accumulate 폐기와 정합).
    p_fr.set_defaults(func=_cli_finalize_run)

    p_ar = sub.add_parser(
        "auto-resolve",
        help="yolo 모드 권장 액션 JSON 반환 (agent:mode_or_enum 매핑)",
    )
    p_ar.add_argument(
        "agent_mode",
        help='"ux-architect:UX_FLOW_ESCALATE", "impl-validator:FAIL", "*:AMBIGUOUS" 등',
    )
    p_ar.set_defaults(func=_cli_auto_resolve)

    return parser


def _main(argv: Optional[list] = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(_main())
