"""agent_boundary.py — sub-agent 경로 접근 강제 (권한 경계 코드 SSOT — 본 모듈이 진본).

본 모듈은 PreToolUse(Edit/Write/Read/Bash) 훅이 호출하여 활성 sub-agent 의 path
접근을 차단한다. 권한 경계 spec 을 코드로 강제 (DCN-CHG-20260501-01). 사람용 일람 =
각 skill 의 `<skill>-routing.md` (적용 모드) + 각 `agents/<agent>.md` `## 권한 경계`.

핵심 룰:
    ALLOW_MATRIX — agent 별 Write 허용 path
    READ_DENY_MATRIX — agent 별 Read 금지 path
    DCNESS_INFRA_PATTERNS — 전 agent 공통 Write 차단 (인프라 보호). Read 는 막지 않는다
    is_infra_project() — dcness 자체 작업 시 위 룰 전부 해제

활성 sub-agent 판정: 각 file-op hook payload의 `agent_type`. 동시 sub-agent가 공유하는
`live.json.active_agent`는 권한 판정에 사용하지 않는다.

규약:
    - 메인 Claude (`agent_type` 미탑재 payload) = 통과 — governance Document Sync 가 별도 보호.
    - 미정의 agent_type = 통과 (false positive 회피).
    - is_infra_project() True = 모든 룰 해제 (dcness 자체 SSOT 편집 가능해야).
    - opt-out 마커 `.no-dcness-guard` (cwd) 존재 = 모든 룰 해제.

검사 결과:
    None = allow
    str  = block reason (stderr 메시지 + exit 1)
"""
from __future__ import annotations

import ast
import json
import os
import posixpath
import re
import shlex
# Fixed git argv probes in this module run without shell and with timeouts.
import subprocess  # nosec B404
from pathlib import Path
from typing import Iterable, Optional, Sequence, Union

from harness.parallel_wave import scope_path_matches
from harness.session_state_activation import _resolve_project_root


__all__ = [
    "DCNESS_INFRA_PATTERNS",
    "ALLOW_MATRIX",
    "READ_DENY_MATRIX",
    "is_infra_project",
    "is_opt_out",
    "load_project_boundary_overrides",
    "check_write_allowed",
    "takes_effect_without_commit",
    "check_read_allowed",
    "extract_bash_paths",
    "unresolved_bash_python_writes",
    "check_bash_mutation",
    "check_github_mcp_mutation",
]


_RETIRED_BOUNDARY_AGENT_KEYS = frozenset(
    {"architect", "engineer", "plan-reviewer", "test-engineer"}
)


# ── 인프라 패턴 (전 agent 공통 Write 차단 — Read 는 막지 않는다) ──────
# RWHarness HARNESS_INFRA_PATTERNS 계열 + dcness 정합 보강.
DCNESS_INFRA_PATTERNS: tuple[str, ...] = (
    r'(^|/)\.claude/',
    r'(^|/)hooks/',
    r'(^|/)harness/(signal_io|hooks|session_state|agent_boundary)\.py$',
    r'(^|/)skills/[^/]+/[^/]+-routing\.md$',
    r'(^|/)docs/plugin/loop-procedure\.md$',
    r'(^|/)docs/internal/governance\.md$',
    r'(^|/)scripts/(check_document_sync|check_task_id|setup_branch_protection)\.mjs$',
    r'^CLAUDE\.md$',
    # 프로젝트별 boundary override 설정 디렉토리 `.dcness/` 전체 (#696) — 위조 방지.
    # sub-agent 가 자기 write 경계를 셀프 확장/축소하지 못하도록 INFRA 로 보호한다.
    # 파일 단위(`boundary\.json$`)만 막으면, 프로젝트가 add 로 `.dcness/` 를 연 뒤
    # 디렉토리 타깃 Bash write(`cp x .dcness/`)로 boundary.json 을 *교체* 해 보호를 우회할
    # 수 있다 (codex P2). 디렉토리 자체(`.dcness`)·하위(`.dcness/...`) 를 모두 매칭해
    # 디렉토리 타깃 우회를 닫는다. `.dcness` 는 dcness 제어 영역이라 sub-agent write 가
    # 정당하지 않다 (메인 Claude 는 INFRA 통과로 boundary.json 작성). INFRA 검사는
    # ALLOW(코어+add) 검사보다 *먼저* 발화하므로 add 로 못 열고, remove 는 ALLOW 에서만
    # 빼는 DENY 오버레이라 INFRA 보호를 못 푼다 (가드 = 검사 순서로 자동 보장).
    r'(^|/)\.dcness(/|$)',
    # guard self-disable 마커 (#696 codex P1) — boundary override 의 broad add(예 `.*`)로
    # sub-agent 가 file guard 자체를 끄는 통제 파일을 쓰지 못하도록 INFRA 로 보호한다.
    #   - `.no-dcness-guard` — is_opt_out() 마커. 쓰면 다음 검사부터 file guard 전면 우회.
    #   - `.claude-plugin/` — plugin.json name=dcness 가 _is_dcness_self_repo() 신호라,
    #     쓰면 is_infra_project() True 로 모든 sub-agent 경계가 무력화된다. `(^|/)\.claude/`
    #     는 `.claude-plugin/`(≠`.claude/`)에 미매칭이라 별도 보호 필요. 디렉토리 타깃 우회
    #     방지로 디렉토리 자체·하위를 모두 매칭. (`~/.claude/.dcness-infra` 는 home 이라
    #     cwd-밖 가드가 이미 차단 — sub-agent 가 경계 밖 write 불가.)
    r'(^|/)\.no-dcness-guard(/|$)',
    r'(^|/)\.claude-plugin(/|$)',
)


# ── run_dir prose carve-out (#597 커밋4) ──────────────────────────────
# build-worker 의 `<run_dir>/build-{test,impl,validate,polish}.md` self-write 만 보존
# (`agents/build-worker.md` 권한 경계). run_dir 는 INFRA 패턴 `(^|/)\.claude/` 에
# 걸리고, build-worker 가 ALLOW_MATRIX 에 등재된 순간 ALLOW 미매칭으로도 막힌다.
# → INFRA / ALLOW_MATRIX 검사보다 *먼저*, build-worker + build-*.md 만 좁게 허용한다.
#
# 🔴 반드시 (agent == build-worker) AND (파일명 = build-{test,impl,validate,polish}.md)
#    둘 다 좁힌다.
#    넓게(임의 agent, 임의 .md) 열면 다른 agent 가 run_dir 에 module-architect.md /
#    impl-validator.md / architecture-validator.md 를 `PASS` 로 *위조* →
#    implementation gate 우회 (codex review P1). build-* 파일명은 어떤
#    gate 도 신뢰하지 않으므로 forge 불가.
RUN_DIR_PROSE_ALLOW: tuple[str, ...] = (
    r'(^|/)\.claude/harness-state/\.sessions/[^/]+/runs/[^/]+/build-(test|impl|validate|polish)\.md$',
)


# ── ALLOW_MATRIX (agent 별 Write 허용) ─────────────────────────
# build-worker는 소스와 테스트를 한 호출에서 다루므로 언어·레이아웃 중립 패턴을
# 하나의 현행 권한 집합으로 유지한다.
ALLOW_MATRIX: dict[str, tuple[str, ...]] = {
    # build-worker — 구현 소스와 테스트. JS/TS·Python 모노레포(src/·apps/·packages/) + 언어 중립 소스 루트
    # (lib/·app/·cmd/·internal/·pkg/). docs/ · 루트 비소스 문서(README 등)는 미매칭으로
    # 차단 — 역할 격리 유지. remotion/ 같은 프로젝트 고유 디렉토리는 프로젝트별 override 영역.
    "build-worker": (
        # JS/TS·Python 모노레포 관례
        r'(^|/)src/',
        r'(^|/)apps/[^/]+/src/',
        r'(^|/)apps/[^/]+/app/',
        r'(^|/)apps/[^/]+/alembic/',
        r'(^|/)packages/[^/]+/src/',
        r'(^|/)apps/[^/]+/[^/]+\.toml$',
        r'(^|/)apps/[^/]+/[^/]+\.cfg$',
        # 언어 중립 소스 루트 레이아웃 — 프로젝트 루트(^) 앵커. 위 src/ 는 monorepo 중첩
        # (services/x/src 등)도 소스라 (^|/) 유지하지만, lib/cmd/pkg/internal 등은 모듈 루트
        # 성격이라 중첩(node_modules/*/lib·.github/*/lib·vendor/*/pkg)을 소스로 오인하면 안 된다 (codex P2).
        r'^lib/',          # 다수 언어 라이브러리 소스
        r'^app/',          # Rails/Phoenix 등 루트 app/
        r'^cmd/',          # Go 엔트리포인트
        r'^internal/',     # Go 내부 패키지
        r'^pkg/',          # Go 공개 패키지
        # 루트 직속 단일 파일 엔트리포인트 — Flask/FastAPI `app.py`·`main.py`, Django
        # `manage.py`, Go 루트 `main.go`, Node `server.js`/`index.js` 등 (#705 실측: 디렉토리
        # 패턴만 있으면 worker 가 루트 엔트리 파일을 못 고쳐 "prose 제시 → 메인 대리 적용"
        # 우회가 강제됨). *코드 확장자만* — `.sh`(게이트 스크립트)·`.md`(문서)·toml/json/yaml
        # (매니페스트)·Makefile/Dockerfile 은 계속 미매칭 차단. 그 외 언어는 #696 override 영역.
        #
        # 단 *검증 도구체인 설정* 은 코드 확장자라도 제외 (#705 리뷰 P2) — 이들을 build-worker가
        # 고치면 자기 산출을 검증하는 게이트 자체를 침묵시킬 수 있다 (conftest.py 의
        # collect_ignore 한 줄 = 테스트 전체 skip → false-clean 재유입):
        #   - dotfile 설정 (.eslintrc.js 등) — `(?!\.)` 선두 제외
        #   - conftest.py (pytest collection 제어) / noxfile.py (테스트 세션 러너)
        #   - *.config.{js,ts,mjs,cjs} (jest/vitest/eslint/playwright 류 설정)
        r'^(?!\.)(?!conftest\.py$)(?!noxfile\.py$)'
        r'(?![^/]+\.config\.(?:js|ts|mjs|cjs)$)'
        r'[^/]+\.(?:py|pyi|go|rs|rb|php|ex|exs|js|jsx|ts|tsx|mjs|cjs)$',
        # 언어 중립 테스트 디렉터리와 파일명 관례.
        r'(^|/)tests?/',
        r'(^|/)spec/',
        r'(^|/)__tests__/',
        r'(^|/)test_[^/]+\.py$',
        r'(^|/)[^/]+_test\.(py|go|rb|dart|exs?)$',
        r'(^|/)[^/]+_spec\.rb$',
        r'(^|/)[^/]+\.test\.[jt]sx?$',
        r'(^|/)[^/]+\.spec\.[jt]sx?$',
        r'(^|/)[^/]+Tests?\.(java|kt|kts|scala|cs|php)$',
        r'(^|/)conftest\.py$',
    ),
    # module-architect / system-architect — 키 명시 필수.
    # 키 부재 시 "미정의 agent = 통과" fallback 으로 빠져 ALLOW 강제 자체가 무력화.
    "module-architect": (
        r'(^|/)docs/',
        r'(^|/)backlog\.md$',
        r'(^|/)trd\.md$',
    ),
    "system-architect": (
        r'(^|/)docs/',
        r'(^|/)backlog\.md$',
        r'(^|/)trd\.md$',
    ),
    # designer / ux-architect — 화면이 바뀌면 PRD·Story·ux-flow·목업·보드·프로토타입이 이어서
    # 바뀌므로 docs/ 전체를 연다. 문서별 담당과 사용자 확인 기준은 권한이 아니라 agent 지침이 정한다.
    # 루트(^) 앵커 — src/docs/·apps/docs/src 같은 앱 코드를 문서로 오인하지 않는다.
    "designer": (
        r'^docs/',
    ),
    "ux-architect": (
        r'^docs/',
        r'(^|/)docs/epics/[^/]+/ux-flow\.md$',  # monorepo 패키지 안 docs/
        r'(^|/)docs/design\.md$',
    ),
    # tech-reviewer — root/epic 기술 검토 결론 + 휘발 evidence/html.
    "tech-reviewer": (
        r'(^|/)docs/tech-review\.md$',
        r'(^|/)docs/epics/[^/]+/tech-review\.md$',
        r'(^|/)\.dcness-work/reviews/',
    ),
    # 판정/검증 전용 agent — Write 0.
    "impl-validator": (),
    "architecture-validator": (),
    "product-acceptance": (),
}

