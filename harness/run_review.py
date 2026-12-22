"""실행 기록을 조회하고 시작·완료 시각과 원문 위치를 반환한다."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from harness.context_docs import audit_claude_md_file, summarize_references
from harness.report_conclusion import parse_report
from harness.session_state import StateFormatError

# Reuse existing pricing util.
try:
    from harness.efficiency.analyze_sessions import price_for
except Exception:
    def price_for(_model: str) -> dict:  # type: ignore
        return {"in": 15.0, "out": 75.0, "cw5": 18.75, "cw1h": 30.0, "cr": 1.50}

# sub-agent invocation 을 run step 에 연결할 때 쓰는 dcness agent 이름.
DCNESS_AGENT_NAMES = {
    "module-architect",
    "system-architect",
    "build-worker",
    "impl-validator",
    "architecture-validator",
    "product-acceptance",
    "tech-reviewer",
    "designer",
    "ux-architect",
}

# issue #383 B1 — window padding. step.ts = end-step 호출 시각이므로
# sub-agent TUR ts (완료 시각) 는 first_ts 보다 약간 이전. padding 없으면
# 첫 step metric 매번 누락. ±60s 여유로 jajang 실측 8s off-by-N 흡수.
WINDOW_TS_PADDING = timedelta(seconds=60)

# issue #770/#771 — MUST_FIX_GHOST 는 *게이트* agent 가 advance 결론을 내면서 미해결
# MUST FIX 를 남긴 모순만 검출한다 (producer 의 must_fix·reviewer FAIL 은 정상 흐름).
# 게이트 = PASS/FAIL 결론으로 진행을 막는 read-only 검증/리뷰/검수 agent.
# hardcode 대신 권한 metadata 에서 *파생* — agent_boundary.ALLOW_MATRIX 의 *빈 허용*
# (Write 권한 0 = read-only) agent 가 곧 게이트다 (code/architecture-validator,
# impl-validator, architecture-validator, product-acceptance 자동 포함). tech-reviewer 는 자기
# 보고서를 쓰므로 빈 허용은 아니지만 PASS/FAIL/ESCALATE 게이트라 명시 추가.
# 이렇게 단일 SSOT 에서 파생하면 게이트가 늘어도 본 집합이 자동으로 따라간다 (#771
# whack-a-mole 종료 — 게이트 하나씩 누락되던 hardcode 회귀 차단).
def _derive_gate_agents() -> set[str]:
    try:
        from harness.agent_boundary import ALLOW_MATRIX
        read_only = {a for a, paths in ALLOW_MATRIX.items() if not paths}
    except Exception:
        read_only = {
            "impl-validator",
            "architecture-validator",
            "product-acceptance",
        }
    return read_only | {"tech-reviewer"}


MUST_FIX_GATE_AGENTS = _derive_gate_agents()
MUST_FIX_GHOST_PASS_ENUMS = {"PASS"}


def unresolved_must_fix_flags(rounds: list[tuple]) -> list[bool]:
    """Track explicit positive counts until a later clean PASS for the same role.

    A current positive count is never reinterpreted as a citation. Earlier failures
    can be resolved by rework followed by PASS with a zero count.
    """
    normalized = [_normalize_round(entry) for entry in rounds]
    flags: list[bool] = []
    for idx, (agent, _mode, must_fix, verdict) in enumerate(normalized):
        if not must_fix:
            flags.append(False)
            continue
        if agent not in MUST_FIX_GATE_AGENTS:
            # producer 의 must_fix 재진술은 원래 게이트 신호가 아니다.
            flags.append(True)
            continue
        flags.append(not _closed_by_later_pass(normalized, idx))
    return flags


def _normalize_round(entry: tuple) -> tuple[str, Optional[str], bool, str]:
    agent, mode, must_fix, verdict = entry
    return str(agent or ""), mode, bool(must_fix), str(verdict or "")


def _same_role_indices(rounds: list[tuple], idx: int) -> tuple[str, Optional[str]]:
    return rounds[idx][0], rounds[idx][1]


def _closed_by_later_pass(rounds: list[tuple], idx: int) -> bool:
    """이후 rework 를 거쳐 같은 역할이 PASS 로 닫았는가.

    라운드가 여러 번이면 중간 FAIL 에서 멈추지 않고 마지막 결론까지 본다. 실제
    재리뷰는 `FAIL → rework → FAIL → rework → PASS` 처럼 반복될 수 있다.
    """
    role = _same_role_indices(rounds, idx)
    last_same_role = -1
    for j in range(idx + 1, len(rounds)):
        if (rounds[j][0], rounds[j][1]) == role:
            last_same_role = j
    if last_same_role < 0:
        return False
    if rounds[last_same_role][2] or rounds[last_same_role][3] not in MUST_FIX_GHOST_PASS_ENUMS:
        return False
    return any(
        (rounds[k][0], rounds[k][1]) != role for k in range(idx + 1, last_same_role)
    )


def _rounds_from_steps(steps) -> list[tuple[str, Optional[str], bool, str]]:
    return [
        (
            s.agent,
            s.mode,
            bool(s.must_fix),
            _resolved_verdict(s),
        )
        for s in steps
    ]


def _resolved_verdict(step) -> str:
    """현재 prose SSOT에서 추출한 step verdict."""
    return parse_report(step.prose_full or step.prose_excerpt, agent=step.agent).conclusion

# ── 데이터 모델 ────────────────────────────────────────────────────────

@dataclass
class StepRecord:
    idx: int
    ts: str
    agent: str
    mode: Optional[str]
    enum: str
    must_fix: bool
    prose_excerpt: str
    prose_full: str = ""
    elapsed_s: Optional[int] = None
    # DCN-CHG-20260430-20: per-Agent metrics from CC session JSONL toolUseResult.
    duration_ms: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    matched_invocation: bool = False
    # DCN-CHG-20260430-37: tool_use_count — TOOL_USE_OVERFLOW 검출 + DCN-30-36 hint 짝.
    tool_use_count: int = 0
    # issue #383 B4 — prose 본문 끝 결론 enum.
    # prose-only mode helper sentinel = `PROSE_LOGGED` → agent prose
    # 결론 줄 값만 표시하며 구형 보고는 판정 불가로 표시한다.
    # 을 표시 단계에서 추출. 부재 시 빈 문자열 (= sentinel 그대로 표시 fallback).
    conclusion_enum: str = ""
    # 결론 줄을 읽지 못한 사유 (결론 줄 공통 판정의 오류 문구). 읽었으면 빈 문자열.
    conclusion_error: str = ""
    # 같은 run finding의 재발 판정 근거로 ledger prose_file 경로를 보존한다.
    prose_file: str = ""

@dataclass
class ContextAuditFinding:
    pattern: str
    severity: str  # WARN / CANDIDATE / INFO
    source: str
    detail: str
    suggestion: str


def _read_context_doc(repo_path: Path, name: str) -> tuple[Path, str, bool]:
    path = repo_path / name
    try:
        return path, path.read_text(encoding="utf-8", errors="ignore"), path.is_file()
    except Exception:
        return path, "", False


def audit_context_docs(repo_path: Path) -> list[ContextAuditFinding]:
    """Return read-only CLAUDE.md/AGENTS.md freshness candidates.

    This intentionally reports candidates only. It never edits project-owned
    context docs because CLAUDE.md/AGENTS.md are user-owned SSOT files.
    """
    repo_path = repo_path.resolve()
    findings: list[ContextAuditFinding] = []

    claude_path, _, has_claude = _read_context_doc(repo_path, "CLAUDE.md")
    agents_path, agents_text, has_agents = _read_context_doc(repo_path, "AGENTS.md")

    if not has_claude:
        findings.append(ContextAuditFinding(
            pattern="CLAUDE_MISSING",
            severity="WARN",
            source=str(claude_path.relative_to(repo_path)),
            detail="프로젝트 루트에 CLAUDE.md 가 없어 세션 규칙 SSOT 를 찾을 수 없습니다.",
            suggestion="/init-dcness 가 공식 구조 기반 CLAUDE.md seed 를 생성할 수 있습니다.",
        ))
    if has_claude:
        claude_audit = audit_claude_md_file(repo_path)
        if not claude_audit.has_cold_start_anchor:
            findings.append(ContextAuditFinding(
                pattern="CLAUDE_COLD_START_ANCHOR_MISSING",
                severity="CANDIDATE",
                source="CLAUDE.md",
                detail="dcNess Cold Start 앵커가 없어 다음 작업과 live issue/label 조회 경로가 세션 시작 문서에 없습니다.",
                suggestion="/init-dcness 는 기존 내용을 변경하지 않고 앵커만 append 할 수 있습니다.",
            ))
        if claude_audit.line_count >= 200:
            findings.append(ContextAuditFinding(
                pattern="CLAUDE_LINE_COUNT",
                severity="CANDIDATE",
                source="CLAUDE.md",
                detail=f"CLAUDE.md {claude_audit.line_count}줄; 200줄 미만 권장 기준 초과",
                suggestion="내용을 검토하여 200줄 미만으로 압축할 후보를 분리합니다.",
            ))
        if claude_audit.broken_references:
            findings.append(ContextAuditFinding(
                pattern="CLAUDE_STALE_REFERENCE",
                severity="CANDIDATE",
                source="CLAUDE.md",
                detail="존재하지 않는 path 참조: " + summarize_references(claude_audit.broken_references),
                suggestion="path 를 현재 파일 구조와 맞추거나 참조가 필요 없으면 사용자 승인 후 제거합니다.",
            ))

    if not has_agents:
        findings.append(ContextAuditFinding(
            pattern="AGENTS_MISSING",
            severity="INFO",
            source=str(agents_path.relative_to(repo_path)),
            detail="AGENTS.md 가 없어 외부 에이전트용 CLAUDE.md 참조 안내 경로가 없습니다.",
            suggestion="외부 에이전트 협업이 필요한 프로젝트라면 CLAUDE.md 를 참조하는 얇은 AGENTS.md 생성 후보입니다.",
        ))
    elif "CLAUDE.md" not in agents_text:
        findings.append(ContextAuditFinding(
            pattern="AGENTS_REFERENCES_CLAUDE_MISSING",
            severity="CANDIDATE",
            source="AGENTS.md",
            detail="AGENTS.md 가 CLAUDE.md 를 참조하지 않아 작업 규칙이 중복·분기될 수 있습니다.",
            suggestion="AGENTS.md 는 규칙 재기술 대신 CLAUDE.md 를 SSOT 로 가리키는 얇은 안내로 정리할지 검토합니다.",
        ))

    return findings


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_context_audit_section(repo_path: Path) -> str:
    findings = audit_context_docs(repo_path)
    lines = [
        "## CLAUDE.md/AGENTS.md 현행화 후보",
        "",
        "이 섹션은 read-only context audit 입니다. CLAUDE.md/AGENTS.md 를 자동 수정하지 않습니다.",
        "",
    ]
    if not findings:
        lines.append("- 후보 없음 — 이번 run 에서 CLAUDE.md/AGENTS.md 반영 신호가 없습니다.")
        lines.append("")
        return "\n".join(lines)

    lines.append("| severity | pattern | source | detail | suggestion |")
    lines.append("|---|---|---|---|---|")
    for finding in findings:
        lines.append(
            f"| {finding.severity} | `{finding.pattern}` | {_md_cell(finding.source)} | "
            f"{_md_cell(finding.detail)} | {_md_cell(finding.suggestion)} |"
        )
    lines.append("")
    lines.append("- 반영은 사용자 승인 후 별도 docs PR 로 진행합니다.")
    lines.append("- 프로젝트 공통 규칙이 아니면 CLAUDE.md/AGENTS.md 대신 agent prompt 수정을 우선합니다.")
    lines.append("")
    return "\n".join(lines)


# ── Run discovery ─────────────────────────────────────────────────────

def list_runs(sessions_root: Path) -> list[Path]:
    """`.sessions/{sid}/runs/{rid}/` 디렉토리 list (mtime 내림차순) — implicit --latest/--list 후보.

    이슈 #587 (codex review): run-review 는 *끝난* run 분석 도구다.
    - ledger-backed run(ledger.jsonl): `run_finished` event 와 유효 step_completed 가
      둘 다 있어야 포함한다. 신규 ledger 는 begin-run 부터 event 를 쓰므로, 첫
      step_completed 후 end-run 전의 partial active run 이 implicit --latest 로
      선택돼 미완 리포트가 나오는 것을 막고, step 없는 완료 run 도 제외한다.
      (명시 `--run-id` 는 find_run_dir 직접 탐색으로 partial 도 분석 가능.)
    """
    from harness import ledger

    if not sessions_root.exists():
        return []
    runs = []
    for sid_dir in sessions_root.iterdir():
        runs_dir = sid_dir / "runs"
        if not runs_dir.is_dir():
            continue
        for rid_dir in runs_dir.iterdir():
            try:
                events = ledger.read_events_at(rid_dir)
            except StateFormatError as exc:
                print(f"[run-review] invalid run skipped: {exc}", file=sys.stderr)
                continue
            if not events:
                continue
            has_step = any(e.get("event") == "step_completed" for e in events)
            if has_step and any(e.get("event") == "run_finished" for e in events):
                runs.append(rid_dir)
    return sorted(runs, key=lambda p: p.stat().st_mtime, reverse=True)


def find_run_dir(sessions_root: Path, run_id: Optional[str], use_latest: bool) -> Optional[Path]:
    if run_id:
        if Path(run_id).name != run_id or run_id == "..":
            return None
        for rd in list_runs(sessions_root):
            if rd.name == run_id:
                return rd
        # ledger에 아직 step이 없는 부분 완료 run도 명시 ID로는 탐색한다.
        for sid_dir in sessions_root.iterdir():
            runs_dir = sid_dir / "runs"
            if not runs_dir.is_dir():
                continue
            cand = runs_dir / run_id
            if cand.is_dir():
                return cand
        return None
    if use_latest:
        runs = list_runs(sessions_root)
        return runs[0] if runs else None
    return None


def _parse_iso(ts: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def parse_steps(
    run_dir: Path,
    *,
    event_cutoff: Optional[datetime] = None,
) -> list[StepRecord]:
    # ledger.jsonl 의 현재 step_completed receipt를 읽는다.
    from harness import ledger

    steps: list[StepRecord] = []
    events = ledger.read_events_at(run_dir)
    raw = list(_completed_steps(events))
    if event_cutoff is not None:
        raw = [
            rec
            for rec in raw
            if (parsed := _parse_iso(rec.get("ts", ""))) is not None
            and parsed <= event_cutoff
        ]
    if not raw:
        return steps

    for idx, rec in enumerate(raw):
        agent = rec.get("agent", "?")
        mode = rec.get("mode")
        prose_full = ""

        # prose_file: end-step 이 기록한 절대 경로 → 직접 읽기
        prose_file = rec.get("prose_file")
        if prose_file:
            p = Path(prose_file)
            if p.exists():
                try:
                    prose_full = p.read_text(encoding="utf-8")
                except OSError:
                    pass

        result = parse_report(prose_full, agent=agent)
        must_fix = bool(result.must_fix_count)

        steps.append(StepRecord(
            idx=idx,
            elapsed_s=rec["elapsed_s"],
            ts=rec.get("ts", ""),
            agent=agent,
            mode=mode,
            enum=rec.get("enum", ""),
            must_fix=must_fix,
            prose_excerpt=rec.get("prose_excerpt", ""),
            prose_full=prose_full,
            conclusion_enum=result.conclusion,
            conclusion_error=result.error,
            prose_file=str(prose_file or ""),
        ))

    return steps


def _seconds(start, end):
    a, b = _parse_iso(start), _parse_iso(end)
    if not a or not b or (a.tzinfo is None) != (b.tzinfo is None) or b < a:
        return None
    return int((b - a).total_seconds())


def _completed_steps(events: list[dict]):
    active = None
    for row in events:
        kind = row.get("event")
        if kind == "step_started":
            active = row
        elif kind in ("step_aborted", "run_blocked", "run_started", "run_finished"):
            active = None
        elif kind == "step_completed":
            elapsed = None
            if active and all(active.get(k) == row.get(k) for k in ("agent", "mode")):
                elapsed = _seconds(active.get("ts"), row.get("ts"))
            yield dict(row, elapsed_s=elapsed)
            active = None


def timings(events: list[dict]) -> dict:
    start = next((e.get("ts") for e in events if e.get("event") == "run_started"), None)
    end = next((e.get("ts") for e in reversed(events) if e.get("event") == "run_finished"), None)
    keys = ("agent", "mode", "elapsed_s", "prose_file")
    return {
        "elapsed_s": _seconds(start, end),
        "steps": [{k: row.get(k) for k in keys} for row in _completed_steps(events)],
    }


def source_index(run_dir: Path) -> dict:
    from harness import ledger

    events = ledger.read_events_at(run_dir)
    started = next((e for e in events if e.get("event") == "run_started"), {})
    sid = run_dir.parent.parent.name
    main = next((p / f"{sid}.jsonl" for p in (Path.home() / ".claude/projects").glob("*")
                 if (p / f"{sid}.jsonl").is_file()), None)
    return {
        "ledger": str(run_dir / "ledger.jsonl"),
        "design_doc": started.get("design_doc"),
        "main_session": str(main) if main else None,
        **timings(events),
    }


def session_invocations(steps: list[StepRecord], repo_path: Path) -> list[dict]:
    if steps:
        first, last = _parse_iso(steps[0].ts), _parse_iso(steps[-1].ts)
        if first and last:
            return extract_agent_invocations(repo_path, (first - WINDOW_TS_PADDING, last + WINDOW_TS_PADDING))
    return []


from harness.agent_names import normalize_agent_type as _normalize_agent_type  # noqa: E402,F401


def _compute_invocation_cost(model: str, usage: dict) -> float:
    """toolUseResult.usage 의 token breakdown 으로 USD 계산. price_for util 재사용."""
    if not usage:
        return 0.0
    price = price_for(model)
    inp = usage.get("input_tokens", 0)
    out = usage.get("output_tokens", 0)
    cw = usage.get("cache_creation_input_tokens", 0)
    cr = usage.get("cache_read_input_tokens", 0)
    cw_detail = usage.get("cache_creation", {}) or {}
    cw5 = cw_detail.get("ephemeral_5m_input_tokens", 0)
    cw1h = cw_detail.get("ephemeral_1h_input_tokens", 0)
    if cw5 + cw1h == 0 and cw > 0:
        cw5 = cw
    return (
        inp * price["in"] / 1e6
        + out * price["out"] / 1e6
        + cw5 * price["cw5"] / 1e6
        + cw1h * price["cw1h"] / 1e6
        + cr * price["cr"] / 1e6
    )


def extract_agent_invocations(repo_path: Path, run_window: tuple[datetime, datetime]) -> list[dict]:
    """CC session JSONL 의 toolUseResult 에서 dcness sub-agent 호출만 추출.

    return: [{ts, agent, duration_ms, output_tokens, total_tokens, cost_usd, ...}, ...] (ts 오름차순).
    """
    first_ts, last_ts = run_window
    invocations: list[dict] = []

    for jsonl in find_session_jsonls(repo_path):
        try:
            for line in jsonl.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                tur = rec.get("toolUseResult")
                if not isinstance(tur, dict):
                    continue
                # totalTokens 또는 totalDurationMs 가 있어야 sub-agent result.
                if "totalTokens" not in tur and "totalDurationMs" not in tur:
                    continue
                rec_ts = _parse_iso(rec.get("timestamp", ""))
                if not rec_ts:
                    continue
                # 날짜 비교를 위해 timezone 통일 — naive 만 비교.
                rec_ts_naive = rec_ts.replace(tzinfo=None)
                if rec_ts_naive < first_ts.replace(tzinfo=None) or rec_ts_naive > last_ts.replace(tzinfo=None):
                    continue
                agent_type = tur.get("agentType") or ""
                normalized = _normalize_agent_type(agent_type)
                if normalized not in DCNESS_AGENT_NAMES:
                    continue
                usage = tur.get("usage", {}) or {}
                # iterations[].* 의 model 정보가 있으면 우선. 없으면 default opus.
                model = ""
                iters = usage.get("iterations") or []
                if iters and isinstance(iters[0], dict):
                    model = iters[0].get("model", "") or ""
                cost = _compute_invocation_cost(model, usage)
                invocations.append({
                    "ts": rec_ts_naive,
                    "agent": normalized,
                    "agent_type_raw": agent_type,
                    "duration_ms": tur.get("totalDurationMs", 0),
                    "total_tokens": tur.get("totalTokens", 0),
                    "output_tokens": usage.get("output_tokens", 0),
                    "input_tokens": usage.get("input_tokens", 0),
                    "cache_read": usage.get("cache_read_input_tokens", 0),
                    "cost_usd": cost,
                    "tool_use_count": tur.get("totalToolUseCount", 0),
                })
        except OSError:
            continue

    invocations.sort(key=lambda r: r["ts"])
    return invocations


def assign_invocations_to_steps(steps: list[StepRecord], invocations: list[dict]) -> None:
    """각 step 에 대응 invocation 매칭 — timestamp proximity 기반 (DCN-30-21 fix).

    이전 algo (단순 순서 + agent name) 결함: step 0 invocation 누락 시 (다른 세션
    호출 등) cascade 로 후속 step 매칭 모두 어긋남. jajang 실측에서 9 step 중
    2 만 매칭, 7 미매칭. fix — 각 step 의 ts 와 가장 가까운 invocation 을 매칭
    window 안에서 선택. 1 invocation = 1 step (used set).

    매칭 룰:
    - inv.ts < step.ts (sub-agent 가 end-step 직전에 끝남)
    - step.ts - inv.ts ≤ 600s (10 분 — sub-agent budget 한도)
    - inv.agent == step.agent
    - 같은 agent 후보 여럿이면 가장 최근 inv (closest before step.ts)
    """
    if not steps or not invocations:
        return
    used: set[int] = set()

    for step in steps:
        step_ts = _parse_iso(step.ts)
        if not step_ts:
            continue
        step_ts_naive = step_ts.replace(tzinfo=None)
        best_idx = -1
        best_diff_s = float("inf")
        for i, inv in enumerate(invocations):
            if i in used:
                continue
            if inv["agent"] != step.agent:
                continue
            inv_ts = inv["ts"]
            if isinstance(inv_ts, datetime):
                inv_ts_naive = inv_ts.replace(tzinfo=None) if inv_ts.tzinfo else inv_ts
            else:
                continue
            diff_s = (step_ts_naive - inv_ts_naive).total_seconds()
            if 0 <= diff_s <= 600 and diff_s < best_diff_s:
                best_idx = i
                best_diff_s = diff_s
        if best_idx >= 0:
            inv = invocations[best_idx]
            step.duration_ms = inv["duration_ms"]
            step.output_tokens = inv["output_tokens"]
            step.total_tokens = inv["total_tokens"]
            step.cost_usd = inv["cost_usd"]
            step.matched_invocation = True
            step.tool_use_count = inv.get("tool_use_count", 0)
            used.add(best_idx)


# ── Cost cross-correlation (run-level coarse) ────────────────────────

def encode_repo_path_dcness(repo_path: str) -> str:
    """CC project dir 인코딩 룰 — `/` 와 `.` 모두 `-` 로 (DCN-30-08 fix 정합)."""
    return repo_path.replace("/", "-").replace(".", "-")


def find_session_jsonls(repo_path: Path) -> list[Path]:
    encoded = encode_repo_path_dcness(str(repo_path))
    base = Path.home() / ".claude" / "projects" / encoded
    if not base.exists():
        return []
    return list(base.glob("*.jsonl"))


def compute_run_cost(run_dir: Path, repo_path: Path) -> tuple[float, int, int]:
    """Run timeframe 내 assistant turn 의 cost/input/output 합산. Coarse — Agent 별 분리 X."""
    # 이슈 #587 (codex review) — run window = run_started ~ run_finished lifecycle event.
    # lifecycle marker가 손상된 경우 유효 step receipt 범위로 제한한다.
    from harness import ledger

    events = ledger.read_events_at(run_dir)
    if not events:
        return (0.0, 0, 0)
    started = next((e for e in events if e.get("event") == "run_started"), None)
    finished = next(
        (e for e in reversed(events) if e.get("event") == "run_finished"), None
    )
    steps = [e for e in events if e.get("event") == "step_completed"]
    first_src = started or (steps[0] if steps else None)
    last_src = finished or (steps[-1] if steps else None)
    if not first_src or not last_src:
        return (0.0, 0, 0)

    first_ts = _parse_iso(first_src.get("ts", ""))
    last_ts = _parse_iso(last_src.get("ts", ""))
    if not first_ts or not last_ts:
        return (0.0, 0, 0)

    total_cost = 0.0
    total_in = 0
    total_out = 0

    for jsonl in find_session_jsonls(repo_path):
        try:
            for line in jsonl.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = rec.get("timestamp", "")
                rec_ts = _parse_iso(ts)
                if not rec_ts:
                    continue
                if rec_ts < first_ts or rec_ts > last_ts:
                    continue
                if rec.get("type") != "assistant":
                    continue
                msg = rec.get("message", {})
                model = msg.get("model", "") or ""
                usage = msg.get("usage", {}) or {}
                price = price_for(model)
                inp = usage.get("input_tokens", 0)
                out = usage.get("output_tokens", 0)
                cw = usage.get("cache_creation_input_tokens", 0)
                cr = usage.get("cache_read_input_tokens", 0)
                total_cost += (
                    inp * price["in"] / 1e6 + out * price["out"] / 1e6
                    + cw * price["cw5"] / 1e6 + cr * price["cr"] / 1e6
                )
                total_in += inp + cw + cr
                total_out += out
        except OSError:
            continue

    return (total_cost, total_in, total_out)


# ── Report 생성 ───────────────────────────────────────────────────────
_DESIGN_DOC_ROOT_MARKER = "docs/epics/"


def _run_started_event(run_dir: Path) -> Optional[dict]:
    from harness import ledger

    try:
        events = ledger.read_events_at(run_dir)
    except StateFormatError:
        return None
    for event in events:
        if event.get("event") == "run_started":
            return event
    return None


def _resolve_design_doc(recorded: str, repo_path: Path) -> Optional[Path]:
    """begin-run 이 기록한 design_doc 경로를 현재 checkout 에서 다시 찾는다.

    기록값은 begin-run 시점 cwd(보통 worktree) 기준 절대경로다. 그 worktree 가
    사라진 뒤에도 story 를 확인할 수 있어야 하므로, 절대경로가 없으면 설계 산출물
    규약 경로(`docs/epics/`)부터를 현재 repo 아래에서 다시 찾는다.
    """
    if not recorded.strip():
        return None
    path = Path(recorded.strip())
    if path.is_file():
        return path
    posix = path.as_posix()
    marker_at = posix.find(_DESIGN_DOC_ROOT_MARKER)
    if marker_at < 0:
        return None
    candidate = repo_path / posix[marker_at:]
    return candidate if candidate.is_file() else None


def run_story_id(run_dir: Path, repo_path: Path) -> Optional[str]:
    """run 이 어느 story 에 속하는지 기존 run 기록과 impl task frontmatter 로 판정한다."""
    from harness.story_runner import parse_frontmatter

    event = _run_started_event(run_dir)
    if event is None:
        return None
    doc = _resolve_design_doc(str(event.get("design_doc") or ""), repo_path)
    if doc is None:
        return None
    try:
        story = parse_frontmatter(doc).get("story")
    except OSError:
        return None
    if not isinstance(story, str) or not story.strip() or story.strip() == "unknown":
        return None
    return story.strip()


def _run_start_sort_key(run_dir: Path) -> tuple[str, float, str]:
    event = _run_started_event(run_dir)
    ts = str((event or {}).get("ts") or "")
    try:
        mtime = run_dir.stat().st_mtime
    except OSError:
        mtime = 0.0
    # ts 가 있으면 시간 순, 없으면 mtime 으로 밀어 뒤에 둔다.
    return ("0" if ts else "1", mtime if not ts else 0.0, ts)


def find_story_runs(
    sessions_root: Path, story: str, repo_path: Path
) -> list[Path]:
    """같은 story 에 속한 완료 run 을 시작 시각 순서로 모은다."""
    matched = [
        run_dir
        for run_dir in list_runs(sessions_root)
        if run_story_id(run_dir, repo_path) == story
    ]
    return sorted(matched, key=_run_start_sort_key)


def _detect_sessions_root(cwd: Path) -> Optional[Path]:
    """`.claude/harness-state/.sessions/` 위치 자동 탐지 (현재 dir + .git common parent)."""
    cur = cwd / ".claude" / "harness-state" / ".sessions"
    if cur.exists():
        return cur
    # worktree fallback — git common-dir
    try:
        import subprocess  # nosec B404
        r = subprocess.run(  # nosec B603, B607
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            check=False,
        )
        if r.returncode == 0:
            common = Path(r.stdout.strip())
            cand = common.parent / ".claude" / "harness-state" / ".sessions"
            if cand.exists():
                return cand
    except Exception:  # nosec B110
        pass
    return None


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="dcness-run-review", description="dcness run 사후 분석")
    p.add_argument("--run-id", help="명시 run_id")
    p.add_argument(
        "--story",
        help="같은 story에 속한 실행 원문과 시간 조회",
    )
    p.add_argument("--latest", action="store_true", help="최신 run 분석")
    p.add_argument("--list", action="store_true", help="run list 만 출력")
    p.add_argument("--repo", default=".", help="저장소 cwd (default: cwd)")
    p.add_argument("--limit", type=int, default=10, help="--list 시 최대 개수")
    p.add_argument(
        "--context-audit",
        action="store_true",
        help="run 없이 CLAUDE.md/AGENTS.md 현행화 후보만 read-only 출력",
    )
    args = p.parse_args(argv)

    repo_path = Path(args.repo).resolve()
    if args.context_audit:
        print(render_context_audit_section(repo_path))
        return 0

    sessions_root = _detect_sessions_root(repo_path)
    if not sessions_root:
        print("[run-review] sessions root 미탐지 — `.claude/harness-state/.sessions/` 부재", file=sys.stderr)
        return 2

    if args.story:
        runs = find_story_runs(sessions_root, args.story, repo_path)
        for run in runs:
            print(json.dumps(source_index(run), ensure_ascii=False))
        return 0 if runs else 1

    if args.list:
        runs = list_runs(sessions_root)[:args.limit]
        if not runs:
            print("[run-review] runs 없음")
            return 0
        for i, r in enumerate(runs, 1):
            mtime = datetime.fromtimestamp(r.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            print(f"{i}. {r.name}  (sid={r.parent.parent.name}, mtime={mtime})")
        return 0

    run_dir = find_run_dir(sessions_root, args.run_id, args.latest or not args.run_id)
    if not run_dir:
        print(f"[run-review] run_dir 미탐지 (run_id={args.run_id})", file=sys.stderr)
        return 2

    print(json.dumps(source_index(run_dir), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
