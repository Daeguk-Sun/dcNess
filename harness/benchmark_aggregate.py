#!/usr/bin/env python3
"""benchmark_aggregate.py — 여러 run(ledger.jsonl N개)을 가로질러 집계하는 fleet 레이어.

기존 벤치마크와 비교하기 위한 패턴 집계는 이 도구에서만 사용한다.

산출 지표
--------
- run 수 (entry_point 별 분포)
- agent 별 결론(conclusion enum) 분포
- impl-validator FAIL 비율 (= review rejection = FAIL / (PASS+FAIL))
- escalate 결론 수 (전 agent)
- `blocked` 이벤트 수
- PR 머지 성공률 (= pr_created 중 pr_merged 로 확인된 PR 비율, 이벤트 있을 때만)
- waste finding top-N (detect_wastes 합산)
- 재발 기반 개선 후보 (동일 waste pattern 이 임계 이상 반복될 때만 표면화)

사용
----
    python3 harness/benchmark_aggregate.py [sessions-root]
    python3 harness/benchmark_aggregate.py [sessions-root] --entry-point impl
    python3 harness/benchmark_aggregate.py [sessions-root] --json
    python3 harness/benchmark_aggregate.py --top 8
    python3 harness/benchmark_aggregate.py --recurrence-threshold 2

sessions-root 미지정 시 cwd 기준 `.claude/harness-state/.sessions` 자동 탐색.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

# repo root 를 path 에 추가 (CLI `python3 harness/benchmark_aggregate.py` 직접 실행 대비)
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from harness import ledger  # noqa: E402
from harness import run_review  # noqa: E402

from harness.run_review import (  # noqa: E402
    MUST_FIX_GATE_AGENTS, MUST_FIX_GHOST_PASS_ENUMS, StepRecord, _resolved_verdict,
    _rounds_from_steps, unresolved_must_fix_flags,
)


@dataclass
class WasteFinding:
    pattern: str
    severity: str  # HIGH / MEDIUM / LOW
    step_idx: int
    agent: str
    detail: str
    fix: str


def detect_wastes(
    steps: list[StepRecord],
    invocations: Optional[list[dict]] = None,
) -> list[WasteFinding]:
    findings: list[WasteFinding] = []

    # RETRY_SAME_FAIL — 연속 동일 FAIL enum
    # 이슈 #302 #1: prose-only mode (#284) 정착 후 PROSE_LOGGED 가 표준 advance enum.
    # 또한 같은 (agent, mode) 가 N task 순회 정상 호출 (예: module-architect × 4)
    # 시 동일 enum 반복은 *retry 가 아닌 정상 호출* — prose 내용이 다르면 다른 step.
    ADVANCE_ENUMS = {
        "PASS",
        "UX_FLOW_READY", "UX_FLOW_PATCHED", "UX_REFINE_READY",
        "PROSE_LOGGED",  # #284 prose-only mode default sentinel
    }
    for i in range(1, len(steps)):
        prev, cur = steps[i - 1], steps[i]
        if prev.agent != cur.agent or prev.enum != cur.enum:
            continue
        if prev.enum in ADVANCE_ENUMS:
            continue
        # prose 내용이 *다르면* 같은 enum 이라도 다른 invocation (N task 순회 등)
        # — retry 아님. prose_excerpt 가 동일할 때만 진짜 retry 후보.
        prev_prose = prev.prose_full or prev.prose_excerpt
        cur_prose = cur.prose_full or cur.prose_excerpt
        if prev_prose and cur_prose and prev_prose != cur_prose:
            continue
        findings.append(WasteFinding(
            pattern="RETRY_SAME_FAIL",
            severity="MEDIUM",
            step_idx=i,
            agent=cur.agent,
            detail=f"step {i-1}→{i} 동일 enum 반복: {cur.enum}",
            fix=f"agents/{cur.agent}.md fail 전략 강화 또는 impl 보강",
        ))

    # build-worker prose는 구현 결과를 routing할 결론 enum이 필수다.
    for s in steps:
        if s.agent != "build-worker":
            continue
        if not s.prose_full:
            continue  # prose 부재 시 검사 불가
        if s.conclusion_enum:
            continue  # 결론 enum 정상 있음
        findings.append(WasteFinding(
            pattern="MISSING_CONCLUSION_ENUM",
            severity="MEDIUM",
            step_idx=s.idx,
            agent=s.agent,
            detail=(
                f"build-worker step {s.idx} prose 끝 결론 enum 부재 — "
                "agents/build-worker.md 결론 계약 위반 "
                "(PASS / SPEC_GAP_FOUND / TESTS_FAIL / VALIDATION_BLOCKED / "
                "IMPLEMENTATION_ESCALATE 중 1)"
            ),
            fix=(
                "build-worker 재호출 시 prompt 에 결론 enum 강제 의무 명시 또는 "
                "메인 Claude 가 prose routing 결정 시 enum 부재 인지 + 재호출"
            ),
        ))

    # MUST_FIX_GHOST — 게이트(리뷰어/검증자)가 PASS 결론을 내면서 prose 에 미해결
    # MUST FIX 를 남긴 모순 (= 통과시키면 안 되는데 통과). issue #770: 옛 룰은
    # `must_fix and 다음 step 존재` 만으로 위반 판정 → conveyor 의 정상 흐름
    # (reviewer FAIL → build-worker fix → 재리뷰) + producer 의 고친-항목 재진술을
    # 전수 오탐했다.
    # 실측 41/41 false positive. 진짜 신호는 *게이트가 advance(PASS)하면서
    # blocker 를 남긴* 경우뿐 — producer(build-worker)의 must_fix
    # 와 reviewer 의 FAIL 은 정상. 마지막 step 미해결은 MUST_FIX_LEAK 담당이라 제외.
    # 보고의 명시적 양수 개수만 사용하며 본문 인용이나 재리뷰 이력으로 지우지 않는다.
    for i, s in enumerate(steps):
        if not (s.must_fix and i + 1 < len(steps)):
            continue
        if s.agent not in MUST_FIX_GATE_AGENTS:
            continue
        verdict = _resolved_verdict(s)
        if verdict not in MUST_FIX_GHOST_PASS_ENUMS:
            continue
        findings.append(WasteFinding(
            pattern="MUST_FIX_GHOST",
            severity="MEDIUM",
            step_idx=i,
            agent=s.agent,
            detail=(
                f"step {i} ({s.agent}) {verdict} 결론인데 MUST FIX 개수가 양수 — "
                "결론과 개수의 일관성을 확인해야 합니다"
            ),
            fix=f"agents/{s.agent}.md 결론 일관성 — 미해결 MUST FIX 가 있으면 PASS 가 아니라 FAIL",
        ))

    # issue #383 B3 — MUST_FIX_LEAK. 마지막 step 의 must_fix=True (= caveat 신호)
    # 는 MUST_FIX_GHOST 룰이 *다음 step 없음* 으로 skip → wastes 비어있는
    # 회귀 발생 (jajang run-459cce99 impl-validator 케이스). 사용자에게 caveat
    # 통지 누락 회피 위해 wastes 1+ 써서 회귀 차단.
    # 마지막 보고의 양수 개수는 재리뷰 여부와 무관하게 미해결이다.
    last = steps[-1] if steps else None
    leak_rounds = _rounds_from_steps(steps) if steps else []
    last_unresolved = bool(leak_rounds and unresolved_must_fix_flags(leak_rounds)[-1])
    if last and last_unresolved:
        # 체인 없는 게이트 PASS 는 GHOST 와 같은 "확인 필요" 수준이다. 그 케이스가
        # 마지막 step 이라는 이유만으로 HIGH 가 되면 severity 가 위치에 따라 갈린다.
        gate_pass_without_chain = (
            last.agent in MUST_FIX_GATE_AGENTS
            and leak_rounds[-1][3] in MUST_FIX_GHOST_PASS_ENUMS
        )
        findings.append(WasteFinding(
            pattern="MUST_FIX_LEAK",
            severity="MEDIUM" if gate_pass_without_chain else "HIGH",
            step_idx=len(steps) - 1,
            agent=last.agent,
            detail=f"마지막 step ({last.agent}) must_fix=True — caveat 통지 의무",
            fix="loop-procedure.md 의 7b — 주의사항 확인 분기 — 사용자 위임 + 메모리 candidate emit",
        ))

    # SPEC_GAP_LOOP — 현행 agent들의 SPEC_GAP_FOUND cycle 한도 초과
    spec_gap_steps = [s for s in steps if _resolved_verdict(s) == "SPEC_GAP_FOUND"]
    spec_gap_count = len(spec_gap_steps)
    if spec_gap_count > 2:
        gap_agent = spec_gap_steps[-1].agent
        findings.append(WasteFinding(
            pattern="SPEC_GAP_LOOP",
            severity="MEDIUM",
            step_idx=-1,
            agent=gap_agent,
            detail=f"SPEC_GAP_FOUND {spec_gap_count}회 — cycle 한도 2 초과",
            fix="module-architect 보강 또는 사용자 위임",
        ))

    # issue #392 — EXTERNAL_VERIFIED_MISSING 폐기 (정신 위반 — 약속-실측 검사).

    # issue #392 — PARTIAL_LOOP 폐기 (hardcoded ≥3 임계값 = 정신 위반).

    # END_STEP_SKIP (DCN-CHG-20260430-37) — sub-agent invocation > ledger receipt.
    # 메인 distract → end-step 호출 skip → receipt 누락. DCN-30-25 STEP COUNT WARN /
    # DCN-30-33 STALE STEP WARN 의 사후 측정 보완.
    if invocations:
        from collections import Counter
        inv_count_per_agent = Counter(i["agent"] for i in invocations)
        step_count_per_agent = Counter(s.agent for s in steps)
        for agent_name, inv_n in inv_count_per_agent.items():
            step_n = step_count_per_agent.get(agent_name, 0)
            # margin 1 — sub-agent self-recurse 등 false positive 회피.
            if inv_n > step_n + 1:
                findings.append(WasteFinding(
                    pattern="END_STEP_SKIP",
                    severity="HIGH",
                    step_idx=-1,
                    agent=agent_name,
                    detail=f"{agent_name} invocations={inv_n} > steps={step_n} "
                           f"(diff={inv_n-step_n}) — end-step 호출 누락 의심.",
                    fix="commands/<skill>.md begin/end-step 1:1 의무 (DCN-30-25 / DCN-30-33). "
                        "메인 distract 회피 — Agent 직후 즉시 end-step.",
                ))

    return findings


# impl-validator FAIL 비율 — 현재 prose 결론의 FAIL만 센다.
_PR_REVIEWER_FAIL = {"FAIL"}
# FAIL 비율 분모 — 결론으로 인정하는 verdict 전체.
_PR_REVIEWER_VERDICTS = {"PASS"} | _PR_REVIEWER_FAIL

DEFAULT_RECURRENCE_THRESHOLD = 3

_IMPROVEMENT_SUGGESTION = (
    "자동 박제 없음. 재발 원인을 확인한 뒤 룰 추가, skill 박제, 또는 기존 룰 제거 "
    "중 하나를 사용자 결정으로 분리합니다."
)


def _step_verdict(step) -> str:
    """현재 prose SSOT에서 추출한 verdict를 반환한다."""
    return step.conclusion_enum or ""


def _repo_path_for_run(run_dir: Path) -> Optional[Path]:
    """run_dir(...<repo>/.claude/harness-state/.sessions/<sid>/runs/<rid>)에서
    repo root 추출 — 호출 수 집계 입력."""
    for p in run_dir.parents:
        if p.name == ".claude":
            return p.parent
    return None


@dataclass
class ImprovementCandidate:
    pattern: str
    count: int
    threshold: int
    source: str
    suggestion: str


@dataclass
class FleetReport:
    run_count: int
    by_entry_point: dict
    agent_conclusions: dict  # agent -> {enum: count}
    pr_reviewer_fail_ratio: Optional[float]
    pr_reviewer_rejection_count: int
    pr_reviewer_review_count: int
    escalate_count: int
    blocked_event_count: int
    pr_created_count: int
    pr_merged_count: int
    pr_merge_success_count: int
    pr_merge_orphan_count: int
    pr_merge_success_ratio: Optional[float]
    waste_top: list  # [(pattern, count), ...] count desc
    waste_counts: dict  # complete, untruncated pattern -> count mapping
    success_measurable: bool
    recurrence_threshold: int
    improvement_candidates: list[ImprovementCandidate]
    waste_limit: int = 10
    # waste 를 관측할 수 있는 run 수 (요약 기록만 남은 run 제외). waste 비율의 분모.
    waste_observed_run_count: int = 0


def _build_improvement_candidates(
    waste_counter: Counter,
    *,
    threshold: int = DEFAULT_RECURRENCE_THRESHOLD,
) -> list[ImprovementCandidate]:
    """Return recurrent waste candidates only.

    GOOD 사례나 raw note 는 입력 자체가 아니므로 집계되지 않는다. 후보는 제안일 뿐이며
    CLAUDE.md·룰·스킬·문서를 자동 수정하지 않는다.
    """
    threshold = max(int(threshold), 1)
    candidates: list[ImprovementCandidate] = []
    for pattern, count in sorted(waste_counter.items(), key=lambda kv: (-kv[1], kv[0])):
        if count < threshold:
            continue
        candidates.append(ImprovementCandidate(
            pattern=pattern,
            count=count,
            threshold=threshold,
            source="run_review.waste",
            suggestion=_IMPROVEMENT_SUGGESTION,
        ))
    return candidates


def _run_entry_point(run_dir: Path) -> Optional[str]:
    """run_started 이벤트에서 entry_point(없으면 mode) 추출."""
    for ev in ledger.read_events_at(run_dir):
        if ev.get("event") == "run_started":
            return ev.get("entry_point") or ev.get("mode")
    return None


_PR_URL_NUMBER_RE = re.compile(r"/pull/([0-9]+)(?:\b|$)")


def _pr_event_key(event: dict, run_dir: Path, index: int) -> str:
    """PR lifecycle event dedupe/match key.

    `pr_number` 가 있으면 repo 경로와 조합해 cross-project #1 충돌을 피한다.
    URL 이 있으면 repo slug 가 이미 들어 있으므로 URL 또는 URL 의 PR 번호를 쓴다.
    둘 다 없으면 ratio 매칭에 쓸 수 없는 orphan event 로 고유화한다.
    """
    url = event.get("url")
    if isinstance(url, str) and url:
        m = _PR_URL_NUMBER_RE.search(url)
        if m:
            return f"url-pr:{url[:url.index('/pull/')]}#pr:{m.group(1)}"
        return f"url:{url}"

    pr_number = event.get("pr_number")
    if pr_number is not None and str(pr_number).strip():
        repo = _repo_path_for_run(run_dir) or run_dir
        return f"repo:{Path(repo).resolve()}#pr:{pr_number}"

    return f"event:{run_dir}:{index}"


def _event_at_or_before(event: dict, cutoff: Optional[datetime]) -> bool:
    if cutoff is None:
        return True
    value = event.get("ts")
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc) <= cutoff.astimezone(timezone.utc)


def _run_event_counts(
    run_dir: Path,
    event_cutoff: Optional[datetime] = None,
) -> tuple[int, set[str], set[str]]:
    """(blocked 이벤트 수, pr_created keys, pr_merged keys) — 1회 스캔."""
    blocked = 0
    pr_created: set[str] = set()
    pr_merged: set[str] = set()
    for idx, ev in enumerate(ledger.read_events_at(run_dir)):
        if not _event_at_or_before(ev, event_cutoff):
            continue
        e = ev.get("event")
        if e == "blocked":
            blocked += 1
        elif e == "pr_created":
            pr_created.add(_pr_event_key(ev, run_dir, idx))
        elif e == "pr_merged":
            pr_merged.add(_pr_event_key(ev, run_dir, idx))
    return blocked, pr_created, pr_merged


def aggregate_runs(
    run_dirs: list,
    *,
    top: int = 10,
    recurrence_threshold: int = DEFAULT_RECURRENCE_THRESHOLD,
    repo_override=None,
    event_cutoff: Optional[datetime] = None,
    summaries: Sequence[dict] = (),
    summary_root: Optional[Path] = None,
) -> FleetReport:
    """run_dir 목록(+ run 디렉토리가 삭제된 run 의 요약 기록)을 fleet 집계한다.

    repo_override: 호출 수 집계 기준 repo. 지정 시 모든 run 에
    적용. **worktree 한계** — run_dir(ledger)은 git-common-dir 때문에 항상 main repo
    의 .claude/harness-state 아래 있지만, Claude 세션 JSONL 은 *실행 cwd*(worktree
    경로)로 키잉된다. 따라서 worktree run 은 run_dir 에서 repo 를 유추하면 세션 JSONL
    을 못 찾아 cost·invocation 의존 waste(END_STEP_SKIP)가 누락된다. prose/ledger
    기반 지표(결론 분포 / FAIL 비율 / escalate / blocked / MUST_FIX waste)
    는 run_dir 만으로 산출되어 영향 없다. cost/invocation 정확도가 필요하면 그 run 이
    실행된 cwd(worktree 포함)를 --repo 로 지정한다 (run_started 가 cwd 미기록 — #766).
    """
    by_entry_point: Counter = Counter()
    agent_conclusions: dict = defaultdict(Counter)
    escalate_count = 0
    blocked_event_count = 0
    pr_created_keys: set[str] = set()
    pr_merged_keys: set[str] = set()
    waste_counter: Counter = Counter()

    run_count = 0
    for run_dir in run_dirs:
        # 절대경로화 — 상대 sessions-root 로 호출되면 run_dir 도 상대라
        # _repo_path_for_run 이 "." 를 반환, find_session_jsonls 의
        # Claude project key 인코딩이 어긋나 cost/invocation waste 가 누락된다.
        run_dir = Path(run_dir).resolve()
        run_count += 1

        ep = _run_entry_point(run_dir)
        if ep:
            by_entry_point[ep] += 1

        blocked, created, merged = _run_event_counts(run_dir, event_cutoff)
        blocked_event_count += blocked
        pr_created_keys.update(created)
        pr_merged_keys.update(merged)

        repo_path = repo_override or _repo_path_for_run(run_dir) or run_dir
        steps = run_review.parse_steps(run_dir, event_cutoff=event_cutoff)
        invocations = run_review.session_invocations(steps, Path(repo_path))
        for s in steps:
            verdict = _step_verdict(s)
            if verdict:
                agent_conclusions[s.agent][verdict] += 1
                # ESCALATE / IMPLEMENTATION_ESCALATE / UX_FLOW_ESCALATE 등 변종 포함.
                if "ESCALATE" in verdict:
                    escalate_count += 1

        for w in detect_wastes(steps, invocations):
            waste_counter[w.pattern] += 1

    # run 디렉토리가 삭제돼 요약 기록(`run-summaries.jsonl`)만 남은 run 도 같은 집계에 합친다.
    # PR key 를 같은 집합에 모아야 생성·merge 이벤트가 서로 다른 run 에 있어도 짝이 맞고 중복이
    # 제거된다. 요약에는 waste 근거(prose·세션 JSONL)가 없어 waste 관측 분모에서는 뺀다.
    waste_observed_run_count = run_count
    for record in summaries:
        run_count += 1
        run_dir = (
            Path(summary_root or ".").resolve() / ".claude" / "harness-state" / ".sessions"
            / str(record.get("session_id")) / "runs" / str(record.get("run_id"))
        )
        entry_point = record.get("entry_point")
        if entry_point:
            by_entry_point[entry_point] += 1
        for step in record.get("steps") or []:
            verdict = step.get("conclusion") or ""
            if verdict and _event_at_or_before(step, event_cutoff):
                agent_conclusions[step.get("agent", "?")][verdict] += 1
                if "ESCALATE" in verdict:
                    escalate_count += 1
        for idx, event in enumerate(record.get("events") or []):
            if not _event_at_or_before(event, event_cutoff):
                continue
            kind = event.get("event")
            if kind == "blocked":
                blocked_event_count += 1
            elif kind == "pr_created":
                pr_created_keys.add(_pr_event_key(event, run_dir, idx))
            elif kind == "pr_merged":
                pr_merged_keys.add(_pr_event_key(event, run_dir, idx))

    # impl-validator FAIL 비율: FAIL / (PASS+FAIL)
    pr = agent_conclusions.get("impl-validator", {})
    denom = sum(c for v, c in pr.items() if v in _PR_REVIEWER_VERDICTS)
    fail_n = sum(c for v, c in pr.items() if v in _PR_REVIEWER_FAIL)
    fail_ratio = (fail_n / denom) if denom else None

    pr_success_keys = pr_created_keys & pr_merged_keys
    pr_created_count = len(pr_created_keys)
    pr_merged_count = len(pr_merged_keys)
    pr_merge_success_count = len(pr_success_keys)
    pr_merge_orphan_count = len(pr_merged_keys - pr_created_keys)
    pr_merge_success_ratio = (
        pr_merge_success_count / pr_created_count if pr_created_count else None
    )
    recurrence_threshold = max(int(recurrence_threshold), 1)

    return FleetReport(
        run_count=run_count,
        by_entry_point=dict(by_entry_point),
        agent_conclusions={a: dict(c) for a, c in agent_conclusions.items()},
        pr_reviewer_fail_ratio=fail_ratio,
        pr_reviewer_rejection_count=fail_n,
        pr_reviewer_review_count=denom,
        escalate_count=escalate_count,
        blocked_event_count=blocked_event_count,
        pr_created_count=pr_created_count,
        pr_merged_count=pr_merged_count,
        pr_merge_success_count=pr_merge_success_count,
        pr_merge_orphan_count=pr_merge_orphan_count,
        pr_merge_success_ratio=pr_merge_success_ratio,
        waste_top=waste_counter.most_common(top),
        waste_counts=dict(waste_counter),
        success_measurable=pr_merge_success_ratio is not None,
        recurrence_threshold=recurrence_threshold,
        improvement_candidates=_build_improvement_candidates(
            waste_counter,
            threshold=recurrence_threshold,
        ),
        waste_limit=top,
        waste_observed_run_count=waste_observed_run_count,
    )


def aggregate_sessions(sessions_root, *, entry_point: Optional[str] = None,
                       top: int = 10,
                       recurrence_threshold: int = DEFAULT_RECURRENCE_THRESHOLD,
                       repo_override=None,
                       event_cutoff: Optional[datetime] = None) -> FleetReport:
    """sessions-root 아래 모든 run 을 집계한다. entry_point 지정 시 그 진입점만."""
    sessions_root = Path(sessions_root)
    run_dirs = run_review.list_runs(sessions_root)
    if entry_point:
        run_dirs = [r for r in run_dirs if _run_entry_point(r) == entry_point]
    return aggregate_runs(
        run_dirs,
        top=top,
        recurrence_threshold=recurrence_threshold,
        repo_override=repo_override,
        event_cutoff=event_cutoff,
    )


def _fmt_ratio(r: Optional[float]) -> str:
    return "측정 불가 (표본 0)" if r is None else f"{r * 100:.1f}%"


def render_markdown(report: FleetReport) -> str:
    lines: list = []
    lines.append("# dcNess fleet 집계 (cross-run)")
    lines.append("")
    lines.append(f"- 총 run: **{report.run_count}**")
    if report.by_entry_point:
        ep = " / ".join(f"{k} {v}" for k, v in
                        sorted(report.by_entry_point.items(),
                               key=lambda kv: -kv[1]))
        lines.append(f"- entry_point 분포: {ep}")
    lines.append(
        f"- review rejection(impl-validator FAIL) 비율: "
        f"**{_fmt_ratio(report.pr_reviewer_fail_ratio)}** "
        f"({report.pr_reviewer_rejection_count}/{report.pr_reviewer_review_count})"
    )
    lines.append(f"- escalate 결론 수: {report.escalate_count}")
    lines.append(f"- blocked 이벤트 수: {report.blocked_event_count}")
    if report.pr_merge_success_ratio is None:
        lines.append(
            "- PR 머지 성공률: 측정 불가 "
            f"(pr_created 이벤트 0, pr_merged 이벤트 {report.pr_merged_count}; "
            "synthetic 추정 없음)"
        )
    else:
        lines.append(
            f"- PR 머지 성공률: **{_fmt_ratio(report.pr_merge_success_ratio)}** "
            f"({report.pr_merge_success_count}/{report.pr_created_count}; "
            f"pr_merged 이벤트 {report.pr_merged_count})"
        )
    if report.pr_merge_orphan_count:
        lines.append(
            f"- PR 머지 orphan 이벤트: {report.pr_merge_orphan_count} "
            "(matching pr_created 없음 — 성공률 분자에서 제외)"
        )
    lines.append("")

    lines.append("## agent 별 결론 분포")
    lines.append("")
    lines.append("| agent | 결론 (count) |")
    lines.append("|---|---|")
    for agent in sorted(report.agent_conclusions):
        dist = report.agent_conclusions[agent]
        cell = ", ".join(f"{k}:{v}" for k, v in
                         sorted(dist.items(), key=lambda kv: -kv[1]))
        lines.append(f"| {agent} | {cell} |")
    lines.append("")

    lines.append(f"## waste finding top {report.waste_limit}")
    lines.append("")
    if report.waste_top:
        lines.append("| pattern | count |")
        lines.append("|---|---|")
        for pattern, count in report.waste_top:
            lines.append(f"| {pattern} | {count} |")
    else:
        lines.append("(검출된 waste 없음)")
    lines.append("")

    lines.append(f"## 재발 기반 개선 후보 (threshold {report.recurrence_threshold})")
    lines.append("")
    if report.improvement_candidates:
        lines.append("| pattern | count | suggestion |")
        lines.append("|---|---:|---|")
        for candidate in report.improvement_candidates:
            lines.append(
                f"| {candidate.pattern} | {candidate.count} | {candidate.suggestion} |"
            )
    else:
        lines.append("(임계 도달 후보 없음 — GOOD 사례는 집계 대상이 아닙니다.)")
    lines.append("")
    lines.append("자동 수정 없음 — 후보 표면화까지만 수행하고 박제 여부는 사용자가 결정합니다.")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(
        description="여러 run(ledger.jsonl)을 fleet 집계 (#766)")
    ap.add_argument("sessions_root", nargs="?", default=None,
                    help=".claude/harness-state/.sessions 경로 "
                         "(생략 시 cwd 기준 자동 탐색)")
    ap.add_argument("--entry-point", default=None,
                    help="impl / design 등 특정 진입점만 집계")
    ap.add_argument("--top", type=int, default=10, help="waste top-N (기본 10)")
    ap.add_argument(
        "--recurrence-threshold",
        type=int,
        default=DEFAULT_RECURRENCE_THRESHOLD,
        help="개선 후보로 표면화할 동일 waste pattern 반복 임계값 (기본 3)",
    )
    ap.add_argument("--repo", default=None,
                    help="cost/invocation 산출 기준 repo (세션 JSONL 위치). "
                         "worktree run 의 정확한 cost/END_STEP_SKIP 가 필요할 때 "
                         "그 run 이 실행된 cwd 지정. 미지정 시 run 경로에서 유추.")
    ap.add_argument("--json", action="store_true", help="JSON 출력")
    args = ap.parse_args(argv)

    sessions_root: Optional[Path]
    if args.sessions_root:
        sessions_root = Path(args.sessions_root)
    else:
        sessions_root = run_review._detect_sessions_root(Path.cwd())
        if sessions_root is None:
            print("sessions-root 를 찾지 못했습니다. 경로를 인자로 지정하세요.",
                  file=sys.stderr)
            return 2

    # --repo 는 절대경로로 resolve — find_session_jsonls 가 Claude project key 를
    # 절대 cwd 기준으로 인코딩하므로 `--repo .` 같은 상대경로는 키가 어긋난다.
    repo_override = Path(args.repo).resolve() if args.repo else None
    report = aggregate_sessions(sessions_root, entry_point=args.entry_point,
                                top=args.top,
                                recurrence_threshold=args.recurrence_threshold,
                                repo_override=repo_override)

    if args.json:
        print(json.dumps({
            "run_count": report.run_count,
            "by_entry_point": report.by_entry_point,
            "agent_conclusions": report.agent_conclusions,
            "pr_reviewer_fail_ratio": report.pr_reviewer_fail_ratio,
            "pr_reviewer_rejection_count": report.pr_reviewer_rejection_count,
            "pr_reviewer_review_count": report.pr_reviewer_review_count,
            "escalate_count": report.escalate_count,
            "blocked_event_count": report.blocked_event_count,
            "pr_created_count": report.pr_created_count,
            "pr_merged_count": report.pr_merged_count,
            "pr_merge_success_count": report.pr_merge_success_count,
            "pr_merge_orphan_count": report.pr_merge_orphan_count,
            "pr_merge_success_ratio": report.pr_merge_success_ratio,
            "waste_top": report.waste_top,
            "waste_counts": report.waste_counts,
            "success_measurable": report.success_measurable,
            "recurrence_threshold": report.recurrence_threshold,
            "improvement_candidates": [
                {
                    "pattern": candidate.pattern,
                    "count": candidate.count,
                    "threshold": candidate.threshold,
                    "source": candidate.source,
                    "suggestion": candidate.suggestion,
                }
                for candidate in report.improvement_candidates
            ],
        }, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