# ── 코드 agent 전용영역 deny (#694 codex P2) ───────────────────────
# build-worker의 언어 중립 ALLOW 패턴(lib/·internal/·cmd/·
# tests?/·spec/·test_*.py 등)은 re.search 라 docs/ 하위 동명 디렉토리(docs/internal/·
# docs/spec/·docs/tests/)나 docs 안 테스트 파일명을 *우회 허용* 한다. docs/ 는 설계 agent
# 영역이므로 코드 agent 의 write 를 ALLOW 검사보다 *먼저* 차단해 역할 경계를 지킨다.
# (기존 src/ 패턴의 docs/src/ 우회도 함께 닫힌다.)
_CODE_AGENTS: frozenset = frozenset({"build-worker"})
# 루트(^) 앵커 — monorepo 의 동명 app/package(apps/docs/src·packages/docs/src)를 문서로
# 오인해 정상 소스를 막지 않도록 루트 docs 트리만 deny (#694 codex P2). _normalize 가
# ./·.. 를 해소하므로 ^ 앵커가 안전(우회 prefix 없음).
_CODE_AGENT_EXCLUSIVE_DENY: tuple[str, ...] = (
    # 다른 역할 전용 산출 영역 — 루트(^) 앵커 (monorepo 동명 패키지 apps/docs/src 는 소스라 허용).
    r'^docs/',            # 설계/UX/tech-review agent 전용
    r'^design-variants/', # legacy root design variants — 사용 금지
    # 의존성 / 빌드 산출 트리 — 누구도 직접 write 하지 않는다. build-worker의
    # source/test 패턴이 이 트리 안 src/tests 를 *중첩* 매칭하던 우회를
    # 차단 (codex P1/P2). 언어 전반의 보편 집합 — 프로젝트 고유 추가는 #696 override.
    #
    # 두 그룹으로 나눈다 (codex P2 round10):
    #  A. 이름 충돌 없는 트리 — 디렉토리명이 소스 디렉토리·패키지명과 겹칠 일이 없어 어디서든
    #     (^|/) deny 가 안전.
    r'(^|/)node_modules/',   # JS/TS 의존성
    r'(^|/)\.venv/',          # Python 가상환경
    r'(^|/)venv/',
    r'(^|/)__pycache__/',     # Python 캐시 (항상 캐시 — 어디든)
    #  B. 이름 충돌 가능 트리 — vendor·third_party·dist·build·target·out 은 패키지명이나
    #     소스 디렉토리명과 겹칠 수 있다 (예 monorepo 의 `apps/vendor/src/` 정상 패키지,
    #     허용된 `src/build/`). 어디서든 (^|/) deny 하면 이런 정당 소스를 오차단하므로,
    #     루트 또는 monorepo 패키지 루트(apps/*·packages/*)에만 앵커한다 (codex P2 round10).
    r'^(?:vendor|third_party|dist|build|target|out)/',
    r'(^|/)(?:apps|packages)/[^/]+/(?:vendor|third_party|dist|build|target|out)/',
)


# ── 설계 agent의 폐기된 docs 산출물 deny (#810) ────────────────
# module-architect / system-architect 는 새 전역 문서 drift 를 막기 위해
# docs/ 전체를 broad allow 한다. 대신 root-flat legacy epic 산출물, 폐기된 ADR 위치,
# canvas-design 확정본 영역만 ALLOW 검사 전에 좁게 차단한다.
# ALLOW 검사 전에 좁게 차단한다. root docs/architecture.md·docs/tech-review.md 등 전역
# 영속 산출물은 계속 허용.
_ARCHITECT_AGENTS: frozenset = frozenset(
    {"module-architect", "system-architect"}
)
_ARCHITECT_ROOT_FLAT_DENY: tuple[str, ...] = (
    r'^docs/stories\.md$',
    r'^docs/ux-flow\.md$',
    r'^docs/domain-model\.md$',
    r'^docs/impl(/|$)',
    r'^docs/adr\.md$',
    r'^docs/epics/[^/]+/adr\.md$',
    r'^docs/design-variants/',
)


# ── READ_DENY_MATRIX (agent 별 Read 금지) ──────────────────────
READ_DENY_MATRIX: dict[str, tuple[str, ...]] = {
    "designer": (
        r'(^|/)src/',
    ),
}


# ── plugin 지침 구역 (agent 별 Read 금지의 검사 기준 경로) ────────────────
# 활성 plugin root 아래 agents/** · docs/plugin/** 는 agent 가 읽는 지침 구역이다.
# 이 구역의 파일은 READ_DENY_MATRIX 를 *plugin-relative* 경로로 검사한다. 절대경로로
# 검사하면 plugin root 의 우발적 prefix(로컬 체크아웃 `~/src/...` 등)가 agent 전용 deny
# (`(^|/)src/`)에 오매칭되어 agent 가 자기 지침을 읽지 못한다.
_PLUGIN_READ_ALLOW_ZONES: tuple[str, ...] = (
    r'^agents/',
    r'^docs/plugin/',
)


# ── is_infra_project() 3 OR 신호 ──────────────────────────────
def _is_dcness_self_repo(cwd: Path) -> bool:
    """cwd 또는 그 상위에 dcness self repo 마커가 실재하나.

    마커 = `.claude-plugin/plugin.json` 의 `name == "dcness"`.
    배포된 plugin 의 plugin.json 은 plugin cache 에만 있고 *사용자 repo 에는 없으므로*,
    이 마커가 cwd 조상에 실재한다는 것은 dcness self 저장소에서 작업 중이라는 뜻이다.
    (옛 개인 절대경로 하드코딩 whitelist 대체 — 이슈 #523)
    """
    try:
        cur = cwd.resolve()
    except (OSError, RuntimeError):
        return False
    for d in (cur, *cur.parents):
        manifest = d / ".claude-plugin" / "plugin.json"
        if manifest.is_file():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return False
            return data.get("name") == "dcness"
    return False


def is_infra_project(
    cwd: Optional[Path] = None,
    *,
    env: Optional[dict] = None,
    home: Optional[Path] = None,
) -> bool:
    """3 OR 신호 — 인프라 프로젝트 판정.

    1. DCNESS_INFRA=1 환경변수
    2. 마커 파일 ~/.claude/.dcness-infra 존재
    3. cwd 조상에 dcness self repo 마커 (.claude-plugin/plugin.json name=dcness) 실재

    ⚠️ CLAUDE_PLUGIN_ROOT 는 **신호에서 제외** (#597 P0-2). 이 env 는 *모든* plugin hook
    실행 시 CC 가 자동 set 하므로, 외부 활성 프로젝트의 sub-agent 도 항상 가지고 있다.
    이를 infra 신호로 쓰면 file-guard 가 외부 프로젝트서 전면 무력화된다. dcness self
    저장소는 신호 3(self repo 마커 조상 탐색)으로 충분히 식별된다.
    """
    e = env if env is not None else os.environ
    if e.get("DCNESS_INFRA") == "1":
        return True
    h = home if home is not None else Path.home()
    if (h / ".claude" / ".dcness-infra").exists():
        return True
    if cwd is None:
        cwd = Path.cwd()
    return _is_dcness_self_repo(cwd)


def is_opt_out(cwd: Optional[Path] = None) -> bool:
    """`.no-dcness-guard` 마커 — 사용자 임시 우회 (RWHarness `.no-harness` 정합)."""
    if cwd is None:
        cwd = Path.cwd()
    return (cwd / ".no-dcness-guard").exists()


# ── 프로젝트별 boundary override (#696) ────────────────────────────────
_BOUNDARY_ROOT_CACHE: dict[str, Optional[str]] = {}


def _git_worktree_toplevel(cwd: Path) -> Optional[Path]:
    """현재 working tree 의 top-level (`git rev-parse --show-toplevel`) — boundary 기준 폴더.

    `_resolve_project_root` 는 state 공유 목적으로 git common-dir parent(= main repo
    루트)를 돌려주는데, linked worktree(메인 체크아웃 밖에 둔 worktree)에선 그 루트가
    worktree cwd 의 조상이 아니라 boundary 기준으로 부적합하다 (#696 codex P2).
    boundary.json 은 worktree-local 체크아웃 파일이므로, 현재 working tree top-level 을
    기준으로 삼아야 nested·linked worktree 양쪽에서 정확하고, 그 *위* 상위 워크스페이스·home 은
    무시된다. git 아님·실패 시 None (호출부가 cwd 폴백).
    """
    key = str(cwd)
    if key in _BOUNDARY_ROOT_CACHE:
        cached = _BOUNDARY_ROOT_CACHE[key]
        return Path(cached) if cached else None
    top: Optional[Path] = None
    try:
        result = subprocess.run(  # nosec B603, B607
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
            cwd=str(cwd),
            timeout=2,
        )
        out = result.stdout.strip()
        if out:
            top = Path(out).resolve()
    except (subprocess.SubprocessError, OSError, ValueError):
        top = None
    _BOUNDARY_ROOT_CACHE[key] = str(top) if top else None
    return top


def _boundary_root(cwd: Path) -> Path:
    """경로 검사의 기준 폴더 — cwd 가 속한 working tree 의 루트. git 밖이면 cwd.

    메인이 Bash 로 하위 폴더에 들어간 채 sub-agent 를 재개하면 sub-agent 의 cwd 도 그 하위
    폴더가 된다. cwd 를 그대로 루트로 보면 권한이 있는 문서도 막힌다. cwd 와 같은 표기(심볼릭
    해소 전)의 조상을 돌려줘 호출부가 해소 전 경로끼리 비교할 수 있게 한다.
    """
    try:
        top = _git_worktree_toplevel(cwd.resolve())
        if top is not None:
            absolute = cwd.absolute()
            for candidate in (absolute, *absolute.parents):
                if candidate.resolve() == top:
                    return candidate
    except (OSError, RuntimeError):
        pass
    return cwd


def load_project_boundary_overrides(
    cwd: Optional[Path] = None,
) -> dict[str, dict[str, tuple[str, ...]]]:
    """worktree 루트의 `.dcness/boundary.json` 에서 agent별 add/remove 패턴을 반환한다.

    #696 — 외부 활성 프로젝트가 자기 레이아웃·정책을 직접 선언해 sub-agent write 경계를
    양방향으로 커스텀하는 메커니즘. 코어 ALLOW_MATRIX 는 합리적 기본값만 잡고, 무한한
    프로젝트별 예외는 프로젝트가 SSOT (reactive cycle 을 코어 밖으로 이관).

    형식: `{"<agent>": {"add": [regex...], "remove": [regex...]}}`.
    - add  — 코어 ALLOW 에 없는 경로 허용 (비표준 레이아웃 / 의도적 기본 제외 완화).
    - remove — 코어 기본 허용 경로를 이 프로젝트에서 제거 (DENY 오버레이).

    되돌릴 수 없는 경계(INFRA / boundary.json 자기보호)는 호출부(check_write_allowed)가
    ALLOW 검사보다 *먼저* 강제하므로 여기서 거르지 않는다 — add 로 INFRA 를 못 열고,
    remove 는 ALLOW 에서만 빼므로 INFRA 보호를 못 푼다 (가드 = 검사 순서로 자동 보장).

    안전 degrade: 파일 부재·파싱 실패·형식 위반·컴파일 불가 정규식은 조용히 무시하고
    해당 부분만 제외한다. 폐기된 agent key는 자동 변환하거나 무시하지 않고 명시적으로
    거부한다.
    """
    if cwd is None:
        cwd = Path.cwd()
    # 경로 검사와 같은 기준(현재 working tree 루트)의 설정만 읽는다. 하위 폴더 설정을 먼저
    # 읽으면 루트 설정의 remove 가 빠지고, 루트 위 설정을 읽으면 무관한 상위 워크스페이스가
    # 경계를 바꾼다 (#696 codex P2).
    cfg_path = _boundary_root(cwd) / ".dcness" / "boundary.json"
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}

    retired = sorted(_RETIRED_BOUNDARY_AGENT_KEYS.intersection(data))
    if retired:
        keys = ", ".join(retired)
        raise ValueError(
            f"retired boundary agent key(s) in {cfg_path}: {keys}; "
            "replace implementation overrides with build-worker"
        )

    result: dict[str, dict[str, tuple[str, ...]]] = {}
    for agent, spec in data.items():
        if not isinstance(agent, str) or not isinstance(spec, dict):
            continue
        entry: dict[str, tuple[str, ...]] = {}
        for key in ("add", "remove"):
            raw = spec.get(key, [])
            if not isinstance(raw, list):
                continue
            valid: list[str] = []
            for pat in raw:
                if not isinstance(pat, str):
                    continue
                try:
                    re.compile(pat)
                except re.error:
                    continue
                valid.append(pat)
            if valid:
                entry[key] = tuple(valid)
        if entry:
            result[agent] = entry
    return result


