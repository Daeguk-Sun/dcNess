"""prev_tasks — /impl-loop chain 안에서 직전 완료 task 산출 요약 누적 (#525).

youTubeGenerator 자작 Codex executor 의 `_build_previous_context` (완료 step
summary 를 다음 step prompt 에 주입) 패턴 이식. 메인이 통과한 task 를 완료로 표시할 때
build-worker 보고의 한 줄 요약을 append → 다음 task 진입 시 SubagentStart hook 또는 headless
worker wrapper가 `[PREVIOUS_TASKS]`로 첫 prompt에 직접 포함한다. main Bash stdout
relay 없이 task 간 인터페이스 misalign을 실행 시점에 저렴하게 완화한다.

저장 위치: <main_repo_root>/.claude/loop-insights/prev-tasks/<chain_id>.md.
chain_id 는 story-runner state(`dcness-story-run`)가 chain 마다 만드는 식별자다.
여러 worktree 의 chain 이 같은 main repo 에 저장해도 서로 섞이거나 지워지지 않고,
같은 state 로 재개하면 같은 요약을 이어받는다. chain 을 특정할 수 없으면 읽지도
쓰지도 않는다 — 출처를 알 수 없는 예전 공용 파일(`.prev-tasks.md`)도 읽지 않는다.

chain_id 출처:
- 기록·정리: `dcness-story-runner`가 다루는 state 파일의 chain_id.
- 초기화·headless 읽기: `DCNESS_CHAIN_ID`(implementation chain 이 headless worker 에 넘긴다)
  또는 명시 인자만 쓴다.
- foreground build-worker 읽기(SubagentStart hook): chain 이 현재 run 의 build-worker step 에
  기록한 chain state(`current_step.chain_state`)의 chain_id 만 쓴다(`chain_id_from_state`).
  기록이 없는 run(독립 /impl 등)은 chain 미특정으로 본다.

생명주기: append + FIFO cap. 같은 slug 재append (재시도) 시 직전 항목 제거 후 최신만 보존.
메인이 task 를 완료로 표시할 때(`dcness-story-runner mark --summary`) 기록하고, 완료 state 보관이나
`init --force` 재초기화 때 그 chain 의 요약만 지운다. 저장 디렉토리는 자체 `.gitignore` 로
Git 변경 목록에서 빠진다.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from harness.session_state_activation import _resolve_project_root


__all__ = [
    "prev_tasks_path",
    "read",
    "append",
    "reset",
    "resolve_chain_id",
    "chain_id_from_state",
    "valid_chain_id",
    "PREV_TASKS_FIFO_CAP",
]

_PREV_TASKS_DIR = Path(".claude") / "loop-insights" / "prev-tasks"
_CHAIN_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")

# 직전 최대 N task 만 emit해 컨텍스트 폭증을 막는다.
PREV_TASKS_FIFO_CAP = 10


def valid_chain_id(chain_id: object) -> Optional[str]:
    if isinstance(chain_id, str) and _CHAIN_ID_RE.fullmatch(chain_id):
        return chain_id
    return None


def _normalize_cwd(cwd: Path) -> Path:
    """cwd 를 main repo root 로 정규화. worktree 안이면 main repo root 반환."""
    try:
        return _resolve_project_root(Path(cwd).resolve()).resolve()
    except OSError:
        return Path(cwd).resolve()


def chain_id_from_state(state_path: Optional[str]) -> Optional[str]:
    """chain 이 step 에 기록한 story-run state 파일의 chain_id. 읽을 수 없으면 None."""
    if not state_path:
        return None
    try:
        state = json.loads(Path(state_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return valid_chain_id(state.get("chain_id")) if isinstance(state, dict) else None


def resolve_chain_id() -> Optional[str]:
    """implementation chain 이 넘긴 `DCNESS_CHAIN_ID`. 없거나 형식이 틀리면 None."""
    return valid_chain_id(os.environ.get("DCNESS_CHAIN_ID"))


def prev_tasks_path(cwd: Path = Path("."), chain_id: Optional[str] = None) -> Optional[Path]:
    """chain 별 요약 파일 경로. chain_id 가 없거나 형식이 틀리면 None."""
    key = valid_chain_id(chain_id)
    if key is None:
        return None
    return _normalize_cwd(cwd) / _PREV_TASKS_DIR / f"{key}.md"


def read(cwd: Path = Path("."), chain_id: Optional[str] = None) -> str:
    """해당 chain 의 직전 task 요약 목록. chain 미특정·파일 없음이면 빈 문자열."""
    p = prev_tasks_path(cwd, chain_id)
    if p is None or not p.exists():
        return ""
    return p.read_text(encoding="utf-8").strip()


def append(
    slug: str,
    summary: str,
    cwd: Path = Path("."),
    chain_id: Optional[str] = None,
    fifo_cap: int = PREV_TASKS_FIFO_CAP,
) -> Optional[Path]:
    """task 산출 요약 한 줄 append. 빈 slug/summary 또는 chain 미특정이면 noop.

    Args:
        slug: task slug (예: `05-revival-button`).
        summary: 산출 요약. multiline 들어와도 첫 줄만 보존.
        cwd: main repo root (worktree 자동 정규화).
        chain_id: story-runner state 의 chain_id.
        fifo_cap: 최대 항목 수 (default PREV_TASKS_FIFO_CAP=10).

    매커니즘:
        - slug·summary 가 비거나 chain_id 가 없으면 noop (파일 미생성).
        - 같은 slug 기존 항목 제거 후 최신 append (재시도 시 중복 회피).
        - cap 초과 시 가장 오래된 항목 FIFO 제거.
    """
    slug = (slug or "").strip()
    lines = (summary or "").strip().splitlines()
    one_line = lines[0].strip() if lines else ""

    p = prev_tasks_path(cwd, chain_id)
    if p is None or not slug or not one_line:
        return p

    p.parent.mkdir(parents=True, exist_ok=True)
    # 요약은 로컬 실행 기록이다. 프로젝트 .gitignore 설정과 무관하게 Git 변경 목록에 섞이지 않게 한다.
    ignore = p.parent / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    new_entry = f"- {slug}: {one_line}"

    entries: list[str] = []
    if p.exists():
        entries = [
            line for line in p.read_text(encoding="utf-8").splitlines()
            if line.startswith("- ")
        ]
    # 같은 slug 직전 항목 제거 — 재시도/재append 시 최신만
    prefix = f"- {slug}: "
    entries = [e for e in entries if not e.startswith(prefix)]
    entries.append(new_entry)
    while len(entries) > fifo_cap:
        entries.pop(0)

    p.write_text("\n".join(entries) + "\n", encoding="utf-8")
    return p


def reset(cwd: Path = Path("."), chain_id: Optional[str] = None) -> None:
    """해당 chain 의 누적만 초기화. 다른 chain 의 요약은 건드리지 않는다."""
    p = prev_tasks_path(cwd, chain_id)
    if p is not None and p.exists():
        p.unlink()
