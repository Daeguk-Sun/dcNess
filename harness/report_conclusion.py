"""Deterministic progress contract; report body remains agent-owned prose."""
from __future__ import annotations

from dataclasses import dataclass
import re

CONCLUSIONS = frozenset({
    'PASS', 'FAIL', 'ESCALATE', 'VALIDATION_BLOCKED', 'TESTS_FAIL',
    'SPEC_GAP_FOUND', 'IMPLEMENTATION_ESCALATE', 'SYSTEM_CHECKPOINT_REQUIRED',
    'NEW_DEP_ESCALATE', 'UX_FLOW_READY', 'UX_FLOW_PATCHED', 'UX_REFINE_READY',
    'UX_FLOW_ESCALATE',
})
MUST_FIX_AGENTS = frozenset({
    'impl-validator', 'architecture-validator', 'product-acceptance', 'tech-reviewer',
})

AGENT_CONCLUSIONS = {
    **{agent: frozenset({'PASS', 'FAIL', 'ESCALATE'}) for agent in MUST_FIX_AGENTS},
    'build-worker': frozenset({'PASS', 'SPEC_GAP_FOUND', 'TESTS_FAIL',
                               'VALIDATION_BLOCKED', 'IMPLEMENTATION_ESCALATE'}),
    'module-architect': frozenset({'PASS', 'SYSTEM_CHECKPOINT_REQUIRED',
                                  'SPEC_GAP_FOUND', 'ESCALATE', 'NEW_DEP_ESCALATE'}),
    'system-architect': frozenset({'PASS', 'ESCALATE', 'NEW_DEP_ESCALATE'}),
    'designer': frozenset({'PASS', 'ESCALATE'}),
    'ux-architect': frozenset({'UX_FLOW_READY', 'UX_FLOW_PATCHED',
                              'UX_REFINE_READY', 'UX_FLOW_ESCALATE'}),
}


@dataclass(frozen=True)
class ReportConclusion:
    conclusion: str = ''
    must_fix_count: int | None = None
    error: str = ''

    def needs_full_review(self, agent: str, provider: str | None) -> bool:
        return (
            provider in ("codex-headless", "claude-headless")
            and agent in MUST_FIX_AGENTS
            and not self.error
            and bool(self.must_fix_count)
        )


def _field(prose: str, label: str, pattern: str) -> tuple[str, str]:
    # Strip decoration only to find candidates; validate the last original line.
    candidate_label = re.sub(r'\s', '', label)
    lines = [line.strip() for line in prose.splitlines()
             if re.match(rf'{candidate_label}[:：]', re.sub(r'[\s*_#>+`-]', '', line))]
    if not lines:
        return '', f'{label} 줄 없음'
    raw = lines[-1]
    match = re.fullmatch(pattern, raw)
    if not match:
        return '', f'{label} 줄 형식 오류: {raw}'
    return match.group(1), ''


def parse_report(
    prose: str, *, agent: str | None = None, require_must_fix: bool = False,
) -> ReportConclusion:
    """Read the last declaration of each field; never fall back to body text."""
    conclusion, error = _field(prose, '결론', r'결론: ([A-Z][A-Z_]*)')
    if not error and conclusion not in AGENT_CONCLUSIONS.get(agent or "", CONCLUSIONS):
        error = f'결론 줄 형식 오류: 결론: {conclusion}'
    count, count_error = _field(prose, 'MUST FIX', r'MUST FIX: ([0-9]+)')
    if count_error == 'MUST FIX 줄 없음' and not (require_must_fix or agent in MUST_FIX_AGENTS):
        count_error = ''
    error = error or count_error
    return ReportConclusion('' if error else conclusion, int(count) if count else None, error)


def conclusion_enum(prose: str) -> str:
    return parse_report(prose).conclusion