def _effective_overrides(
    overrides: dict[str, dict[str, tuple[str, ...]]], agent: str
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """agent 에 적용할 (add, remove) 패턴을 반환한다.

    각 agent는 `.dcness/boundary.json`의 자기 key만 사용한다.
    """
    add: list[str] = []
    remove: list[str] = []
    ov = overrides.get(agent)
    if ov:
        add.extend(ov.get("add", ()))
        remove.extend(ov.get("remove", ()))
    return tuple(add), tuple(remove)


# ── path 정규화 ───────────────────────────────────────────────────────


def _normalize(file_path: str, cwd: Optional[Path] = None) -> str:
    """path 를 cwd 기준으로 resolve(`.`/`..`/심볼릭 해소) 후 working tree 루트 상대로 환원.

    절대/상대 동일 정규화. 루트(`_boundary_root`) 밖(상위 탈출·외부 절대)이면 *절대경로* 를 반환한다 —
    호출부(check_write/read_allowed)의 cwd-밖 가드(`/` 시작)가 차단하게 (#694 codex P1).
    원본 문자열을 돌려주면 `lib/../../lib/x` 같은 중첩 .. 탈출이 ALLOW 패턴에 매칭되는
    우회가 생긴다.
    """
    if cwd is None:
        cwd = Path.cwd()
    # 디렉토리 타깃(`cp x tests/`·`mv y apps/web/src/`)의 끝 구분자 보존 — resolve()가 끝 `/`를
    # 떼면 ALLOW 패턴(`tests?/`·`.../src/`)과 deny 패턴(`^docs/`·`(^|/)hooks/`)이 디렉토리 루트를
    # 미매칭해, 정당 in-bound write 가 오차단되고 보호 디렉토리 타깃이 누락된다 (#694 codex P2 r10).
    # 끝 `/` 외에 `/.`(예 `cp x tests/.`)·`/./` 도 같은 디렉토리를 가리키는 흔한 스펠링이므로
    # 동일하게 끝 `/`로 보존한다. resolve() 가 `/.` 를 떼어 `tests` 로 만드는 것을 보정 (codex P2 r10).
    trailing = (
        "/" if file_path.endswith(("/", os.sep, "/.", os.sep + ".")) else ""
    )
    try:
        # ~ / ~user 는 셸이 hook 통과 *후* home 으로 확장하므로 미리 모사 — home 은 cwd 밖이라
        # 아래 resolve 가 절대경로화 → 호출부 cwd-밖 가드가 차단 (#694 codex P2).
        p = Path(file_path).expanduser()
        base = p if p.is_absolute() else (cwd / p)
        resolved = base.resolve()
        try:
            rel = str(resolved.relative_to(_boundary_root(cwd).resolve()))
            # 루트 자기 자신(rel == ".")엔 `/`를 붙이지 않는다 — 루트는 어떤 ALLOW 도 아니며
            # `./` 오매칭을 막는다. resolve() 결과는 끝 `/`가 없으므로 슬래시 중복 없음.
            return rel + trailing if rel != "." else rel
        except ValueError:
            # 루트 밖 — 절대경로 반환 (가드의 `/` 시작 체크가 차단). 끝 `/`는 무해(가드 우선).
            return str(resolved) + trailing
    except (OSError, ValueError, RuntimeError):
        # expanduser 가 home 미해결 시 RuntimeError — 원본 반환(`~` 시작은 가드가 차단).
        return file_path


def _normalize_to_project_root(file_path: str, cwd: Optional[Path] = None) -> Optional[str]:
    """path 를 main project root 기준 상대경로로 정규화한다.

    일반 write 경계는 worktree cwd 기준으로 검사해야 하지만, build-worker phase prose
    run_dir 는 worktree 안에서도 main repo 의 `.claude/harness-state` 가 정본이다. worker 가
    `dcness-helper run-dir` 의 절대경로를 그대로 Write 할 때 cwd 밖 경로로 오차단하지 않도록
    run_dir carve-out 판정에만 project-root 정규화를 쓴다.
    """
    if cwd is None:
        cwd = Path.cwd()
    try:
        p = Path(file_path).expanduser()
        base = p if p.is_absolute() else (cwd / p)
        resolved = base.resolve()
        project_root = _resolve_project_root(cwd).resolve()
        return str(resolved.relative_to(project_root))
    except (OSError, ValueError, RuntimeError):
        return None


def _matches_any(path: str, patterns: Iterable[str]) -> Optional[str]:
    for pat in patterns:
        if re.search(pat, path):
            return pat
    return None


def _defines_task_scope(cwd: Path, rel: str) -> bool:
    """수정 허용을 정하는 계획 문서인가. 새 파일은 아니고, 읽을 수 없는 경로(디렉토리 등)는 그렇다고 본다."""
    try:
        text = (cwd / rel).read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    except (OSError, UnicodeDecodeError):
        return True
    return re.search(r"^\s*#{2,3}\s+수정\s*허용\s*$", text, re.MULTILINE) is not None


def _matches_task_scope(path: str, scope_paths: Iterable[str]) -> Optional[str]:
    """Match a path against the active impl task's already-approved scope.

    This is a mutation-time capability, not a persisted boundary override.
    Catastrophic INFRA/exclusive-deny/project-remove checks still run first, so
    an impl plan can authorize a nonstandard task path without widening any
    hard boundary or future run.
    """
    for raw_scope in scope_paths:
        scope = raw_scope.strip()
        if not scope or scope.startswith(("/", "~")) or ".." in Path(scope).parts:
            continue
        if scope.endswith("/") and path.startswith(scope):
            return scope
        # A literal route parameter like [id] cannot grant access to i or d.
        if ("*" in scope or "?" in scope) and scope_path_matches(path, scope, char_classes=False):
            return scope
        if path == scope:
            return scope
    return None


# ── 검사 ─────────────────────────────────────────────────────────────

# 임시 디렉토리 쓰기는 프로젝트 파일 수정이 아니다. 경로 비교용 문자열이며 임시 파일을 만들지 않는다.
_TEMP_DIR_PREFIXES = (  # nosec B108
    "/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/",
)


def _in_temp_dir(path: str) -> bool:
    return (path.rstrip("/") + "/").startswith(_TEMP_DIR_PREFIXES)


def check_write_allowed(
    agent: Optional[str],
    file_path: str,
    *,
    cwd: Optional[Path] = None,
    shell_context: bool = False,
    task_scope_paths: Iterable[str] = (),
) -> Optional[str]:
    """Write/Edit 검사 — block reason str / None=allow.

    메인 Claude (agent=None / 빈 문자열) = 통과. 메인 거버넌스는 Document Sync 가 강제.
    is_infra_project() True = 통과 — dcness 자체 SSOT 편집.
    `.no-dcness-guard` 마커 = 통과.

    shell_context=True (Bash 추출 경로) — `$VAR`/`$()`/backtick 셸 확장 토큰을 추가 차단한다
    (셸이 hook 후 확장 → 위치 미확정). Edit/Write 의 literal file_path 는 False(기본)라
    프레임워크 route 파일명(users.$id.tsx 등)의 literal `$` 를 막지 않는다 (#694 codex P2).
    """
    if not agent:
        return None
    if is_infra_project(cwd):
        return None
    if is_opt_out(cwd):
        return None

    # 셸 변수/명령치환 — Bash 출처(shell_context)만, *정규화 전 원본* 에 대해 검사한다.
    # `$PWD/../tests/x` 처럼 `..` 가 `$` 세그먼트를 상쇄하면 _normalize 후 norm 에서 `$` 가
    # 사라져(→ `tests/x`) 셸가드를 우회하지만, 런타임엔 셸이 `$PWD` 를 확장해 프로젝트 밖에
    # write 한다 (#694 codex P2 r10). 원본 file_path 에 `$`/backtick 이 있으면 위치 미확정으로
    # 즉시 차단. Edit/Write 의 literal `$` 파일명(users.$id.tsx)은 shell_context=False 라 통과.
    # Bash 는 shlex tokenization 뒤 quote 원형을 보존하지 않으므로, write target 에 `$`/backtick 이
    # 남아 있으면 보수적으로 expansion risk 로 본다.
    if shell_context and ("$" in file_path or "`" in file_path):
        return (
            f"{agent} 셸 확장 경로 차단: `{file_path}` — Bash 의 $VAR/$()/backtick 은 hook 후 "
            f"셸 확장돼 위치 미확정 (프로젝트 밖 write 우회 방지)."
        )

    # run_dir prose carve-out — worktree cwd 에서도 helper run-dir 는 main repo 아래 절대경로다.
    # cwd 기준으로 보면 "프로젝트 밖"이므로, 먼저 project-root 기준으로 좁게 허용 여부를 본다.
    project_norm = _normalize_to_project_root(file_path, cwd)
    if (
        agent == "build-worker"
        and project_norm is not None
        and _matches_any(project_norm, RUN_DIR_PROSE_ALLOW)
    ):
        return None

    norm = _normalize(file_path, cwd)

    # 루트 밖 경로 차단 (#694 codex P2) — _normalize 가 루트 상대화에 성공하면 항상 루트 안
    # 상대경로다. `/`(절대 외부) 또는 `../`(상위 탈출)로 시작하면 루트 밖이며, 이때 원본을
    # ALLOW 패턴에 먹이면 `../tests/x` 가 `(^|/)tests?/` 에 매칭되는 등 경계 우회가 생긴다.
    # 절대외부·상위탈출·~home — 출처 무관 공통 차단. _normalize 가 루트 상대화에 성공하면 항상
    # 루트 안 상대경로이므로, `/`(절대 외부)·`..`/`../`(상위 탈출)·`~`(home, expanduser 잔존)로
    # 시작하면 프로젝트 루트 밖이다 (#694 codex P1/P2). 원본을 ALLOW 패턴에 먹이면 `../tests/x`
    # 가 `(^|/)tests?/` 에 매칭되는 우회가 생긴다.
    if norm.startswith("/") or norm == ".." or norm.startswith("../") or norm.startswith("~"):
        # 임시 폴더(세션 임시 폴더 포함) 쓰기는 제품 파일을 바꾸지 않으므로 모든 agent 에 허용한다.
        # norm 은 심볼릭 해소 후 경로라 임시 폴더 안 링크로 프로젝트 파일을 가리켜도 여기 오지 않는다.
        # 프로젝트가 임시 폴더 안에 있으면 이웃 경로가 다른 작업 폴더일 수 있어 허용하지 않는다.
        if _in_temp_dir(norm) and not _in_temp_dir(str(_boundary_root(cwd or Path.cwd()).resolve())):
            return None
        return (
            f"{agent} 경계 밖 경로 차단: `{norm}` — 프로젝트 루트 밖 write 금지 "
            f"(.. 상위 탈출 / 절대 외부 / ~ home)."
        )

    # 1. INFRA pattern → 모든 agent 차단.
    matched = _matches_any(norm, DCNESS_INFRA_PATTERNS)
    if matched:
        return f"인프라 path 보호: matched `{matched}` (DCNESS_INFRA_PATTERNS)"

    # 2. 설계 agent root-flat legacy deny → ALLOW 검사보다 먼저 (#810).
    if agent in _ARCHITECT_AGENTS:
        matched = _matches_any(norm, _ARCHITECT_ROOT_FLAT_DENY)
        if matched:
            return (
                f"{agent} root-flat legacy 산출물 차단: `{norm}` matched `{matched}` — "
                f"epic 산출물은 docs/epics/<epic>/ 아래에 작성해야 함."
            )

    # 3. 코드 agent 전용영역 deny → ALLOW 검사보다 먼저 (#694 codex P2).
    #    언어 중립 ALLOW 패턴이 docs/·design-variants/ 하위 동명 디렉토리/파일명을
    #    re.search 로 우회 허용하는 것을 차단 — docs/ 와 canvas 확정본은 코드 agent 영역이 아니다.
    #    단 현재 task 의 `### 수정 허용` 에 파일 경로로 명시된 docs 문서는 연다(디렉토리·glob 제외).
    #    수정 허용을 정하는 계획 문서는 범위를 스스로 넓힐 수 있어 열지 않는다.
    if agent in _CODE_AGENTS:
        deny = _CODE_AGENT_EXCLUSIVE_DENY
        task_scope_paths = tuple(task_scope_paths)
        files = {p.strip() for p in task_scope_paths if not p.strip().endswith("/") and not any(c in p for c in "*?")}
        base = cwd or Path.cwd()
        root = _boundary_root(base)
        literal = os.path.relpath(os.path.abspath(os.path.join(base, file_path)), os.path.abspath(root))
        if norm in files and literal in files and not _defines_task_scope(root, norm):
            deny = tuple(p for p in deny if p != r'^docs/')
        matched = _matches_any(norm, deny)
        if matched:
            return (
                f"{agent} 전용영역 침범 차단: `{norm}` matched `{matched}` — "
                f"docs/ 와 docs/design-variants/ 확정본은 코드 agent write 금지."
            )

    # 4. 프로젝트별 boundary override (#696) — 코어 ALLOW 검사 직전에 적용.
    #    INFRA(1)·코드 agent 전용 deny(2) 를 모두 통과한 뒤이므로, override 는 되돌릴 수
    #    없는 경계를 건드리지 못한다 (가드 = 검사 순서). remove 는 ALLOW 보다 우선하는
    #    DENY 오버레이, add 는 코어 ALLOW 확장.
    try:
        overrides = load_project_boundary_overrides(cwd)
    except ValueError as exc:
        return f"{agent} 프로젝트 boundary 설정 거부: {exc}"
    add_patterns, remove_patterns = _effective_overrides(overrides, agent)

    # 3a. remove 오버레이 — 코어 기본 허용 경로를 이 프로젝트에서 제거.
    if remove_patterns:
        matched = _matches_any(norm, remove_patterns)
        if matched:
            return (
                f"{agent} 프로젝트 boundary remove: `{norm}` matched `{matched}` "
                f"(.dcness/boundary.json — 코어 기본값에서 제거)"
            )

    allowed = ALLOW_MATRIX.get(agent)
    # write-zero agent (판정/검증 전용 — impl-validator / architecture-validator /
    # product-acceptance 의 빈 ALLOW) 는
    # 프로젝트 add 나 impl task-scope 로도 write 를 열 수 없다 (#696 codex P2).
    # "검증자는 자기가 검증하는 것을 못 고친다" 는 역할 격리는 catastrophic gate
    # 신뢰의 근간이라 되돌릴 수 없는 경계다 — mutation agent 내부 경계만 run scope 로
    # 확장할 수 있고 검증자를 mutation agent 로 승격할 수는 없다.
    if allowed == ():
        return (
            f"{agent} 는 write-zero(판정/검증 전용) — 프로젝트 boundary add나 impl task-scope로도 "
            f"write 를 열 수 없다 (`{norm}`): 검증자 역할 격리는 되돌릴 수 없는 경계."
        )

    # 3b. 현재 impl task-scope — plan 에 이미 승인된 정확한 경로만 이 run 에서 허용.
    #     INFRA/exclusive deny/remove/write-zero 를 모두 통과한 build-worker 만 열 수 있다.
    if agent == "build-worker" and _matches_task_scope(norm, task_scope_paths):
        return None

    # 3c. ALLOW_MATRIX (코어 + 프로젝트 add) 미매칭 → 차단.
    if allowed is None:
        # 미정의 agent — false positive 회피로 통과.
        return None
    effective = allowed + add_patterns
    if not _matches_any(norm, effective):
        return (
            f"{agent} ALLOW_MATRIX 미매칭: `{norm}` "
            f"(ALLOW_MATRIX — 허용 = {list(effective)})"
        )
    return None


def _plugin_read_zone_rel(
    file_path: str,
    cwd: Path,
    plugin_root: Optional[str],
) -> Optional[str]:
    """활성 plugin 지침 구역(agents/·docs/plugin/) 안이면 plugin-relative 경로를,
    아니면 None 을 반환한다.

    판정은 활성 plugin root (plugin_root, 기본 CLAUDE_PLUGIN_ROOT) 기준 — 대상과 root 를
    모두 resolve() 후 상대화한다. 반환된 상대경로는 호출부에서 READ_DENY 검사 대상으로
    쓰인다 (절대 root prefix 우발 매칭 방지).
    """
    if not plugin_root:
        return None
    try:
        root = Path(plugin_root).expanduser().resolve()
        p = Path(file_path).expanduser()
        target = (p if p.is_absolute() else (cwd / p)).resolve()
        rel = str(target.relative_to(root))
    except (OSError, ValueError, RuntimeError):
        return None
    if not _matches_any(rel, _PLUGIN_READ_ALLOW_ZONES):
        return None
    return rel


def takes_effect_without_commit(file_path: str, *, cwd: Optional[Path] = None) -> bool:
    """커밋하지 않아도 효력이 생기는 write 대상인지 — 프로젝트 루트 밖 또는 INFRA.

    check_write_allowed 와 같은 정규화(심볼릭 해소)로 판정한다. headless worker 종료 검사는
    추적 안 된 범위 밖 파일 중 이 판정이 True 인 것만 차단하고, 나머지는 메인 판단에 넘긴다.
    """
    # 링크는 놓인 위치와 가리키는 대상 양쪽에서 효력이 생기므로 둘 다 본다.
    # git 은 디렉토리 링크를 끝 `/` 없는 이름 하나로 보여주므로 디렉토리 형태로도 본다.
    literal = posixpath.normpath(file_path.replace(os.sep, "/"))
    norm = _normalize(file_path, cwd)
    if norm.startswith("/") or norm == ".." or norm.startswith("../") or norm.startswith("~"):
        return True
    for candidate in (literal, literal + "/", norm, norm + "/"):
        if _matches_any(candidate, DCNESS_INFRA_PATTERNS) is not None:
            return True
    return False


def check_read_allowed(
    agent: Optional[str],
    file_path: str,
    *,
    cwd: Optional[Path] = None,
    plugin_root: Optional[str] = None,
) -> Optional[str]:
    """Read 검사 — block reason str / None=allow.

    메인 = 통과. is_infra_project = 통과. opt-out = 통과.
    READ_DENY_MATRIX = agent 별 차단. 전 agent 공통 읽기 금지는 없다 — 읽기는 상태를
    바꾸지 않으므로 DCNESS_INFRA_PATTERNS 는 쓰기(check_write_allowed)만 막는다.

    plugin_root 미지정 시 CLAUDE_PLUGIN_ROOT env 로 폴백 (file-guard hook 은 이 env 를
    CC 로부터 자동 수신 — is_infra_project 참조).
    """
    if not agent:
        return None
    if is_infra_project(cwd):
        return None
    if is_opt_out(cwd):
        return None
    if cwd is None:
        cwd = Path.cwd()
    if plugin_root is None:
        plugin_root = os.environ.get("CLAUDE_PLUGIN_ROOT") or None

    norm = _normalize(file_path, cwd)

    # 활성 plugin 지침 구역 안이면 plugin-relative 경로에, 밖이면 norm 에 deny 를 적용한다.
    zone_rel = _plugin_read_zone_rel(file_path, cwd, plugin_root)
    deny = READ_DENY_MATRIX.get(agent, ())
    deny_target = zone_rel if zone_rel is not None else norm
    matched = _matches_any(deny_target, deny)
    if matched:
        return (
            f"{agent} READ_DENY_MATRIX 매칭: `{deny_target}` "
            f"(READ_DENY_MATRIX matched `{matched}`)"
        )

    return None


# ── Bash heuristic ────────────────────────────────────────────────────

# v1: 명시적 write 구문(sed/perl -i / cp / mv / rm / tee / 리다이렉션) 만 잡는다.
# Bash 전체를 보안 파서처럼 해석하지 않는다. 단, 후보를 잡을 때는 "path처럼 보이는 모든
# 토큰" 이 아니라 실제 write 대상만 추출해 read operand 오차단을 줄인다.
_BASH_WRITE_INDICATORS: tuple[str, ...] = (
    r'\bsed\b\s+(?:[-]\w*i\w*|--in-place)',
    r'\bawk\b\s+(?:[-]\w*i\w*|--in-place)',
    r'\bperl\b\s+[-]\w*i',
    r'\b(?:cp|mv|rm)\b\s+',
    r'>\s*\S',     # redirect (writing)
    r'>>\s*\S',    # append redirect
    r'\btee\b',
    r'\bpython(?:\d+(?:\.\d+)*)?\b',
)
_WRITE_REDIRECT_OPS = frozenset({">", ">>", ">|", "&>", ">&", "<>"})
_READ_REDIRECT_OPS = frozenset({"<", "<<", "<<-"})
_SHELL_SEPARATORS = frozenset({"&&", "||", ";", "|", "&"})
_PATH_PUNCTUATION = "();<>|&\n"
# 셸 줄 연속 — 이스케이프되지 않은 `\` + 줄바꿈은 지워지고 명령이 이어진다 (`\\` + 줄바꿈은 경계).
_LINE_CONTINUATION_RE = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")
_CP_VALUE_FLAGS = frozenset({"-t", "--target-directory"})
_SED_EXPR_FLAGS = frozenset({"-e", "--expression", "-f", "--file"})

# ── write target 이 아닌 redirect 대상 (#705) ─────────────────────────
# `cmd 2>&1` 의 `1` (fd 복제) 과 `cmd > /dev/null` 의 `/dev/null` (device sink) 은
# 프로젝트 파일 write 가 아니다. 이들이 write target 으로 추출되면 ALLOW 미매칭(`1`) /
# 경계 밖(`/dev/null`) 차단이 발화하는데, `2>&1`·`>/dev/null` 은 테스트/lint 게이트 호출의
# 보편 스펠링이라 sub-agent (특히 worktree 기반 /impl-loop 의 build-worker) 의 read-only
# 검증 실행이 통째로 막히고, 검증 미실행이 정적 분석 PASS 로 흡수되는 false-clean 으로
# 이어졌다. device sink 는 *동등 스펠링 정규화 후 일치* 만 — `/dev/shm/...` 등 하위 경로,
# `..` 탈출(`/dev/null/../../etc/x`), 대소문자 변형(POSIX 는 case-sensitive)은 일반 경계 검사 유지.
_DEVICE_SINKS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"})


def _is_device_sink(path: str) -> bool:
    """`/dev/./null`·`//dev/null` 같은 동등 스펠링을 정규화해 sink 판정 (#705 리뷰).

    os.path.normpath 는 선두 `//` 를 POSIX 규약상 보존하므로 중복 슬래시를 먼저 접는다.
    `..` 가 섞이면 normpath 결과가 sink 정확 일치에서 벗어나 일반 검사로 흘러간다.
    """
    return os.path.normpath(re.sub(r"/{2,}", "/", path)) in _DEVICE_SINKS


def _is_fd_dup_target(op: str, target: str) -> bool:
    """`>&` 의 대상이 fd 숫자(`2>&1`) 또는 `-`(fd 닫기, `2>&-`) 면 파일 아님.

    bash 시맨틱 그대로 — `>&word` 는 word 가 숫자/`-` 면 fd 복제, 그 외면 파일 redirect
    (csh 스타일 `>& out.log` 는 계속 write target). `&>word` 는 항상 파일이라 비대상.
    fd 는 ASCII 숫자만 — 유니코드 숫자(`>&²`)는 bash 가 파일명으로 취급 (#705 리뷰).
    """
    return op == ">&" and ((target.isascii() and target.isdigit()) or target == "-")


def _shell_tokens_for_paths(command: str) -> list[str]:
    """Path 추출용 shell tokenization.

    `shlex` 로 quote 를 해석하고 punctuation 을 분리한다. unmatched quote 등으로 실패하면
    빈 list 를 반환한다. 이 hook 은 보안 경계가 아니라 실수 방지용 denylist 이므로
    parse 불능 command 에서 억지 추출로 false positive 를 만들지 않는다.
    """
    try:
        # 인용되지 않은 줄바꿈도 명령 경계다 (`T=a` 다음 줄 `sed -i .. "$T"`) — whitespace 에서
        # 빼고 punctuation 으로 둔다. 인용 안 줄바꿈과 `\` 줄 연속은 shlex 가 단어로 유지한다.
        text = _LINE_CONTINUATION_RE.sub(r"\1", _strip_heredocs(command))
        lexer = shlex.shlex(text, posix=True, punctuation_chars=_PATH_PUNCTUATION)
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return []


def _is_shell_separator(tok: str) -> bool:
    # shlex 는 붙은 punctuation 을 한 토큰으로 묶는다(`);`, `;\n`, `&&\n`).
    return tok in _SHELL_SEPARATORS or (
        bool(tok) and set(tok) <= set(";|&\n()") and (";" in tok or "\n" in tok)
    )


def _split_shell_segments(tokens: list[str]) -> list[tuple[list[str], str, str]]:
    """(segment, 앞 연산자, 뒤 연산자) 목록. 연산자가 없으면 빈 문자열."""
    segments: list[tuple[list[str], str, str]] = []
    cur: list[str] = []
    prev_op = ""
    for tok in tokens:
        if _is_shell_separator(tok):
            if cur:
                segments.append((cur, prev_op, tok))
                cur = []
            prev_op = tok
        else:
            cur.append(tok)
    if cur:
        segments.append((cur, prev_op, ""))
    return segments


def _strip_redirections_for_paths(tokens: list[str]) -> tuple[list[str], list[str]]:
    """segment 에서 redirection write target 을 수집하고 command argv 만 반환."""
    argv: list[str] = []
    paths: list[str] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        # `2>err.log` 는 shlex 가 `2`, `>`, `err.log` 로 분리한다. fd 번호는 argv 에 넣지 않는다.
        if tok.isdigit() and i + 1 < len(tokens) and tokens[i + 1] in (
            _WRITE_REDIRECT_OPS | _READ_REDIRECT_OPS
        ):
            op = tokens[i + 1]
            if i + 2 < len(tokens) and op in _WRITE_REDIRECT_OPS:
                # fd 복제 (`2>&1`) / 닫기 (`2>&-`) 는 파일 write 아님 (#705).
                if not _is_fd_dup_target(op, tokens[i + 2]):
                    paths.append(tokens[i + 2])
            i += 3 if i + 2 < len(tokens) else 2
            continue
        if tok in (_WRITE_REDIRECT_OPS | _READ_REDIRECT_OPS):
            if i + 1 < len(tokens) and tok in _WRITE_REDIRECT_OPS:
                # fd 복제 (`>&2`) / 닫기 (`>&-`) 는 파일 write 아님 (#705).
                if not _is_fd_dup_target(tok, tokens[i + 1]):
                    paths.append(tokens[i + 1])
            i += 2 if i + 1 < len(tokens) else 1
            continue
        argv.append(tok)
        i += 1
    return argv, paths


def _command_positionals(args: list[str], value_flags: frozenset = frozenset()) -> list[str]:
    out: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            out.extend(args[i + 1:])
            break
        if arg.startswith("-") and arg != "-":
            base = arg.split("=", 1)[0]
            if base in value_flags and "=" not in arg:
                i += 2
            else:
                i += 1
            continue
        out.append(arg)
        i += 1
    return out


def _target_directory_flag(args: list[str]) -> Optional[str]:
    for i, arg in enumerate(args):
        if arg.startswith("--target-directory="):
            return arg.split("=", 1)[1]
        if arg == "-t" and i + 1 < len(args):
            return args[i + 1]
        if arg == "--target-directory" and i + 1 < len(args):
            return args[i + 1]
    return None


def _sed_short_options_include_in_place(arg: str) -> bool:
    if not arg.startswith("-") or arg.startswith("--") or arg == "-":
        return False
    for opt in arg[1:]:
        if opt == "i":
            return True
        if opt in ("e", "f"):
            return False
    return False


def _sed_in_place_targets(args: list[str]) -> list[str]:
    in_place = False
    expression_supplied = False
    script_consumed = False
    targets: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            targets.extend(p for p in args[i + 1:] if p and "://" not in p)
            break
        if arg in ("-i", "--in-place"):
            in_place = True
            # BSD sed: `sed -i '' 's/x/y/' file`
            if i + 1 < len(args) and args[i + 1] == "":
                i += 2
            else:
                i += 1
            continue
        if _sed_short_options_include_in_place(arg):
            in_place = True
            i += 1
            continue
        if arg.startswith("--in-place"):
            in_place = True
            i += 1
            continue
        if arg in _SED_EXPR_FLAGS:
            expression_supplied = True
            i += 2
            continue
        if (
            arg.startswith("-e")
            or arg.startswith("--expression=")
            or arg.startswith("-f")
            or arg.startswith("--file=")
        ):
            expression_supplied = True
            i += 1
            continue
        if arg.startswith("-") and arg != "-":
            i += 1
            continue
        if not expression_supplied and not script_consumed:
            script_consumed = True
            i += 1
            continue
        if arg and "://" not in arg:
            targets.append(arg)
        i += 1
    return targets if in_place else []


def _perl_in_place_targets(args: list[str]) -> list[str]:
    in_place = False
    targets: list[str] = []
    skip_next_expr = False
    for arg in args:
        if skip_next_expr:
            skip_next_expr = False
            continue
        if arg == "--":
            continue
        if arg.startswith("-") and arg != "-":
            if "i" in arg.lstrip("-"):
                in_place = True
            # `-e 'script'`, `-pe 'script'`, `-E 'script'` 등은 다음 토큰이 program text.
            opt = arg.lstrip("-")
            if ("e" in opt or "E" in opt) and opt.lower().endswith(("e", "pe", "ne")):
                skip_next_expr = True
            continue
        if arg and "://" not in arg:
            targets.append(arg)
    return targets if in_place else []


def _awk_in_place_targets(args: list[str]) -> list[str]:
    in_place = False
    program_supplied = False
    program_consumed = False
    targets: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            targets.extend(p for p in args[i + 1:] if p and "://" not in p)
            break
        if arg == "-i":
            if i + 1 < len(args) and args[i + 1] == "inplace":
                in_place = True
            i += 2
            continue
        if arg in ("-iinplace", "--include=inplace"):
            in_place = True
            i += 1
            continue
        if arg in ("-f", "--file"):
            program_supplied = True
            i += 2
            continue
        if arg.startswith("-f") or arg.startswith("--file="):
            program_supplied = True
            i += 1
            continue
        if arg in ("-v", "-F") and i + 1 < len(args):
            i += 2
            continue
        if arg.startswith("-") and arg != "-":
            i += 1
            continue
        if not program_supplied and not program_consumed:
            program_consumed = True
            i += 1
            continue
        # awk variable assignment arguments are not file operands.
        if arg and "://" not in arg and not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", arg):
            targets.append(arg)
        i += 1
    return targets if in_place else []


def _command_write_targets(argv: list[str]) -> list[str]:
    toks = _peel_wrappers(argv)
    if not toks:
        return []
    cmd = _command_basename(toks[0])
    args = toks[1:]
    if cmd == "cp":
        target_dir = _target_directory_flag(args)
        if target_dir is not None:
            return [target_dir]
        pos = _command_positionals(args, _CP_VALUE_FLAGS)
        return [pos[-1]] if len(pos) >= 2 else []
    if cmd == "mv":
        target_dir = _target_directory_flag(args)
        pos = _command_positionals(args, _CP_VALUE_FLAGS)
        return ([target_dir] if target_dir is not None else []) + pos
    if cmd == "rm":
        return _command_positionals(args)
    if cmd == "tee":
        return _command_positionals(args)
    if cmd == "sed":
        return _sed_in_place_targets(args)
    if cmd == "perl":
        return _perl_in_place_targets(args)
    if cmd in ("awk", "gawk"):
        return _awk_in_place_targets(args)
    return []


# ── python 파일 쓰기 + 쉘 변수 대상 (#1269) ─────────────────────────────
# `python3 - <<'EOF' … open(p,'w') … EOF`, `python3 -c "Path('x').write_text(..)"` 처럼
# Bash 안 python 이 프로젝트 파일을 쓰면 위 shell 구문 추출만으로는 대상이 빠진다.
# python 스크립트는 ast 로 읽고, 경로가 변수면 같은 스크립트 안 대입값으로 푼다.
# 끝내 못 푸는 쓰기는 추측하지 않고 unresolved 로 돌려 hook 이 fail-open 으로 기록한다.
_PYTHON_CMD_RE = re.compile(r"^python(?:\d+(?:\.\d+)*)?$")
_PYTHON_VALUE_OPTS = frozenset({"-X", "-W", "-Q"})
_PYTHON_WRITE_HINT_RE = re.compile(r"\bopen\s*\(|\.write_(?:text|bytes)\s*\(")
_PYTHON_OPEN_MODULES = frozenset({"io", "builtins", "codecs"})
_PYTHON_PATH_CTORS = frozenset({"Path", "PurePath", "PosixPath", "pathlib.Path", "os.path.join"})
_SHELL_VAR_RE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
_SHELL_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
# 인용 여부와 무관하게 확장 결과가 그대로 한 단어인 값 — 단어 분리·glob·`~` 확장이 없다.
_SHELL_LITERAL_WORD_RE = re.compile(r"[A-Za-z0-9_./@%+=:,-]+")
_SHELL_DECLARE_WORDS = frozenset({"export", "readonly", "local", "declare", "typeset"})
_SHELL_CHDIR_WORDS = frozenset({"cd", "pushd", "popd"})
_SHELL_DYNAMIC_COMMANDS = frozenset({"eval", "source", "."})
_SHELL_BACKGROUND_RE = re.compile(r"(?<!&)&(?!&)")
_SHELL_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# 이 단어로 시작하는 segment 나 `(`/`)` 가 있으면 대입의 실행 여부를 순서만으로 확정할 수 없다.
_SHELL_CONTROL_WORDS = frozenset({
    "if", "then", "else", "elif", "fi", "case", "esac", "while", "until", "for",
    "select", "do", "done", "function", "{", "}", "!",
})


def _python_program(segment: list[str]) -> Optional[tuple[str, str]]:
    """python 실행 segment 의 프로그램 출처 — ("c", 스크립트) / ("stdin", "") / None.

    None = python 이 아니거나 `-m`·스크립트 파일 실행이다. 이때 표준입력은 데이터이지
    실행 코드가 아니다.
    """
    argv = _peel_wrappers(_strip_redirections_for_paths(segment)[0])
    if not argv or not _PYTHON_CMD_RE.match(_command_basename(argv[0])):
        return None
    i = 1
    while i < len(argv):
        arg = argv[i]
        if arg == "-c":
            return ("c", argv[i + 1]) if i + 1 < len(argv) else None
        if arg == "-":
            return ("stdin", "")
        if arg == "-m" or not arg.startswith("-"):
            return None
        i += 2 if arg in _PYTHON_VALUE_OPTS else 1
    return ("stdin", "")


def _python_reads_stdin_program(text: str, *, last: bool) -> bool:
    segments = _split_shell_segments(_shell_tokens_for_paths(text))
    if not segments:
        return False
    segment, prev_op, _ = segments[-1] if last else segments[0]
    if not last and prev_op != "|":
        return False
    program = _python_program(segment)
    return program is not None and program[0] == "stdin"


def _python_scripts(command: str) -> list[str]:
    """Bash command 안에서 python 이 실행하는 스크립트 본문(heredoc / `-c`) 목록."""
    scripts: list[str] = []
    for m in _HEREDOC_RE.finditer(command):
        line_start = command.rfind("\n", 0, m.start()) + 1
        # heredoc 을 받는 명령(`python3 - <<EOF`) 또는 pipe 로 이어 받는 명령(`cat <<EOF | python3 -`).
        if _python_reads_stdin_program(
            command[line_start:m.start()], last=True
        ) or _python_reads_stdin_program(m.group("rest"), last=False):
            body = m.group(0).split("\n", 1)[1]
            scripts.append(body.rsplit("\n", 1)[0] if "\n" in body else "")
    for segment, _, _ in _split_shell_segments(_shell_tokens_for_paths(command)):
        program = _python_program(segment)
        if program is not None and program[0] == "c":
            scripts.append(program[1])
    return scripts


def _python_call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        prefix = _python_call_name(func.value)
        return f"{prefix}.{func.attr}" if prefix else ""
    return ""


def _python_write_call(call: ast.Call) -> tuple[Optional[ast.expr], Optional[ast.expr]]:
    """쓰기 가능 호출이면 (대상 expr, mode expr). mode None = 항상 쓰기. 아니면 (None, None)."""
    func = call.func
    name = _python_call_name(func)
    mode_kw = next((kw.value for kw in call.keywords if kw.arg == "mode"), None)
    read_mode = ast.Constant("r")
    if name == "open" or (
        isinstance(func, ast.Attribute)
        and func.attr == "open"
        and name.split(".")[0] in _PYTHON_OPEN_MODULES
    ):
        target = call.args[0] if call.args else next(
            (kw.value for kw in call.keywords if kw.arg == "file"), None
        )
        mode = call.args[1] if len(call.args) > 1 else mode_kw
        return target, mode or read_mode
    if isinstance(func, ast.Attribute) and func.attr == "open":  # Path(..).open(mode)
        return func.value, (call.args[0] if call.args else mode_kw) or read_mode
    if isinstance(func, ast.Attribute) and func.attr in ("write_text", "write_bytes"):
        return func.value, None
    return None, None


class _LoopDef:
    """`for name in <iter>` 정의. iter 가 리터럴 목록이면 원소 하나하나가 반복마다의 값이다."""

    __slots__ = ("iter", "site")

    def __init__(self, iter_expr: ast.expr, site: ast.AST) -> None:
        self.iter = iter_expr
        self.site = site


class _ValueDef:
    """`name = <value>` 정의. value 안의 이름은 site(대입문) 기준으로 다시 푼다."""

    __slots__ = ("value", "site")

    def __init__(self, value: ast.expr, site: ast.AST) -> None:
        self.value = value
        self.site = site


_LOOP_NODES = (ast.For, ast.AsyncFor)
_REPEAT_NODES = (ast.For, ast.AsyncFor, ast.While)
_COMPREHENSION_NODES = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
_STATEMENT_LIST_FIELDS = ("body", "orelse", "finalbody", "handlers", "cases")
_NOT_FOUND = object()


class _PythonWriteScanner:
    """한 python 스크립트의 파일 쓰기 대상을 ast 로 찾는다 (best-effort).

    이름의 값은 쓰기 호출 지점에 실제로 도달하는 정의 하나로 정한다. 같은 블록에서 호출보다
    앞선 가장 가까운 단순 대입, 또는 호출을 감싼 반복문의 변수다. 그 사이에 조건문·반복문 안의
    재대입이 끼어 있거나 반복문 본문이 그 이름을 다시 바꾸면 실행 지점의 값을 모르므로 미확정이다.
    리터럴 목록을 도는 반복문 변수는 원소 하나를 대입한 조합마다 표현식 전체를 계산한다 —
    같은 변수가 두 번 나와도 한 조합 안에서는 같은 값이다. 하나라도 확정할 수 없으면 전체를
    미확정(None)으로 본다.
    """

    _MAX_DEPTH = 8
    _MAX_VALUES = 64

    def __init__(self, tree: ast.AST) -> None:
        self.tree = tree
        self.parents: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        # 스크립트 안에서 대입·반복문·인자로 정의된 이름 (import 한 모듈 이름은 제외).
        self.bound_names: set[str] = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
        } | {node.arg for node in ast.walk(tree) if isinstance(node, ast.arg)}

    @staticmethod
    def _defined_names(node: ast.AST) -> Iterable[str]:
        """node 자체가 정의하는 이름 — 대입 대상·인자·def/class·import·except·match 패턴."""
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            yield node.id
        elif isinstance(node, ast.arg):
            yield node.arg
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                yield alias.asname or alias.name.split(".")[0]
        elif isinstance(node, ast.ExceptHandler) and node.name:
            yield node.name
        elif type(node).__name__ in ("MatchAs", "MatchStar"):
            match_name = getattr(node, "name", None)
            if match_name:
                yield match_name
        elif type(node).__name__ == "MatchMapping":
            rest = getattr(node, "rest", None)
            if rest:
                yield rest

    def _binds_name(self, node: ast.AST, name: str) -> bool:
        return any(name in self._defined_names(sub) for sub in ast.walk(node))

    def _header_binds(self, parent: ast.AST, name: str) -> bool:
        """parent 의 본문 블록을 뺀 머리 부분(with 대상, except 이름, match 패턴 등)이 name 을 정의하는가."""
        if name in self._defined_names(parent):
            return True
        body_nodes = {
            id(stmt)
            for field in _STATEMENT_LIST_FIELDS
            for stmt in (getattr(parent, field, None) or [])
            if isinstance(getattr(parent, field, None), list)
        }
        return any(
            self._binds_name(child, name)
            for child in ast.iter_child_nodes(parent)
            if id(child) not in body_nodes
        )

    @staticmethod
    def _earlier_blocks(parent: ast.AST, node: ast.AST) -> list[ast.AST]:
        """node 가 든 블록보다 먼저 실행될 수 있는 같은 구문의 형제 블록 문장들."""
        def block(field: str) -> list[ast.AST]:
            value = getattr(parent, field, None)
            return list(value) if isinstance(value, list) else []

        if type(parent).__name__ in ("Try", "TryStar"):
            if node in block("finalbody"):
                return block("body") + block("handlers") + block("orelse")
            if node in block("handlers") or node in block("orelse"):
                return block("body")
        if isinstance(parent, _REPEAT_NODES) and node in block("orelse"):
            return block("body")
        return []

    def _comprehension_def(
        self, generators: Sequence[ast.comprehension], name: str
    ) -> Union[_LoopDef, None, object]:
        """보이는 generator 중 가장 안쪽의 name 정의. 없으면 _NOT_FOUND."""
        for gen in reversed(generators):
            if isinstance(gen.target, ast.Name) and gen.target.id == name:
                return _LoopDef(gen.iter, gen)
            if self._binds_name(gen.target, name):
                return None
        return _NOT_FOUND

    @staticmethod
    def _direct_value(stmt: ast.AST, name: str) -> Optional[ast.expr]:
        """stmt 가 name 에 단순 대입(`name = v`, `name: T = v`)이면 v."""
        if isinstance(stmt, ast.Assign) and all(isinstance(t, ast.Name) for t in stmt.targets):
            if any(isinstance(t, ast.Name) and t.id == name for t in stmt.targets):
                return stmt.value
        if (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id == name
        ):
            return stmt.value
        return None

    def _reaching(self, name: str, site: ast.AST) -> Optional[Union[_LoopDef, _ValueDef]]:
        """site 에 도달하는 name 의 정의. 확정할 수 없으면 None."""
        node = site
        while node in self.parents:
            parent = self.parents[node]
            if isinstance(parent, ast.comprehension):
                # generator 의 iter 는 그보다 앞선 generator 만, 조건(ifs)은 자신까지 본다.
                comp = self.parents[parent]
                generators = comp.generators  # type: ignore[attr-defined]
                index = generators.index(parent)
                visible = generators[:index] if node is parent.iter else generators[: index + 1]
                found = self._comprehension_def(visible, name)
                if found is not _NOT_FOUND:
                    return found  # type: ignore[return-value]
                if isinstance(comp, ast.GeneratorExp) and not (index == 0 and node is parent.iter):
                    return None  # generator 는 첫 반복 대상만 생성 시점에 계산한다 — 나머지는 소비 시점 값.
                node = comp
                continue
            if isinstance(parent, _COMPREHENSION_NODES):
                found = self._comprehension_def(parent.generators, name)
                if found is not _NOT_FOUND:
                    return found  # type: ignore[return-value]
                if isinstance(parent, ast.GeneratorExp) and node is not parent.generators[0]:
                    return None  # generator 본문은 소비 시점에 실행된다 — 바깥 이름 값을 모른다.
            if isinstance(parent, _LOOP_NODES) and node in parent.body:
                own_target = isinstance(parent.target, ast.Name) and parent.target.id == name
                if own_target:
                    rebinds = any(self._binds_name(stmt, name) for stmt in parent.body)
                    return None if rebinds else _LoopDef(parent.iter, parent)
            is_statement = isinstance(parent, (ast.stmt, ast.excepthandler)) or (
                type(parent).__name__ == "match_case"
            )
            if is_statement and self._header_binds(parent, name):
                # 감싼 구문의 머리(with 대상, except 이름, match 패턴, for 변수, 같은 문장의 :=)가
                # 이 이름을 다시 정의한다 — 호출이 본문에 있든 머리 안에 있든 값을 확정할 수 없다.
                return None
            if any(self._binds_name(stmt, name) for stmt in self._earlier_blocks(parent, node)):
                return None  # try 본문·반복문 본문처럼 먼저 실행된 형제 블록이 값을 바꿨을 수 있다.
            if isinstance(parent, _REPEAT_NODES) and node in parent.body:
                body_rebinds = any(self._binds_name(stmt, name) for stmt in parent.body)
                if body_rebinds and not self._assigned_before_without_rebind(
                    parent.body, node, name
                ):
                    return None  # 이전 반복의 재대입 값이 도달할 수 있다.
            for field in _STATEMENT_LIST_FIELDS:
                stmts = getattr(parent, field, None)
                if isinstance(stmts, list) and node in stmts:
                    for sibling in reversed(stmts[: stmts.index(node)]):
                        value = self._direct_value(sibling, name)
                        if value is not None:
                            return _ValueDef(value, sibling)
                        if self._binds_name(sibling, name):
                            return None
                    break
            if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                return None  # 함수 인자·바깥 정의는 호출 시점의 값을 모른다.
            node = parent
        return None

    def _assigned_before_without_rebind(
        self, stmts: Sequence[ast.AST], node: ast.AST, name: str
    ) -> bool:
        """반복문 본문에서 node 앞에 name 의 단순 대입이 있고 node 부터 끝까지 재대입이 없는가."""
        index = stmts.index(node)
        for sibling in reversed(stmts[:index]):
            if self._direct_value(sibling, name) is not None:
                return not any(self._binds_name(stmt, name) for stmt in stmts[index:])
            if self._binds_name(sibling, name):
                return False
        return False

    def resolve_all(self, expr: ast.expr, site: ast.AST) -> Optional[frozenset[str]]:
        """반복문 변수 값 조합마다 expr 를 계산한 결과 집합."""
        loops = self._loop_values(expr, site, depth=0)
        if loops is None:
            return None
        envs: list[dict[int, str]] = [{}]
        for key, values in sorted(loops.items()):
            envs = [{**env, key: value} for env in envs for value in values]
            if len(envs) > self._MAX_VALUES:
                return None
        results: set[str] = set()
        for env in envs:
            value = self.resolve(expr, site, env)
            if value is None:
                return None
            results.add(value)
        return frozenset(results) if results else None

    def _loop_values(
        self, expr: ast.AST, site: ast.AST, *, depth: int
    ) -> Optional[dict[int, list[str]]]:
        """expr 가 (도달 정의를 거쳐) 참조하는 반복문과 그 원소 값들. 원소를 못 풀면 None."""
        found: dict[int, list[str]] = {}
        if depth > self._MAX_DEPTH:
            return None
        for node in ast.walk(expr):
            if not (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)):
                continue
            definition = self._reaching(node.id, site)
            if isinstance(definition, _ValueDef):
                nested = self._loop_values(definition.value, definition.site, depth=depth + 1)
                if nested is None:
                    return None
                found.update(nested)
            elif isinstance(definition, _LoopDef):
                elements = self._iter_elements(definition.iter, definition.site, depth + 1)
                if elements is None:
                    return None
                values = [self.resolve(elt, elt_site, {}) for elt, elt_site in elements]
                if not values or any(value is None for value in values):
                    return None
                found[id(definition.site)] = [value for value in values if value is not None]
        return found

    def _iter_elements(
        self, expr: ast.expr, site: ast.AST, depth: int
    ) -> Optional[list[tuple[ast.expr, ast.AST]]]:
        """반복 대상이 리터럴 목록(또는 리터럴 목록이 도달하는 이름)이면 (원소, 원소 기준 지점)."""
        if depth > self._MAX_DEPTH:
            return None
        if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
            return [(elt, site) for elt in expr.elts]
        if isinstance(expr, ast.Name):
            if self._list_escapes(expr.id):
                return None  # 별칭·인자·메서드 호출로 리터럴 목록이 바뀌었을 수 있다.
            definition = self._reaching(expr.id, site)
            if isinstance(definition, _ValueDef):
                return self._iter_elements(definition.value, definition.site, depth + 1)
        return None

    def _list_escapes(self, name: str) -> bool:
        """목록 이름이 반복 대상 말고 다른 곳(별칭·인자·메서드·원소 대입)에 쓰이는가."""
        for node in ast.walk(self.tree):
            if not (isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)):
                continue
            parent = self.parents.get(node)
            if isinstance(parent, (ast.For, ast.AsyncFor, ast.comprehension)) and parent.iter is node:
                continue
            return True
        return False

    def resolve(
        self, expr: Optional[ast.expr], site: ast.AST, env: dict[int, str], depth: int = 0
    ) -> Optional[str]:
        if expr is None or depth > self._MAX_DEPTH:
            return None
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            return expr.value
        if isinstance(expr, ast.Name):
            definition = self._reaching(expr.id, site)
            if isinstance(definition, _LoopDef):
                return env.get(id(definition.site))
            if isinstance(definition, _ValueDef):
                return self.resolve(definition.value, definition.site, env, depth + 1)
            return None
        if isinstance(expr, ast.JoinedStr):
            return self._concat(expr.values, site, env, depth)
        if isinstance(expr, ast.FormattedValue):
            if expr.conversion != -1 or expr.format_spec is not None:
                return None
            return self.resolve(expr.value, site, env, depth + 1)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            return self._concat([expr.left, expr.right], site, env, depth)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
            return self._join([expr.left, expr.right], site, env, depth)
        if isinstance(expr, ast.Call):
            if _python_call_name(expr.func) in _PYTHON_PATH_CTORS:
                if not expr.args or expr.keywords:
                    return None
                return self._join(expr.args, site, env, depth)
            if isinstance(expr.func, ast.Attribute) and expr.func.attr in ("resolve", "absolute"):
                return self.resolve(expr.func.value, site, env, depth + 1)
        return None

    def _parts(
        self, parts: list[ast.expr], site: ast.AST, env: dict[int, str], depth: int
    ) -> Optional[list[str]]:
        resolved = [self.resolve(part, site, env, depth + 1) for part in parts]
        if any(part is None for part in resolved):
            return None
        return [part for part in resolved if part is not None]

    def _concat(
        self, parts: list[ast.expr], site: ast.AST, env: dict[int, str], depth: int
    ) -> Optional[str]:
        resolved = self._parts(parts, site, env, depth)
        return None if resolved is None else "".join(resolved)

    def _join(
        self, parts: list[ast.expr], site: ast.AST, env: dict[int, str], depth: int
    ) -> Optional[str]:
        resolved = self._parts(parts, site, env, depth)
        return None if not resolved else posixpath.normpath(posixpath.join(*resolved))

    def _is_module_open(self, call: ast.Call) -> bool:
        """`Image.open(f)` 처럼 import 한 다른 라이브러리의 open — Path.open(mode) 가 아니다."""
        func = call.func
        return (
            isinstance(func, ast.Attribute)
            and func.attr == "open"
            and isinstance(func.value, ast.Name)
            and func.value.id not in self.bound_names
            and func.value.id not in _PYTHON_OPEN_MODULES
            and func.value.id != "os"
        )

    def write_targets(self) -> tuple[list[str], list[str]]:
        paths: list[str] = []
        unresolved: list[str] = []
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call) or self._is_module_open(node):
                continue
            target, mode = _python_write_call(node)
            if target is None:
                continue
            if mode is not None:
                if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
                    unresolved.append(f"open mode 미확정: {ast.unparse(node)[:120]}")
                    continue
                if not set(mode.value) & set("wax+"):
                    continue  # 읽기 전용 open
            found = self.resolve_all(target, node)
            if found is None:
                unresolved.append(f"쓰기 대상 미확정: {ast.unparse(target)[:120]}")
                continue
            paths.extend(
                path for path in sorted(found) if not (path + "/").startswith(_TEMP_DIR_PREFIXES)
            )
        return paths, unresolved


