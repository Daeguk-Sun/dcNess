"""CLI handlers for step completion + run finalization (#469 / #520 / #587).

Split out of ``session_state_cli`` to keep the CLI dispatcher cohesive. The
public CLI surface is unchanged: ``session_state_cli`` re-exposes these names so
``python3 -m harness.session_state <end-step|finalize-run|auto-resolve>`` keeps
working.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from harness import ledger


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
_now_iso = _state._now_iso
auto_detect_run_id = _state.auto_detect_run_id
auto_detect_session_id = _state.auto_detect_session_id
diagnose_sid_rid_resolution = _state.diagnose_sid_rid_resolution
read_live = _state.read_live
run_dir = _state.run_dir
session_dir = _state.session_dir
transition = _state.transition


_extract_prose_summary = _state._extract_prose_summary


def _find_prose_fallback(sid: str, rid: str, agent: str, mode: Optional[str]) -> Optional[str]:
    """hook staging 실패 시 run_dir 에서 prose 파일 패턴 탐색 fallback."""
    try:
        rd = run_dir(sid, rid)
        stem = f"{agent}-{mode}" if mode else agent
        base_path = rd / f"{stem}.md"
        if base_path.exists():
            return str(base_path)
        candidates = sorted(rd.glob(f"{stem}-*.md"), key=lambda p: p.stat().st_mtime)
        if candidates:
            return str(candidates[-1])
    except Exception:  # nosec B110
        pass
    return None


def _cli_end_step(args: Any) -> int:
    """sid+rid auto-detect → write_prose → prose-only (PROSE_LOGGED).

    메인이 직접 받지 못한 headless 리뷰에 필수 수정이 있으면 원문을 전달한다.
    """
    from harness.signal_io import write_prose
    from harness.report_conclusion import MUST_FIX_AGENTS, parse_report

    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        print(diagnose_sid_rid_resolution(mode="both"), file=sys.stderr)
        return 1

    mode = args.mode if args.mode else None
    # #700 — end-step 의 agent 도 canonical 정규화. namespaced 로 begin-step+Agent 한 뒤
    # end-step 을 namespaced 로 호출해도 write_prose 이름 검증(콜론 거부)에 안 걸리고,
    # begin-step 이 정규화 저장한 current_step.agent(bare)와 DRIFT 오탐 없이 일치한다.
    from harness.agent_names import normalize_agent_type
    agent = normalize_agent_type(args.agent) or args.agent

    # DCN-CHG-20260430-25: drift detector — current_step 와 end-step agent 불일치 시 WARN.
    # 메인 Claude 가 begin-step 안 부르고 end-step 호출하거나, 다른 agent 에 대한
    # begin-step 이후 다른 agent end-step 부르는 경우 잡음. 자동 보정 X (안전).
    try:
        live = read_live(sid)
        slot = live.get("active_runs", {}).get(rid, {}) if live else {}
        cur_step = slot.get("current_step") if slot else None
        if cur_step:
            cur_agent = cur_step.get("agent")
            cur_mode = cur_step.get("mode")
            if cur_agent and cur_agent != agent:
                print(
                    f"[session_state] DRIFT WARN — current_step={cur_agent}"
                    f"{':' + cur_mode if cur_mode else ''} but end-step={agent}"
                    f"{':' + mode if mode else ''}. begin-step 누락 의심.",
                    file=sys.stderr,
                )
            elif cur_mode and mode and cur_mode != mode:
                print(
                    f"[session_state] DRIFT WARN — current_step mode={cur_mode} "
                    f"but end-step mode={mode}. begin-step 누락 의심.",
                    file=sys.stderr,
                )
        else:
            # current_step 자체 부재 — begin-step 없이 end-step 을 호출한 경우.
            print(
                f"[session_state] DRIFT WARN — current_step 부재. "
                f"end-step={agent}{':' + mode if mode else ''}. "
                f"begin-step 안 호출하고 end-step 호출. ledger.jsonl 에 기록은 됨.",
                file=sys.stderr,
            )
    except Exception:  # nosec B110
        # drift detector 자체 실패는 silent — end-step 동작 우선
        pass

    # prose 로딩 — --prose-file explicit override, 없으면 hook auto-stage.
    if args.prose_file:
        prose = Path(args.prose_file).read_text(encoding="utf-8")
        if not prose.strip():
            print("[session_state] empty prose", file=sys.stderr)
            return 1
        base = session_dir(sid) / "runs"
        occ = ledger.count_step_completed(sid, rid, agent, mode)
        prose_path = write_prose(agent, rid, prose, mode=mode, base_dir=base, occurrence=occ)
    else:
        # hook auto-staged prose — live.json.current_step.prose_file 에서 경로 읽기
        try:
            _live = read_live(sid)
            _slot = _live.get("active_runs", {}).get(rid, {}) if _live else {}
            _cur = _slot.get("current_step") if isinstance(_slot, dict) else None
            _staged = _cur.get("prose_file") if isinstance(_cur, dict) else None
        except Exception:
            _staged = None
        if not _staged:
            _staged = _find_prose_fallback(sid, rid, agent, mode)
            if _staged:
                print(
                    f"[session_state] hook staging fallback → {Path(_staged).name}",
                    file=sys.stderr,
                )
        if not _staged:
            print("[session_state] --prose-file 미제공 + hook staging 없음", file=sys.stderr)
            return 1
        prose_path = Path(_staged)
        if not prose_path.exists():
            print(f"[session_state] hook staged prose_file 없음: {prose_path}", file=sys.stderr)
            return 1
        prose = prose_path.read_text(encoding="utf-8")
        if not prose.strip():
            print("[session_state] empty prose (hook staged)", file=sys.stderr)
            return 1

    result = parse_report(prose, agent=agent)
    if result.error:
        print(result.error, file=sys.stderr)
        return 1

    # 결론 줄 검증 뒤 본문은 메인이 읽고 분기한다. stdout 기록 sentinel은 유지한다.
    agent_label = agent if not mode else f"{agent}:{mode}"

    print("PROSE_LOGGED")
    print(f"[{agent_label} = PROSE_LOGGED]", file=sys.stderr)
    provider = getattr(args, "provider", None)
    # headless 리뷰는 메인이 이 출력으로 처음 본다. 필수 수정이 있으면 본문을 자르지 않는다.
    headless = provider in ("codex-headless", "claude-headless")
    full_review = headless and agent in MUST_FIX_AGENTS and result.must_fix_count
    body = prose.rstrip("\n") if full_review else _extract_prose_summary(prose)
    if body:
        print(body, file=sys.stderr)
    footer = f"결론: {result.conclusion}"
    if result.must_fix_count is not None:
        footer += f"\nMUST FIX: {result.must_fix_count}"
    if not (body == footer or body.endswith("\n" + footer)):
        print(footer, file=sys.stderr)
    print(f"prose: {prose_path}", file=sys.stderr)
    # step status append — finalize-run / 회고용
    _append_step_status(
        sid,
        rid,
        agent,
        mode,
        "PROSE_LOGGED",
        prose,
        prose_path,
        provider=provider,
    )
    return 0


# ── step status log + finalize-run + auto-resolve ────────────────────


def _append_step_status(
    sid: str,
    rid: str,
    agent: str,
    mode: Optional[str],
    enum: str,
    prose: str,
    prose_path: "Path",
    *,
    provider: Optional[str] = None,
) -> None:
    """Complete a step through the canonical state/ledger transition."""
    transition(
        sid,
        "step_completed",
        run_id=rid,
        agent=agent,
        mode=mode,
        enum=enum,
        prose=prose,
        prose_path=prose_path,
        provider=provider,
    )


def _record_design_run_if_applicable(sid: str, rid: str) -> None:
    """Write durable design-run index when the active run is entry_point=design."""
    try:
        from harness import design_run_records

        record = design_run_records.write_design_record(
            run_dir(sid, rid), repo_path=Path.cwd()
        )
        if record is not None:
            path = design_run_records.design_record_path(
                design_run_records.resolve_repo_root(Path.cwd())
            )
            print(
                f"[design-record] {path} updated for {rid}",
                file=sys.stderr,
            )
    except Exception as exc:  # nosec B110
        print(
            f"[design-record] WARN — durable design run record skipped: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )


def _has_unresolved_must_fix(steps: list, latest_steps: list) -> bool:
    """재리뷰 체인으로 해소된 MUST FIX 인용을 뺀 미해결 여부 (#1203).

    판정은 `run_review.unresolved_must_fix_flags` 가 소유한다. 같은 규칙을 두 곳에
    적으면 한쪽만 고쳐져 리포트와 finalize 가 서로 다른 답을 낸다.
    """
    try:
        from harness.report_conclusion import parse_report
        from harness.run_review import (
            unresolved_must_fix_flags,
        )
    except Exception:  # nosec B110 - fail-open: 판정 불가 시 기존 동작 유지
        return any(s.get("must_fix") for s in latest_steps)

    def verdict_of(step: dict) -> str:
        # ledger receipt 는 `enum=PROSE_LOGGED` 만 담고 결론을 따로 저장하지 않는다.
        # 결론 진본은 prose 이므로 거기서 읽고, 본문 중간의 PASS 오인식은 보정한다.
        prose = ""
        prose_file = step.get("prose_file")
        if prose_file:
            try:
                prose = Path(str(prose_file)).read_text(
                    encoding="utf-8", errors="ignore"
                )
            except OSError:
                prose = ""
        if not prose:
            prose = str(step.get("prose_excerpt") or "")
        return parse_report(prose, agent=step.get("agent")).conclusion

    rounds = [
        (
            str(s.get("agent") or ""),
            s.get("mode"),
            bool(s.get("must_fix")),
            verdict_of(s),
        )
        for s in steps
        if isinstance(s, dict)
    ]
    flags = unresolved_must_fix_flags(rounds)
    latest_ids = {id(s) for s in latest_steps}
    dict_steps = [s for s in steps if isinstance(s, dict)]
    return any(
        flag for flag, step in zip(flags, dict_steps) if id(step) in latest_ids
    )


def _latest_step_per_role(steps: list) -> list:
    """`steps` 의 같은 (agent, mode) 쌍 중 *마지막* entry 만 골라 반환 (#272 W4).

    POLISH/retry 사이클 완료 후 PASS 으로 해소된 must_fix 가 has_must_fix 에 sticky
    되는 문제 해결용. 최신 step 만 봄으로써 step #N 이 FAIL → step #M
    이 PASS 이면 latest = PASS (must_fix=False) 로 평가.

    입력 순서 (시간 순) 유지 — 같은 키 마지막 발생.
    """
    out: dict = {}
    for s in steps:
        if not isinstance(s, dict):
            continue
        key = (s.get("agent"), s.get("mode"))
        out[key] = s
    return list(out.values())


def _cli_finalize_run(args: Any) -> int:
    """현재 run 의 step status JSON 출력 (skill 이 clean 판정용으로 소비).

    출력 (stdout, JSON 한 줄):
        {
          "run_id": "...",
          "session_id": "...",
          "steps": [{agent, mode, enum, must_fix, prose_excerpt}, ...],
          "has_ambiguous": bool,
          "has_must_fix": bool,
          "step_count": N
        }

    skill 이 expected enum 매트릭스와 비교해 clean/caveat 결정.
    """
    sid = auto_detect_session_id()
    rid = auto_detect_run_id()
    if not sid or not rid:
        print(json.dumps({"error": "sid/rid 미해결"}), file=sys.stderr)
        return 1
    steps = ledger.read_step_completed(sid, rid)
    # #272 W4 — has_must_fix sticky on PASS 수정. POLISH/retry 로 해소된 must_fix 가
    # sticky 로 남아 PASS final step 임에도 caveat 진입했음. 같은 (agent, mode) 의
    # *마지막* 발생만 평가해서 후속 step 에서 해소된 신호를 정합 처리.
    latest_steps = _latest_step_per_role(steps)
    from harness.report_conclusion import parse_report

    errors = []
    for step in latest_steps:
        try:
            prose = Path(str(step.get("prose_file"))).read_text(encoding="utf-8")
        except OSError:
            prose = ""
        result = parse_report(prose, agent=step.get("agent"))
        if result.error:
            errors.append(result.error)
    has_ambiguous = bool(errors) or any(s.get("enum") == "AMBIGUOUS" for s in latest_steps)
    # 같은 역할의 후속 clean PASS가 이전 라운드의 finding을 해소한다.
    has_must_fix = _has_unresolved_must_fix(steps, latest_steps)

    # DCN-CHG-20260430-25: --expected-steps 검증 — skill 이 정상 시퀀스 step 수
    # 명시 시 ledger.jsonl step_completed 수 미만이면 stderr WARN. /impl-loop 자기검증.
    expected = getattr(args, "expected_steps", None)
    if expected is not None and len(steps) < expected:
        print(
            f"[session_state] STEP COUNT WARN — ledger.jsonl step_completed={len(steps)} < "
            f"expected={expected}. inner step 누락 의심 — Agent 호출 후 end-step "
            f"안 부른 케이스 (drift). /run-review 로 진단 권고.",
            file=sys.stderr,
        )

    payload = {
        "run_id": rid,
        "session_id": sid,
        "steps": steps,
        "has_ambiguous": has_ambiguous,
        "conclusion_errors": errors,
        "has_must_fix": has_must_fix,
        "step_count": len(steps),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))

    try:
        transition(sid, "run_finalized", run_id=rid)
    except Exception:  # nosec B110
        pass

    # DCN-CHG-20260430-29: --auto-review flag — in-process /run-review chained.
    # 메인 Claude 가 finalize-run 호출만 하면 review 자동 piggy-back. 의도적 skip 불가.
    # SessionEnd 훅 reject (cross-session run false positive 우려).
    if getattr(args, "auto_review", False):
        print()
        print("--- /run-review (auto) ---")
        try:
            import io
            from harness import run_review as _rv  # lazy import (test mock 용이)
            _buf = io.StringIO()
            _old_stdout = sys.stdout
            sys.stdout = _buf
            try:
                _rv.main(["--run-id", rid, "--repo", str(Path.cwd())])
            except SystemExit:
                pass
            finally:
                sys.stdout = _old_stdout
            review_text = _buf.getvalue()
            if review_text:
                print(review_text)
                try:
                    review_path = run_dir(sid, rid) / "review.md"
                    review_path.write_text(review_text, encoding="utf-8")
                    print(
                        f"[REVIEW_READY] {review_path} — 위 리뷰를 세션에 그대로 출력할 것 (loop-procedure.md 의 Step 8 review 결과 인지)",
                        file=sys.stderr,
                    )
                except Exception:  # nosec B110
                    pass
        except Exception as exc:
            print(
                f"[session_state] AUTO_REVIEW_FAIL — {type(exc).__name__}: {exc}. "
                f"수동 `dcness-review --run-id {rid}` 1회 재시도 권장.",
                file=sys.stderr,
            )

    # 자동 평가/학습 누적은 baseline noise가 커 저장하지 않는다.

    _record_design_run_if_applicable(sid, rid)

    return 0


# yolo 모드 폴백 매트릭스 — agent + ESCALATE/CLARITY 시 권장 행동
_YOLO_FALLBACKS: Dict[str, Dict[str, Optional[str]]] = {
    "ux-architect:UX_FLOW_ESCALATE": {
        "action": "re-invoke",
        "hint": (
            "NoUI 프로젝트 케이스 — minimal UX_FLOW_PATCHED prose 작성 (UI 없음 1줄 ack) "
            "후 advance"
        ),
        "next_enum": "UX_FLOW_PATCHED",
    },
    "impl-validator:FAIL": {
        "action": "re-invoke-prev",
        "hint": "build-worker 재호출 (FAIL 본문 보고) — attempt < 3",
        "next_enum": None,
    },
    "impl-validator:ESCALATE": {
        "action": "escalate-or-design-gap",
        "hint": "본문 사유 prose 확인: spec 부재면 module-architect 보강, 그 외면 사용자 위임",
        "next_enum": None,
    },
    "architecture-validator:FAIL": {
        # 분류 의존 분기 — 단일 정적 action 으로 target 을 못 정한다.
        # re-invoke(현재=read-only validator 재호출, 같은 FAIL 반복) X.
        # re-invoke-prev(직전 step 고정) X — Step 5 SYSTEM_BOUNDARY 는 직전이 module-architect
        # 라도 target 이 system-architect. 실제 target 은 finding 분류(hint)가 진본 —
        # 메인이 분류를 읽고 분기, 분류 모호하면 사용자 위임 (mechanical 재호출 금지).
        "action": "route-by-classification",
        "hint": (
            "validator 재호출 X — finding 분류로 설계 agent 분기 (design-routing): "
            "SYSTEM_BOUNDARY → system-architect opt-in checkpoint / "
            "TASK_LOCAL → module-architect 보강(해당 task). 분류 모호 시 사용자 위임 (cycle ≤ 3)"
        ),
        "next_enum": None,
    },
    "*:AMBIGUOUS": {
        "action": "user-delegate",
        "hint": "재호출 1회 시도. 그래도 모호 → 사용자 위임 (yolo 도 hard safety 보존)",
        "next_enum": None,
    },
}


def _cli_auto_resolve(args: Any) -> int:
    """yolo 모드 — enum + agent[:mode] 받아 권장 액션 JSON 반환.

    skill 이 yolo keyword 검출 시 호출. 권장 액션 = {action, hint, next_enum}.
    매핑 없으면 `unmapped` 반환 — skill 이 사용자 위임 fallback.

    catastrophic 룰 우회 X — yolo 는 skill-level 확인 prompt 자동화만.
    """
    key = args.agent_mode  # 예: "ux-architect:UX_FLOW_ESCALATE" 또는 "impl-validator:FAIL"
    fallback = _YOLO_FALLBACKS.get(key)
    if fallback is None:
        # AMBIGUOUS 통합 케이스 — 어떤 agent 든 동일 권장
        if key.endswith(":AMBIGUOUS"):
            fallback = _YOLO_FALLBACKS["*:AMBIGUOUS"]
    if fallback is None:
        print(json.dumps({"action": "unmapped", "key": key}, ensure_ascii=False))
        return 1
    print(json.dumps({"key": key, **fallback}, ensure_ascii=False))
    return 0