def _python_write_analysis(command: str) -> tuple[list[str], list[str]]:
    """(확정된 python 쓰기 대상, 확정하지 못한 python 쓰기 설명)."""
    paths: list[str] = []
    unresolved: list[str] = []
    for script in _python_scripts(command):
        try:
            tree = ast.parse(script)
        except (SyntaxError, ValueError):
            if _PYTHON_WRITE_HINT_RE.search(script):
                unresolved.append("python 스크립트 구문 해석 불가")
            continue
        found, missing = _PythonWriteScanner(tree).write_targets()
        paths.extend(found)
        unresolved.extend(missing)
    return paths, unresolved


def _shell_vars_resolvable(segments: list[tuple[list[str], str, str]]) -> bool:
    """제어 구문·subshell 이 없는 평평한 명령에서만 대입 순서로 변수 값을 확정한다."""
    for segment, _, _ in segments:
        if segment[0] in _SHELL_CONTROL_WORDS:
            return False
        if any(tok and set(tok) <= set(_PATH_PUNCTUATION) and set(tok) & set("()") for tok in segment):
            return False
        argv = _peel_wrappers(segment)
        if argv and argv[0] in _SHELL_DYNAMIC_COMMANDS:
            return False  # eval/source 는 어떤 변수든 바꿀 수 있다.
    return True


def _simple_assignments(argv: list[str]) -> list[re.Match[str]]:
    """`T=a` / `export T=a U=b` 처럼 대입만 있는 segment 의 대입 목록. 아니면 빈 목록."""
    words = argv[1:] if argv and argv[0] in _SHELL_DECLARE_WORDS else argv
    assigns = [_SHELL_ASSIGN_RE.match(word) for word in words]
    return [m for m in assigns if m is not None] if words and all(assigns) else []


def _shell_names_rebound_elsewhere(segments: list[tuple[list[str], str, str]]) -> set[str]:
    """단순 대입 밖에서 이름이 나오는 변수 — `declare -x T=..`, `printf -v T`, `read T`,
    `T+=x` 처럼 인식하지 못한 형태로 바뀔 수 있으므로 값을 확정하지 않는다 (fail-closed).
    `$T`/`${T}` 확장 자리는 대입이 아니므로 제외한다.
    """
    names: set[str] = set()
    for segment, _, _ in segments:
        if _simple_assignments(_strip_redirections_for_paths(segment)[0]):
            continue
        for tok in segment:
            names.update(_SHELL_NAME_RE.findall(_SHELL_VAR_RE.sub(" ", tok)))
    return names


def _shell_names_literal_protected(command: str) -> set[str]:
    """작은따옴표 안이나 `\\$` 로 보호돼 확장되지 않는 `$이름`.

    shlex 토큰은 인용 정보를 잃으므로 `'$T'` 와 `"$T"` 를 구별하지 못한다. 원문에서 보호된
    자리가 있는 이름은 값을 확정하지 않는다 (fail-closed).
    """
    names: set[str] = set()
    quote: Optional[str] = None
    i = 0
    while i < len(command):
        c = command[i]
        if quote == "'":
            if c == "'":
                quote = None
            elif c == "$" and (m := _SHELL_VAR_RE.match(command, i)):
                names.add(m.group(1) or m.group(2))
        elif c == "\\":
            if m := _SHELL_VAR_RE.match(command, i + 1):
                names.add(m.group(1) or m.group(2))
            i += 2
            continue
        elif quote == '"':
            if c == '"':
                quote = None
        elif c in "'\"":
            quote = c
        i += 1
    return names


def _update_shell_assignments(
    argv: list[str],
    env: dict[str, Optional[str]],
    *,
    conditional: bool,
) -> None:
    """`T=src/a.kt` / `export T=..` 단독 segment 는 이후 segment 의 `$T` 값이 된다.

    `T=x cmd` 같은 명령 앞 env 프리픽스는 같은 segment 인자 확장에 쓰이지 않으므로 무시한다.
    확장 결과가 한 단어로 확정되지 않는 값(공백·glob·`~`·`$`·backtick)과 `&&`/`||`/pipe/
    background 로 실행 여부가 확정되지 않는 대입(conditional)은 확정 불가(None)로 둔다.
    """
    for m in _simple_assignments(argv):
        value = m.group(2)
        certain = not conditional and _SHELL_LITERAL_WORD_RE.fullmatch(value)
        env[m.group(1)] = value if certain else None


def _expand_shell_vars(
    path: str,
    env: dict[str, Optional[str]],
    rebound: set[str],
) -> str:
    names = [a or b for a, b in _SHELL_VAR_RE.findall(path)]
    if not names or any(env.get(name) is None or name in rebound for name in names):
        return path  # 확정 불가 — 원형 유지 (file boundary 가 셸 확장 경로로 차단)
    return _SHELL_VAR_RE.sub(lambda m: env.get(m.group(1) or m.group(2)) or "", path)


def _leading_cd(segments: list[tuple[list[str], str, str]]) -> str:
    """`cd <경로> && ...` 로 시작하고 다른 폴더 이동이 없는 명령의 이동 위치. 그 밖에는 빈 문자열."""
    if not segments or not _shell_vars_resolvable(segments):
        return ""
    moves = [argv for argv, _, _ in segments if argv[0] in _SHELL_CHDIR_WORDS]
    first = segments[0][0]
    # cd 가 실패하면 뒤 명령이 원래 폴더에서 실행될 수 있는 연결(`;`·줄바꿈·`||`)은 반영하지 않는다.
    chained = all(op == "&&" for _, _, op in segments[:-1])
    if moves != [first] or len(first) != 2 or first[0] != "cd" or not chained:
        return ""
    return "" if first[1].startswith("-") or set(first[1]) & set("$`") else first[1]


def _after_cd(path: str, moved: str) -> str:
    """`cd` 로 옮긴 폴더 기준의 상대경로를 명령 시작 폴더 기준으로 바꾼다."""
    return path if path.startswith(("~", "$", "`")) else os.path.join(moved, path)


def extract_bash_paths(command: str, *, follow_cd: bool = False) -> list[str]:
    """Bash command 안의 write target path 추출 (best-effort).

    이 함수는 file boundary 용이다. 따라서 `cat README.md > src/generated.ts` 에서
    `README.md` 같은 read operand 는 후보가 아니고, 실제 write target 인
    `src/generated.ts` 만 반환한다. python heredoc/`-c` 스크립트의 파일 쓰기 대상과
    같은 command 안에서 대입된 쉘 변수(`T=src/a.kt; sed -i .. "$T"`)도 푼다 (#1269).
    follow_cd=True 면 명령 맨 앞의 `cd <경로>` 로 옮긴 위치를 상대경로에 반영한다.
    """
    if not any(re.search(ind, command) for ind in _BASH_WRITE_INDICATORS):
        return []
    paths: list[str] = []
    env: dict[str, Optional[str]] = {}
    segments = _split_shell_segments(_shell_tokens_for_paths(command))
    moved = _leading_cd(segments) if follow_cd else ""
    resolvable = _shell_vars_resolvable(segments)
    rebound = (
        _shell_names_rebound_elsewhere(segments)
        | _shell_names_literal_protected(_strip_heredocs(command))
        if resolvable
        else set()
    )
    for segment, prev_op, next_op in segments:
        argv, redirect_paths = _strip_redirections_for_paths(segment)
        # 이 segment 의 리다이렉션·인자는 대입 *전* 값으로 확장된다 — 대입은 다음 segment 부터.
        for path in redirect_paths + _command_write_targets(argv):
            paths.append(_after_cd(_expand_shell_vars(path, env, rebound), moved))
        if resolvable:
            _update_shell_assignments(
                argv,
                env,
                # 붙은 연산자 토큰(`&\n`)도 있으므로 `&&` 가 아닌 단독 `&` 를 포함 여부로 본다.
                conditional=bool(set(prev_op) & set("&|"))
                or "|" in next_op
                or bool(_SHELL_BACKGROUND_RE.search(next_op)),
            )
    paths.extend(_after_cd(path, moved) for path in _python_write_analysis(command)[0])
    seen: set[str] = set()
    deduped: list[str] = []
    for path in paths:
        if _is_device_sink(path):
            continue  # `/dev/null` 등 무해 sink — 프로젝트 write 아님 (#705)
        if path not in seen:
            seen.add(path)
            deduped.append(path)
    return deduped


def unresolved_bash_python_writes(command: str) -> list[str]:
    """Bash 안 python 파일 쓰기 중 대상 경로를 확정하지 못한 항목의 설명 목록.

    `extract_bash_paths` 는 추측한 경로를 돌려주지 않는다. hook 은 이 목록을 fail-open
    진단으로 기록해 검사를 거치지 않은 쓰기가 조용히 사라지지 않게 한다.
    """
    return _python_write_analysis(command)[1]


# ── 외부 상태 변경 차단 (#597 커밋5) ─────────────────────────────
# 활성 sub-agent 의 외부 상태 변경 (git push / gh pr·issue 변경 / GitHub MCP)
# 차단. push·이슈·PR 은 메인 영역 (git-spec 절차). read-only 는 통과.
# 토큰 단위 파싱 — 문자열 grep 아님 (`gh issue list` 같은 read 를 오차단하지 않기 위함).

# 따옴표-인지 segment 분리 — shell 연산자(`&&` `||` `;` `|` `&`(백그라운드) `\n`)로 나누되
# *따옴표 안* 의 연산자는 무시한다 (codex P2 round10). 옛 방식(따옴표를 placeholder/공백으로
# 먼저 치환 후 정규식 split)은 두 결함의 근원이었다:
#   - 공백 치환(round8): value-flag(`-C`) 직후 따옴표 값을 통째로 없애 짝 파괴 → push 미탐.
#   - placeholder 치환(round9): 따옴표 친 verb/method(`git 'push'`, `gh api -X 'POST'`)가
#     placeholder 로 바뀌어 mutation 미탐.
# 따옴표-인지 스캐너는 (a) 따옴표 안 `&&` 가 가짜 segment 를 안 만들고(round8 목적 유지),
# (b) 따옴표를 *벗긴 내용* 을 토큰으로 보존해 verb/method/value 짝을 모두 살린다.
def _split_segments_quote_aware(command: str) -> list[str]:
    segments: list[str] = []
    cur: list[str] = []
    quote: Optional[str] = None
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        if quote:
            cur.append(c)
            if c == quote:
                quote = None
            i += 1
            continue
        if c in "'\"":
            quote = c
            cur.append(c)
            i += 1
            continue
        if command[i:i + 2] in ("&&", "||"):
            segments.append("".join(cur))
            cur = []
            i += 2
            continue
        if c in ";|&\n":
            segments.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(c)
        i += 1
    segments.append("".join(cur))
    return segments


def _tokenize_quote_aware(segment: str) -> list[str]:
    """공백으로 토큰 분리하되 따옴표 안 공백은 무시하고 따옴표는 *벗겨 내용 보존*.

    그룹 punctuation `(){}` 는 공백 처리 — `(git push)` 안 명령도 토큰 분리 (codex P2).
    따옴표 친 verb/method(`'push'`, `'POST'`)의 *내용* 이 토큰으로 남아 mutation 식별 가능.
    """
    segment = re.sub(r"[(){}]", " ", segment)
    tokens: list[str] = []
    cur: list[str] = []
    in_tok = False
    quote: Optional[str] = None
    for c in segment:
        if quote:
            if c == quote:
                quote = None
            else:
                cur.append(c)
            in_tok = True
        elif c in "'\"":
            quote = c
            in_tok = True
        elif c.isspace():
            if in_tok:
                tokens.append("".join(cur))
                cur = []
                in_tok = False
        else:
            cur.append(c)
            in_tok = True
    if in_tok:
        tokens.append("".join(cur))
    return tokens

# heredoc *본문(body)* 만 제거 — `cat > f <<'EOF' … git push … EOF` 처럼 heredoc 데이터
# 안의 git/gh 텍스트를 실행 명령으로 오인해 차단하는 false positive 방지 (codex P2).
# 단 opener 라인의 `<<MARKER` *뒤* 에 오는 부분(예 `&& git push`)은 실행 syntax 이므로 보존
# (codex P2 재지적) — body 는 opener 라인 다음 `\n` 부터 줄 단독 `MARKER` 까지.
_HEREDOC_RE = re.compile(
    r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1(?P<rest>[^\n]*)\n.*?^\s*\2\s*$",
    re.DOTALL | re.MULTILINE,
)


def _strip_heredocs(command: str) -> str:
    # body 만 지우고 opener 라인 잔여(rest, 예 `&& git push`)는 살린다.
    return _HEREDOC_RE.sub(lambda m: " " + m.group("rest") + " ", command)

# gh <noun> <verb> mutation 조합.
_GH_MUTATION: dict[str, frozenset] = {
    "pr": frozenset({"create", "merge", "close", "edit", "comment", "ready", "reopen", "review"}),
    "issue": frozenset({"create", "edit", "close", "comment", "delete", "reopen", "transfer", "pin", "unpin", "lock", "unlock"}),
    "release": frozenset({"create", "edit", "delete", "upload"}),
    "repo": frozenset({"create", "delete", "fork", "archive", "rename", "edit"}),
}

# gh api 의 mutating method.
_HTTP_MUTATION_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# gh api 의 field/input flag — 존재 시 method 미지정이면 POST 기본 (codex P1).
_GH_API_FIELD_FLAGS = frozenset({"-f", "-F", "--field", "--raw-field", "--input"})

# 서브커맨드 *앞* 에 올 수 있는 값-소비 global flag (codex P2) — 값 토큰을 noun 으로 오인 방지.
_GIT_VALUE_FLAGS = frozenset({
    "-C", "-c", "--git-dir", "--work-tree", "--namespace",
    "--exec-path", "--super-prefix", "--config-env",
})
_GH_VALUE_FLAGS = frozenset({"-R", "--repo"})

# 명령 래퍼 / 쉘 키워드 — segment 선두에 와서 실제 명령어를 가리는 흔한 형태 (codex P2).
# 이들을 벗겨낸 *뒤* 의 첫 토큰을 실제 명령으로 본다.
_CMD_WRAPPERS = frozenset({
    "sudo", "doas", "env", "command", "builtin", "exec", "nice", "nohup",
    "time", "stdbuf", "setsid", "ionice", "then", "else", "elif", "do",
})
_SHELL_KEYWORDS = frozenset({
    "if", "fi", "done", "while", "until", "for", "case", "esac", "!",
})
_SHELL_COMMANDS = frozenset({"bash", "sh", "zsh"})
_MUTATION_RECURSION_LIMIT = 3

# main-owned dcness helper 서브커맨드 — sub-agent 금지.
# run 시작/종료/경계/checkpoint + peer claim board / merge lock 은 메인/훅 전담이고
# 어떤 sub-agent 도 호출하지 않는다(전수 grep 확인). 따라서 차단해도 회귀 0.
#
# ⚠️ 의도적 제외 — serial build-worker(sub-agent)가 정상적으로 호출하는 것들은 넣지 않는다:
#   - `begin-step`/`end-step`: hybrid-A build-worker 가 phase(test/impl/validate)마다 직접
#     호출 (loop-procedure.md). 막으면 기존 직렬 conveyor 가 깨진다.
#   이들은 agent_boundary 가 parallel-worker 와 serial-build-worker 를 구별할 신호가 없어
#   구조 차단이 불가능 → 병렬 worker 에 대해서는 prompt 경계(정책 §5 + agent 지침)로 닫는다.
# 단 `prev-tasks-reset` 은 **메인 전담 + 파괴적**(메인 repo 의 .prev-tasks.md FIFO 삭제)이고
# 어떤 sub-agent 도 호출 안 하므로 차단한다 — 병렬 worker 가 leader 의 handoff 컨텍스트를
# 지우지 못하게 (#636 F16).
# read-only (run-dir/run-status/is-active/status/routing/wave-plan/wave-status/
# mockup-node-check) 는 통과.
# 단 `wave-plan --register` 는 claim board 를 mutate 하므로 차단한다.
# `pr-create.sh` / `pr-finalize.sh` 같은 main-owned wrapper 도 command position 에서 차단한다.
_HELPER_LEADER_SUBCOMMANDS = frozenset({
    "begin-run", "end-run", "next-task", "post-task-begin",
    "finalize-run", "ledger-event", "init-session", "prev-tasks-reset",
    "wave-claim", "wave-heartbeat", "wave-release", "wave-reclaim",
    "merge-lock",
})
# 호출 형태 식별 — script basename / `python -m` 모듈명.
_HELPER_SCRIPT_NAMES = frozenset({"dcness-helper"})
_HELPER_MODULE_NAMES = frozenset({"harness.session_state"})
_MAIN_OWNED_SCRIPT_NAMES = frozenset({"pr-finalize.sh", "pr-create.sh"})

# GitHub MCP — read-only prefix (통과) / mutation verb prefix (차단).
_MCP_GH_READ_PREFIXES = ("get_", "list_", "search_")
_MCP_GH_MUTATION_PREFIXES = (
    "create_", "update_", "delete_", "merge_", "push_", "add_",
    "fork_", "remove_", "edit_", "close_", "request_", "submit_", "dismiss_",
)


def _segment_tokens(segment: str) -> list[str]:
    """한 shell segment 를 따옴표-인지 토큰화 + 선행 `KEY=VAL` env 프리픽스 제거.

    따옴표는 벗겨 *내용* 을 토큰으로 보존 (`git 'push'` → `push`) — codex P2 round10.
    """
    toks = _tokenize_quote_aware(segment)
    i = 0
    while i < len(toks) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[i]):
        i += 1  # env 할당 프리픽스 (FOO=bar cmd ...) skip
    return toks[i:]


def _command_basename(token: str) -> str:
    """실행 파일 토큰을 명령명으로 정규화 (`/usr/bin/git` -> `git`)."""
    return Path(token).name


def _peel_wrappers(toks: list[str]) -> list[str]:
    """선두 명령 래퍼/쉘 키워드를 벗겨 실제 명령 토큰 list 반환 (codex P2).

    `sudo git push` / `env X=y gh issue create` / `then git push` / `(git push)` 처럼
    실제 git/gh 가 래퍼 뒤에 숨는 흔한 형태 대응. `env` 는 뒤따르는 `VAR=val` 인자도 skip.

    한계: nested shell (`bash -c "..."`, `eval`), command substitution (`$(...)`),
    문자열 조립 등은 본 휴리스틱으로 잡지 못한다 — 본 guard 는 *보안 경계* 가 아니라
    실수 방지용 best-effort denylist (sub-agent 는 Bash 가 있어 우회는 원천적으로 가능).
    """
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        cmd_name = _command_basename(t)
        # 선두의 래퍼/키워드/옵션/`VAR=val` 은 모두 건너뛴다 (codex P2 round5):
        #   `sudo -E git push` / `env -i GH_TOKEN=x gh pr create` / `command -- gh pr create`.
        if (
            cmd_name in _CMD_WRAPPERS
            or t in _SHELL_KEYWORDS
            or t.startswith("-")
            or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t)
        ):
            i += 1
            continue
        return toks[i:]
    return []


def _positional_args(toks: list[str], value_flags: frozenset) -> list[str]:
    """option 토큰을 건너뛰고 positional (noun/verb) 만 추출.

    값-분리형 global flag (예 `git -C <dir>`, `gh -R <owner/repo>`) 의 *값* 을
    positional 로 오인하지 않도록 value_flags 의 다음 토큰을 함께 skip (codex P2).
    """
    out: list[str] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        if t.startswith("-"):
            base = t.split("=", 1)[0]
            if base in value_flags and "=" not in t:
                i += 2  # `-C dir` 분리형 — 값 토큰도 skip
            else:
                i += 1
        else:
            out.append(t)
            i += 1
    return out


def _nested_shell_payload(toks: list[str]) -> Optional[tuple[str, str]]:
    """`bash -c ...` / `eval ...` 의 실행 payload 추출 (best-effort)."""
    if not toks:
        return None
    cmd = _command_basename(toks[0])
    if cmd in _SHELL_COMMANDS:
        for idx, tok in enumerate(toks[1:], start=1):
            # POSIX shell 계열에서 `-c` 또는 `-lc` 처럼 묶인 short option 뒤 토큰은 실행 문자열.
            if tok == "-c" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]):
                if idx + 1 < len(toks):
                    return (f"{cmd} -c", toks[idx + 1])
                return None
        return None
    if cmd == "eval" and len(toks) > 1:
        return ("eval", " ".join(toks[1:]))
    return None


def _gh_api_mutation(toks: list[str]) -> Optional[str]:
    """`gh api` segment 가 mutation 인지 — block reason / None.

    explicit `-X/--method <mutating>` → 차단. 명시적 GET → 통과.
    method 미지정 + field/input flag(`-f`/`-F`/`--field`/`--raw-field`/`--input`) → POST 기본 → 차단.
    """
    explicit_method: Optional[str] = None
    has_field = False
    for j, t in enumerate(toks):
        if t in ("-X", "--method") and j + 1 < len(toks):
            explicit_method = toks[j + 1].upper()          # `-X POST` / `--method POST`
        elif t.startswith("--method="):
            explicit_method = t.split("=", 1)[1].upper()    # `--method=POST`
        elif t.startswith("-X") and len(t) > 2:
            # `-XPOST` (붙임) / `-X=POST` (codex P2 round5)
            explicit_method = t[2:].lstrip("=").upper()
        elif (
            t in _GH_API_FIELD_FLAGS
            or t.split("=", 1)[0] in _GH_API_FIELD_FLAGS
            or (len(t) > 2 and t[:2] in ("-f", "-F"))  # `-Ftitle=x` / `-fbody=x` 붙임 (round7)
        ):
            has_field = True
    if explicit_method in _HTTP_MUTATION_METHODS:
        return f"gh api {explicit_method} 차단 — 외부 상태 변경은 메인 영역 (git-spec 절차)."
    if explicit_method == "GET":
        return None  # 명시적 GET — field 있어도 GET
    if has_field:
        return "gh api field flag (method 미지정 = POST 기본) 차단 — 외부 상태 변경은 메인 영역."
    return None


def _helper_leader_mutation(toks: list[str]) -> Optional[str]:
    """leader-owned dcness helper 서브커맨드 호출인지 — block reason / None (#636).

    식별 형태(셋 다) — helper 가 **실제 실행 명령 위치(command position)** 일 때만:
      - `<...>/dcness-helper <subcommand>`          (wrapper 직접 — toks[0] basename)
      - `bash <...>/dcness-helper <subcommand>`      (shell 의 첫 positional = 스크립트)
      - `python -m harness.session_state <subcommand>` (`-m` 모듈 직접)

    그 뒤 *첫 positional* 토큰이 main-owned 서브커맨드면 차단. read-only
    (run-dir/run-status/.../wave-plan/wave-status)는 deny 목록에 없어 통과.

    data 위치 helper 토큰(`echo dcness-helper end-run`)은 명령이 아니므로 통과
    (#636 codex F9 — false-positive 제거). `bash -c "..."` 의 payload 는 호출부
    `_check_bash_mutation` 의 nested 재귀가 따로 처리한다.

    한계(의도적): `"$HELPER" end-run` 처럼 변수 indirection 은 미탐 — 본 guard 는
    보안 경계가 아니라 best-effort denylist (check_bash_mutation 한계와 동일).
    """
    if not toks:
        return None
    cmd0 = _command_basename(toks[0])
    sub_start: Optional[int] = None
    if cmd0 in _HELPER_SCRIPT_NAMES:
        sub_start = 1  # <helper> <sub>
    elif cmd0 in _SHELL_COMMANDS:
        # `bash <helper> <sub>` — 첫 positional(스크립트)이 helper 인 경우만.
        for i in range(1, len(toks)):
            if toks[i].startswith("-"):
                continue
            if _command_basename(toks[i]) in _HELPER_SCRIPT_NAMES:
                sub_start = i + 1
            break  # 첫 positional 만 본다 (그게 스크립트)
    elif cmd0.startswith("python"):
        # `python -m harness.session_state <sub>`
        for i in range(1, len(toks) - 1):
            if toks[i] == "-m" and toks[i + 1] in _HELPER_MODULE_NAMES:
                sub_start = i + 2
                break
    if sub_start is None:
        return None
    remaining = toks[sub_start:]
    for t in remaining:
        if t.startswith("-"):
            continue  # 옵션/플래그 skip
        if t == "wave-plan" and "--register" in remaining:
            return (
                "dcness-helper wave-plan --register 차단 — peer claim board 등록은 "
                "메인 영역."
            )
        if t in _HELPER_LEADER_SUBCOMMANDS:
            return (
                f"dcness-helper {t} 차단 — run 시작/종료/경계/checkpoint 및 "
                f"peer claim/merge lock 은 메인 영역."
            )
        return None  # 첫 positional 이 main-owned 아님 (read-only 등) → 통과
    return None


def _main_owned_script_mutation(toks: list[str]) -> Optional[str]:
    """Main-owned wrapper scripts invoked from command position."""
    if not toks:
        return None
    cmd0 = _command_basename(toks[0])
    if cmd0 in _MAIN_OWNED_SCRIPT_NAMES:
        return f"{cmd0} 차단 — PR 생성/머지는 메인 영역."
    if cmd0 in _SHELL_COMMANDS:
        for i in range(1, len(toks)):
            if toks[i].startswith("-"):
                continue
            script = _command_basename(toks[i])
            if script in _MAIN_OWNED_SCRIPT_NAMES:
                return f"{script} 차단 — PR 생성/머지는 메인 영역."
            break
    return None


def _check_bash_mutation(command: str, *, depth: int = 0) -> Optional[str]:
    if depth > _MUTATION_RECURSION_LIMIT:
        return None
    if not command:
        return None
    command = _strip_heredocs(command)  # heredoc 데이터 안 git/gh 텍스트 오인 방지 (codex P2)
    for segment in _split_segments_quote_aware(command):  # 따옴표-인지 분리 (codex P2 round10)
        toks = _peel_wrappers(_segment_tokens(segment))  # sudo/env/subshell/키워드 래퍼 제거
        if not toks:
            continue
        nested = _nested_shell_payload(toks)
        if nested:
            nested_source, payload = nested
            reason = _check_bash_mutation(payload, depth=depth + 1)
            if reason:
                return f"{nested_source} nested command 차단 — {reason}"
            continue
        # leader-owned dcness helper 서브커맨드 (병렬 wave worker 금지 — #636).
        helper_reason = _helper_leader_mutation(toks)
        if helper_reason:
            return helper_reason
        script_reason = _main_owned_script_mutation(toks)
        if script_reason:
            return script_reason
        cmd = _command_basename(toks[0])
        if cmd == "git":
            pos = _positional_args(toks[1:], _GIT_VALUE_FLAGS)
            if pos and pos[0] == "push":
                return "git push 차단 — push 는 메인 영역 (git-spec 절차). sub-agent 는 src/문서 변경만."
            continue
        if cmd != "gh":
            continue
        pos = _positional_args(toks[1:], _GH_VALUE_FLAGS)
        if not pos:
            continue
        noun = pos[0]
        # `gh api` — mutating method / field flag 차단.
        if noun == "api":
            reason = _gh_api_mutation(toks)
            if reason:
                return reason
            continue
        # `gh <noun> <verb>`
        verbs = _GH_MUTATION.get(noun)
        if verbs and len(pos) >= 2 and pos[1] in verbs:
            return (
                f"gh {noun} {pos[1]} 차단 — 외부 상태 변경은 메인 영역 "
                f"(git-spec 이슈/PR 절차). read-only (view/list) 는 허용."
            )
    return None


def check_bash_mutation(command: str) -> Optional[str]:
    """Bash command 안의 외부 상태 변경 차단 — block reason str / None=allow.

    차단: `git push`, `gh pr (create|merge|...)`, `gh issue (create|edit|close|comment|...)`,
          `gh api` (mutating method / field flag), main-owned `dcness-helper`
          서브커맨드 (begin-run, end-run, next-task, post-task-begin, finalize-run, ledger-event,
          init-session/prev-tasks-reset/wave-claim/merge-lock 등), main-owned wrapper
          scripts (`pr-create.sh` / `pr-finalize.sh`).
    통과: read-only (`gh pr view`, `gh issue list`, `gh api` GET, `dcness-helper run-dir`,
          `dcness-helper wave-plan`), `git commit`(transport), serial build-worker 가 쓰는
          `begin-step`/`end-step`(회귀 방지), 그 외 모든 명령.
    절대 실행 경로(`/usr/bin/git`, `/opt/homebrew/bin/gh`)도 명령명으로 정규화해 식별한다.
    global flag (`git -C ...`, `gh -R ...`) 가 앞에 와도 noun/verb 를 정확히 식별 (codex P2).
    흔한 래퍼(`sudo`/`env`/subshell/쉘 키워드)도 벗겨 식별 (codex P2).
    단순 nested shell (`bash/sh/zsh -c "..."`) 과 `eval "..."` payload 는 재귀 검사한다 (#601).

    ⚠️ 한계 (의도적 — 본 guard 는 *보안 경계* 가 아니라 실수 방지용 best-effort denylist):
      - command substitution (`$(...)`), backtick, 문자열 조립 우회 가능.
      - 값-소비 래퍼 옵션 뒤 명령 (`sudo -u root git push`, `nice -n 10 git push`) 은 미탐 —
        같은 short flag 가 래퍼마다 값 유무가 달라(`-n`: nice=값 / sudo=bare) 정확한 arity
        판정이 충돌하기 때문. bare 옵션(`sudo -E`, `command --`, `env -i`)까지는 식별.
      sub-agent 는 Bash 도구를 가지므로 완전 차단은 원천 불가. 실제 경계는 "외부 상태 변경은
      메인 영역" 시퀀스 규약 + 흔한 직접 호출 차단의 조합이다. 추가 강화는 별도 follow-up 영역.
    """
    return _check_bash_mutation(command)


def check_github_mcp_mutation(tool_name: str) -> Optional[str]:
    """GitHub MCP tool 외부 상태 변경 차단 — block reason str / None=allow.

    read (`get_*`, `list_*`, `search_*`) = 통과. mutation verb prefix = 차단.
    보수적 — 알려진 mutation prefix 만 차단, 그 외 unknown 은 통과 (false positive 회피).

    🔴 GitHub *issue* mutation (`create_issue`/`update_issue`/`add_issue_comment` 등 op 에
    'issue' 포함) 은 **예외 — 통과** (codex review P1). designer 등 issue 도구를 가진 agent 는
    frontmatter `tools:` 로 이슈 등록·추적 코멘트를 수행하도록 설계됐고 (`agents/designer.md`),
    CC 가 MCP 도구를 per-agent `tools:` 로 이미 gate 한다 (미부여 agent 는
    호출 자체 불가). 따라서 본 hook 이 issue mutation 을 막으면 *설계된 흐름만* 깨고
    실질 방어 이득은 없다. PR/repo mutation (`merge_pull_request`/`push_files`/
    `create_pull_request`/`create_or_update_file` 등) 은 어떤 agent 도 부여받지 않으므로 계속 차단.
    """
    prefix = "mcp__github__"
    if not tool_name.startswith(prefix):
        return None
    op = tool_name[len(prefix):]
    if op.startswith(_MCP_GH_READ_PREFIXES):
        return None
    if "issue" in op:
        return None  # issue mutation = per-agent tools gate 설계 권한 — 예외
    if op.startswith(_MCP_GH_MUTATION_PREFIXES):
        return (
            f"GitHub MCP 외부 상태 변경 차단: {tool_name} — 외부 상태 변경은 메인 영역 "
            f"(git-spec PR/repo 절차)."
        )
    return None
