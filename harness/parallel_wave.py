"""parallel_wave — impl chain 의 opt-in 병렬 wave 계산.

정책 SSOT = `docs/plugin/parallel-policy.md` (독립 interactive peer sessions).
본 모듈은 병렬 후보 *판정 로직* 만 담는다. peer 등록/claim/merge lock 은
`harness.wave_board` / `harness.merge_lock` / `scripts/pr-finalize.sh` 영역이다.

담는 것:

- `parse_impl_task` — impl task frontmatter `depends_on` (3-state) +
  `## Scope > 수정 허용` 파일 경로 집합 파싱.
- `compute_waves` — depends_on DAG 위상 + Scope 파일집합 disjoint +
  `max_parallel_workers` cap → 병렬 wave 후보. 불명확(미상 / scope 자유서술 /
  force_serial)은 직렬 강등 (정책 §3.1 · §4).
3-state `depends_on` (정책 §3.1):

- `None`  = 미상(미작성 / placeholder 잔존) → 독립 확신 불가 → 직렬 강등.
- `()`    = 명시적 `[]` = 선행 없음 선언 → Scope 도 disjoint 면 병렬 후보.
- `(...)` = 그 선행 task 들에 의존.
"""
from __future__ import annotations

import glob as _globmod
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

__all__ = [
    "DEFAULT_MAX_PARALLEL_WORKERS",
    "ImplTask",
    "WaveStep",
    "WavePlan",
    "parse_impl_task",
    "compute_waves",
    "scopes_disjoint",
    "scope_path_matches",
    "normalize_scope_text",
    "normalize_scope_file",
    "normalize_scope_paths",
]

# 정책 §7 — 첫 버전 동시성 상한. 상향은 실측 후 별도 이슈.
DEFAULT_MAX_PARALLEL_WORKERS = 2

# 병렬 후보 wave 의 기본 사유.
_PARALLEL_REASON = "독립 — depends_on 선후 없음 + Scope 파일집합 disjoint"


# ── 데이터 모델 ──────────────────────────────────────────────


@dataclass(frozen=True)
class ImplTask:
    """impl task 한 개의 병렬 판정 입력 (정규화 결과)."""

    slug: str
    path: str
    # 3-state: None=미상 / ()=명시적 선행 없음 / (...)=목록
    depends_on: Optional[tuple[str, ...]]
    scope_paths: frozenset[str]
    scope_ambiguous: bool
    # frontmatter `parallel: serial|false` 또는 경로 safety backstop → 강제 직렬.
    force_serial: bool = False

    @property
    def serial_only(self) -> bool:
        """병렬 불가(직렬 강등) 조건 — 정책 §4 fallback."""
        return (
            self.depends_on is None
            or self.scope_ambiguous
            or not self.scope_paths
            or self.force_serial
        )

    @property
    def serial_reason(self) -> Optional[str]:
        """직렬 강등 사유 (병렬 불가일 때). 병렬 가능이면 None."""
        if self.force_serial:
            return "강제 직렬 (parallel: serial / 경로 safety backstop)"
        if self.depends_on is None:
            return "depends_on 미상(미작성)"
        if self.scope_ambiguous or not self.scope_paths:
            return "Scope 파일 경로 미정규화(자유서술/빈값)"
        return None

    @property
    def serial_cause(self) -> Optional[str]:
        """직렬 강등 사유의 기계 판독 코드 (#693). 병렬 가능이면 None.

        `serial_reason`(사람용 문장)과 동일 우선순위 — 같은 조건에서 동시에
        None/non-None. 소비측(dry preview)·검증측이 "형식 미정규화(교정 가능)"와
        "의도/의존(정상)"을 구분하는 입력이다.

        - `forced`             = parallel: serial / 경로 safety backstop → 의도적 직렬.
        - `unknown_deps`       = depends_on 미작성/placeholder → 작성 누락.
        - `scope_unnormalized` = `수정 허용` 자유서술/빈값 → 형식 미정규화(교정 가능).
        """
        if self.force_serial:
            return "forced"
        if self.depends_on is None:
            return "unknown_deps"
        if self.scope_ambiguous or not self.scope_paths:
            return "scope_unnormalized"
        return None


@dataclass(frozen=True)
class WaveStep:
    """실행 계획의 한 단계 — 병렬 wave(≥2) 또는 직렬 단일(1)."""

    index: int
    mode: str  # "parallel" | "serial"
    tasks: tuple[ImplTask, ...]
    reason: str
    # 기계 판독 사유 코드 (#693) — reason(사람용)과 짝. "parallel" / "scope_unnormalized"
    # / "unknown_deps" / "forced" / "high_risk" / "dep_unresolved" / "no_disjoint_pair".
    cause: str = "parallel"

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "mode": self.mode,
            "tasks": [t.slug for t in self.tasks],
            "reason": self.reason,
            "cause": self.cause,
        }


@dataclass(frozen=True)
class WavePlan:
    """compute_waves 결과 — 순서 있는 단계 목록."""

    steps: tuple[WaveStep, ...]
    max_parallel_workers: int

    @property
    def has_parallel(self) -> bool:
        return any(s.mode == "parallel" for s in self.steps)

    @property
    def parallel_steps(self) -> tuple[WaveStep, ...]:
        return tuple(s for s in self.steps if s.mode == "parallel")

    @property
    def serial_demotions(self) -> tuple[dict, ...]:
        """직렬 강등된 단계의 (slug, cause, reason) 목록 (#693).

        소비측 dry preview 가 "왜 직렬인지" 사용자에게 안내하는 입력. 병렬 step 은
        강등이 아니므로 제외. 직렬 step 은 단일 task 라 task 별 1행이다.
        """
        out: list[dict] = []
        for s in self.steps:
            if s.mode != "serial":
                continue
            for t in s.tasks:
                out.append({"slug": t.slug, "cause": s.cause, "reason": s.reason})
        return tuple(out)

    @property
    def format_unnormalized_slugs(self) -> tuple[str, ...]:
        """`수정 허용` 형식 미정규화로 직렬 강등된 task slug (#693).

        의존성·고위험 등 정상 직렬과 구분되는, *교정 가능한* 형식 결함만 모은다
        (전용 헤더 + bullet 당 순수 경로 1개로 고치면 병렬 후보가 될 수 있다).
        """
        return tuple(
            d["slug"]
            for d in self.serial_demotions
            if d["cause"] == "scope_unnormalized"
        )

    def to_dict(self) -> dict:
        return {
            "max_parallel_workers": self.max_parallel_workers,
            "has_parallel": self.has_parallel,
            "steps": [s.to_dict() for s in self.steps],
            "serial_demotions": list(self.serial_demotions),
            "format_unnormalized_slugs": list(self.format_unnormalized_slugs),
        }


# ── 파싱 ────────────────────────────────────────────────────


def _strip_inline_comment(value: str) -> str:
    """frontmatter 값에서 `#` 주석 제거. slug/경로는 `#` 미포함이라 안전."""
    idx = value.find("#")
    return value if idx < 0 else value[:idx]


def _extract_frontmatter_lines(text: str) -> list[str]:
    """첫 `---` … `---` 블록 안 줄 목록. 부재 시 빈 목록."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    out: list[str] = []
    for line in lines[1:]:
        if line.strip() == "---":
            return out
        out.append(line)
    return []  # 닫는 --- 없음 → frontmatter 아님


def _finalize_dep_items(items: Iterable[str]) -> Optional[tuple[str, ...]]:
    """파싱한 depends_on 원소들을 정리. placeholder 잔존 시 미상(None).

    block 리스트 원소의 inline 주석(`- 01-a  # produces X`)도 제거한다 — slug 는
    `#` 를 포함하지 않으므로 안전. 안 떼면 주석이 slug 에 섞여 `_deps_satisfied`
    가 선행 task 와 매칭 못 해 의존 task 를 같은 wave 로 잘못 올린다.
    """
    cleaned: list[str] = []
    for raw in items:
        it = _strip_inline_comment(raw).strip().strip("'\"").strip("`").strip()
        if not it:
            continue
        # placeholder 미충전 (`<NN-slug>`, `...`) → 미상으로 강등 (오판 방지).
        if "<" in it or ">" in it or it == "...":
            return None
        cleaned.append(it)
    if not cleaned:
        return None
    return tuple(cleaned)


def _parse_depends_on(fm_lines: list[str]) -> Optional[tuple[str, ...]]:
    """3-state depends_on 파싱 (정책 §3.1).

    반환: None(미상) / ()(명시적 선행 없음) / (slug, ...)(목록).
    """
    idx = None
    for i, line in enumerate(fm_lines):
        if re.match(r"^depends_on\s*:", line):
            idx = i
            break
    if idx is None:
        return None  # 키 부재 → 미상

    value = _strip_inline_comment(fm_lines[idx].split(":", 1)[1]).strip()

    if value == "":
        # same-line 값 없음 → 블록 리스트(`  - x`) 탐색.
        items: list[str] = []
        for j in range(idx + 1, len(fm_lines)):
            stripped = fm_lines[j].strip()
            m = re.match(r"^\s+-\s+(.+)$", fm_lines[j])
            if m:
                items.append(m.group(1))
            elif stripped == "" or stripped.startswith("#"):
                continue  # 빈 줄·standalone 주석 → block 중간이라도 종료 X (#636 codex F6)
            else:
                break  # 다음 key → 블록 종료
        if not items:
            return None  # 값도 블록도 없음 → 미상
        return _finalize_dep_items(items)

    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if inner == "":
            return ()  # 명시적 [] → 선행 없음(독립 후보)
        return _finalize_dep_items(inner.split(","))

    # 스칼라/기타 malformed → 안전하게 미상.
    return None


def _parse_parallel_marker(fm_lines: list[str]) -> bool:
    """frontmatter `parallel:` 가 serial/false/no 면 강제 직렬."""
    for line in fm_lines:
        m = re.match(r"^parallel\s*:\s*(.+)$", line)
        if m:
            val = _strip_inline_comment(m.group(1)).strip().strip("'\"").lower()
            return val in {"serial", "false", "no", "off"}
    return False


# 정책 §4 — 경로만으로 명백히 고위험인 패턴 (DB 마이그레이션 / 비밀·자격증명).
# 보수적·고정밀 safety net. 도메인 invariant·auth 로직 등 *의미* 기반 고위험은
# 경로로 신뢰성 있게 못 잡으므로 메인 dry-preview 판정(compute_waves high_risk_slugs)이
# 진본이고, 본 패턴은 메인이 놓쳐도 걸리는 backstop 이다.
_INHERENT_HIGH_RISK_RE = re.compile(
    r"(^|/)migrations?(/|$)"
    r"|(^|/)alembic(/|$)"
    # `.env` 계열 — `.env`, `.env.local`, `.env*`(glob), `.env-prod` 등. 뒤가
    # `. / * -` 또는 끝일 때만 → `.environment` 같은 무관 경로 오탐 방지 (#636 F15).
    r"|(^|/)\.env([./*\-]|$)"
    r"|(^|/)secrets?([./*\-]|$)"
    r"|(^|/)credentials?([./*\-]|$)"
)


def _scope_inherent_high_risk(scope_paths: Iterable[str]) -> bool:
    return any(_INHERENT_HIGH_RISK_RE.search(p) for p in scope_paths)


def _is_path_like(token: str) -> bool:
    """Single relative path, including extensionless files and route segments."""
    parts = token.removesuffix("/").split("/")
    return bool(re.match(r"[\w.$+@(*\[]", token)) and all(
        part not in {".", "..", "..."}
        and re.fullmatch(r"[\w.$+@*\[\]-]+|\([\w.-]+\)", part)
        for part in parts
    )


def _normalize_path(token: str) -> str:
    """경로 정규화 — 선행 `./` 제거, 그 외 보존."""
    t = token.strip()
    while t.startswith("./"):
        t = t[2:]
    return t


def _scope_bullet_path(line: str, *, allow_note: bool = True) -> Optional[str]:
    """Only an explicit path, optionally followed by one explanatory note."""
    if not line.startswith("-"):
        return None
    match = re.fullmatch(
        r"(`[^`]+`|[^\s`#]+)(?:\s+\(([^()]+)\))?\s*(?:#.*)?", line[1:].strip()
    )
    if not match:
        return None
    path, note = match.groups()
    raw = path.strip("`")
    token = _normalize_path(raw)
    if not _is_path_like(token) or raw.startswith("*"):
        return None
    # A second path may be an alternative or an exclusion. Never drop it.
    if note:
        # A numeric version is not a filename; keep tokens like name.001 intact.
        words = re.sub(r"(?<![\w.])[vV]?\d+(?:\.\d+)+", "", note)
        # A reference below the granted directory must never be discarded
        # as prose. Only isolated word pairs can be ordinary Korean text.
        if token.endswith("/") and token in note:
            return None
        words = re.sub(r"(?<![\w/])[가-힣]+/[가-힣]+(?![\w/])", "", words)
        if not allow_note or re.search(r"[`\\*/]|\.[\w-]+", words):
            return None
        # The scope format cannot express exceptions. Never normalize a
        # restriction into an unrestricted directory or glob.
        broad = token.endswith("/") or "*" in token
        if broad and re.fullmatch(r".+\s+제외|(?:except|excluding|without)\s+.+", note.strip(), re.I):
            return None
    # Scope must survive creation and deletion. Disambiguate extensionless
    # root files from bare prose by syntax alone, never by filesystem state.
    if not any(mark in path for mark in ("/", ".", "`")):
        return None
    return token


def _scope_rows(lines: list[str]) -> Iterable[tuple[int, Optional[str]]]:
    """Yield line indexes and entries; None marks a new scope heading."""
    in_scope = False
    for index, line in enumerate(lines):
        item = line.strip()
        if re.fullmatch(r"#{2,3}\s+수정\s*허용", item):
            in_scope = True
            yield index, None
        elif re.match(r"^#{2,6}\s", item):
            in_scope = False
        elif in_scope and item and not item.startswith((">", "#")):
            if not re.fullmatch(r"-{3,}", item):
                yield index, item


def _parse_scope(text: str, doc: Path, strict: bool) -> tuple[frozenset[str], bool]:
    """Planning falls back to serial. At launch, identify unreadable scope entries."""
    paths: set[str] = set()
    heading = 0
    ambiguous = False
    for index, item in _scope_rows(text.splitlines()):
        number = index + 1
        if item is None:
            if heading:
                if strict:
                    raise ValueError(f"{doc}:{number} 수정 허용 목록이 중복됐습니다.")
                return frozenset(), True
            heading = number
            continue
        path = _scope_bullet_path(item)
        if path:
            paths.add(path)
        elif strict:
            raise ValueError(
                f"{doc}:{number} 수정 허용 경로를 확인할 수 없습니다. "
                "한 줄에 경로 하나만 적고 경로로 오인할 수 있는 설명은 # 뒤에 적으세요."
            )
        else:
            ambiguous = True
    if strict and heading and not paths:
        raise ValueError(f"{doc}:{heading} 수정 허용 목록이 비어 있습니다.")
    return frozenset(paths), ambiguous or not paths


def _single_path_candidate(raw_bullet: str) -> Optional[str]:
    """Extract exactly one path-like token from a mechanically fixable bullet.

    Handles labels/bold/backticks/parenthetical descriptions such as:
    `**합성**: src/synth.py` or `src/synth.py (TTS)`.
    Bullets with zero or multiple path candidates stay unresolved.
    """
    # Only the design-time normalizer may remove a leading label. It must
    # never extract a path from arbitrary prose or rewrite the path itself.
    item = re.sub(r"^\s*(?:\*\*)?[\w -]+(?:\*\*:|:\*\*|:)\s+", "", raw_bullet, count=1)
    item = re.sub(r"^\s*\*\*([^*]+)\*\*(?=\s|$)", r"\1", item)
    return _scope_bullet_path("- " + item.strip())


def normalize_scope_text(text: str) -> tuple[str, list[dict]]:
    """Normalize mechanical `### 수정 허용` bullet format violations.

    Scope is intentionally narrow: labels, markdown bold/backticks, and short
    parenthetical descriptions are removed only when a bullet contains exactly
    one path-like candidate. Semantic ambiguity remains for validator review.
    """
    lines = text.splitlines()
    out = list(lines)
    changes: list[dict] = []
    for idx, stripped in _scope_rows(lines):
        if stripped is None or not stripped.startswith("-"):
            continue
        raw = lines[idx]
        if _scope_bullet_path(stripped, allow_note=False) is not None:
            continue
        candidate = _single_path_candidate(stripped[1:])
        if not candidate:
            continue
        indent = raw[: len(raw) - len(raw.lstrip())]
        if candidate.startswith("*"):
            candidate = "./" + candidate
        elif "/" not in candidate and "." not in candidate:
            candidate = f"`{candidate}`"
        replacement = f"{indent}- {candidate}"
        if replacement != raw:
            out[idx] = replacement
            changes.append(
                {"line": idx + 1, "before": raw.rstrip(), "after": replacement}
            )
    suffix = "\n" if text.endswith("\n") else ""
    return "\n".join(out) + suffix, changes


def normalize_scope_file(path: str | Path) -> dict:
    """Normalize one impl task file in place and return a small receipt."""
    p = Path(path)
    before = p.read_text(encoding="utf-8")
    after, changes = normalize_scope_text(before)
    changed = after != before
    if changed:
        p.write_text(after, encoding="utf-8")
    parsed = parse_impl_task(p)
    return {
        "path": str(p),
        "slug": p.stem,
        "changed": changed,
        "change_count": len(changes),
        "changes": changes,
        "unresolved": parsed.scope_ambiguous,
        "scope_paths": sorted(parsed.scope_paths),
    }


def normalize_scope_paths(raw_paths: list[str]) -> dict:
    """Normalize all impl task files resolved from CLI-style path arguments."""
    receipts = [normalize_scope_file(p) for p in _resolve_impl_paths(raw_paths)]
    return {
        "files": receipts,
        "changed_files": [r["path"] for r in receipts if r["changed"]],
        "changed_slugs": [r["slug"] for r in receipts if r["changed"]],
        "unresolved_slugs": [r["slug"] for r in receipts if r["unresolved"]],
    }


def parse_impl_task(path: str | Path, *, check_scope: bool = False) -> ImplTask:
    """impl task 파일을 ImplTask 로 파싱."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    fm_lines = _extract_frontmatter_lines(text)
    depends_on = _parse_depends_on(fm_lines)
    scope_paths, scope_ambiguous = _parse_scope(text, p, check_scope)
    force_serial = (
        _parse_parallel_marker(fm_lines)
        or _scope_inherent_high_risk(scope_paths)
    )
    return ImplTask(
        slug=p.stem,
        path=str(p),
        depends_on=depends_on,
        scope_paths=scope_paths,
        scope_ambiguous=scope_ambiguous,
        force_serial=force_serial,
    )


# ── Scope 충돌 판정 ──────────────────────────────────────────


def _has_glob(p: str) -> bool:
    return "*" in p or "?" in p or "[" in p


def _glob_to_regex(pattern: str, *, char_classes: bool = True) -> str:
    """glob → regex. `*` 는 path segment 안에서만(`/` 안 넘음), `**` 는 `/` 넘음."""
    out: list[str] = []
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                # globstar. `**/` 는 0개 이상 디렉토리 → `src/**/*.py` 가 `src/a.py`
                # (중간 디렉토리 0개)도 매치하도록 slash 를 optional 로 (#636 codex F8).
                if i + 2 < n and pattern[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                    continue
                out.append(".*")  # 끝의 ** → 나머지 전부
                i += 2
                continue
            out.append("[^/]*")  # * → segment-local (no /)
            i += 1
            continue
        if ch == "?":
            out.append("[^/]")
            i += 1
            continue
        if ch == "[" and char_classes:
            # char class `[abc]` / `[!abc]`(negation) — _has_glob 가 `[` 를 glob 으로
            # 인식하므로 리터럴로 두면 비일관. 닫는 `]` 까지 regex char class 로 옮긴다.
            j = i + 1
            if j < n and pattern[j] in "!^":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1  # 첫 `]` 는 class 안 리터럴
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:  # 닫는 `]` 없음 → 리터럴 `[`
                out.append(re.escape("["))
                i += 1
                continue
            inner = pattern[i + 1 : j]
            if inner[:1] == "!":
                inner = "^" + inner[1:]
            out.append("[" + inner + "]")
            i = j + 1
            continue
        out.append(re.escape(ch))
        i += 1
    return "".join(out)


def scope_path_matches(path: str, pattern: str, *, char_classes: bool = True) -> bool:
    """구체 path 가 glob pattern 에 full-match (segment-aware). glob 없으면 정확 비교.

    `fnmatch` 와 달리 `*` 가 `/` 를 넘지 않는다 — `src/*.py` 는 `src/a.py` 만 매치하고
    `src/sub/a.py` 는 매치하지 않는다.
    `?`(단일 비-/ 문자)·`[...]`(char class)도 segment-aware.
    """
    if not _has_glob(pattern):
        return path == pattern
    try:
        return re.fullmatch(_glob_to_regex(pattern, char_classes=char_classes), path) is not None
    except re.error:
        return path == pattern  # 깨진 패턴 → 리터럴 비교 (안전)


def _glob_dir_prefix(p: str) -> str:
    """glob pattern 의 첫 `*`/`?` 이전 정적 디렉토리 prefix (trailing `/` 포함)."""
    idx = len(p)
    for ch in ("*", "?"):
        j = p.find(ch)
        if j >= 0:
            idx = min(idx, j)
    head = p[:idx]
    slash = head.rfind("/")
    return head[: slash + 1] if slash >= 0 else ""


def _paths_overlap(a: str, b: str) -> bool:
    """두 경로가 충돌(동일/디렉토리 포함/segment-aware glob)하는가."""
    if a == b:
        return True
    if b.startswith(a.rstrip("/") + "/") or a.startswith(b.rstrip("/") + "/"):
        return True
    # Directory grants cover all descendants. Compare them as recursive
    # globs when the other side may contain a wildcard directory segment.
    if a.endswith("/"):
        a += "**"
    if b.endswith("/"):
        b += "**"
    a_glob = "*" in a or "?" in a
    b_glob = "*" in b or "?" in b
    if a_glob and not b_glob:
        return scope_path_matches(b, a, char_classes=False)
    if b_glob and not a_glob:
        return scope_path_matches(a, b, char_classes=False)
    if a_glob and b_glob:
        # glob-vs-glob: 정적 디렉토리 prefix 가 nested/equal 이면 보수적으로 충돌 가정.
        pa, pb = _glob_dir_prefix(a), _glob_dir_prefix(b)
        return pa == pb or pa.startswith(pb) or pb.startswith(pa)
    return False


def scopes_disjoint(a: Iterable[str], b: Iterable[str]) -> bool:
    """두 Scope 파일집합이 서로 충돌하지 않으면 True (병렬 가능)."""
    a = list(a)
    b = list(b)
    for pa in a:
        for pb in b:
            if _paths_overlap(pa, pb):
                return False
    return True


# ── wave 계산 ────────────────────────────────────────────────


def _deps_satisfied(task: ImplTask, done: set[str], in_batch: set[str]) -> bool:
    """task 의 batch 내 선행이 모두 done 인가 (batch 밖 선행은 머지됨으로 간주)."""
    if not task.depends_on:  # None(미상) 또는 ()(선행 없음)
        return True
    for dep in task.depends_on:
        if dep in in_batch and dep not in done:
            return False
    return True


def compute_waves(
    tasks: list[ImplTask],
    max_parallel_workers: int = DEFAULT_MAX_PARALLEL_WORKERS,
    high_risk_slugs: Iterable[str] = (),
) -> WavePlan:
    """impl task 목록(직렬 순서)을 병렬 wave 계획으로.

    정책 §3 판정식:
        같은 wave 병렬 가능 = depends_on 위상상 선후 없음 AND Scope 파일집합 disjoint
    불명확(미상 / scope 자유서술 / force_serial)은 직렬 강등 (§4).
    동시성 상한 = max_parallel_workers (§7).

    `high_risk_slugs` = 메인 dry-preview 가 고위험으로 판정한 slug 집합 (정책 §4
    "migration/destructive/security/도메인 invariant → 직렬"의 *진본 판정*). 의미 기반
    고위험은 경로로 신뢰성 있게 못 잡으므로 메인이 판정해 전달한다. parse_impl_task 의
    inherent 경로 패턴(migrations/secrets 등)은 메인이 놓쳐도 걸리는 backstop.
    """
    if max_parallel_workers < 1:
        max_parallel_workers = 1
    hr = frozenset(high_risk_slugs)

    def _is_serial(t: ImplTask) -> bool:
        return t.serial_only or t.slug in hr

    def _serial_reason(t: ImplTask) -> str:
        if t.slug in hr and not t.serial_only:
            return "고위험 task (dry-preview 판정) → 직렬"
        return t.serial_reason or "직렬"

    def _serial_cause(t: ImplTask) -> str:
        if t.slug in hr and not t.serial_only:
            return "high_risk"
        return t.serial_cause or "serial"

    in_batch = {t.slug for t in tasks}
    remaining = list(tasks)
    done: set[str] = set()
    steps: list[WaveStep] = []
    step_index = 0

    while remaining:
        frontier = [t for t in remaining if _deps_satisfied(t, done, in_batch)]
        if not frontier:
            # 순환/미해결 의존 → 안전하게 첫 항목 직렬.
            head = remaining[0]
            step_index += 1
            steps.append(
                WaveStep(
                    step_index,
                    "serial",
                    (head,),
                    "의존 미해결/순환 → 직렬",
                    cause="dep_unresolved",
                )
            )
            remaining.remove(head)
            done.add(head.slug)
            continue

        head = frontier[0]

        if _is_serial(head):
            step_index += 1
            steps.append(
                WaveStep(
                    step_index,
                    "serial",
                    (head,),
                    _serial_reason(head),
                    cause=_serial_cause(head),
                )
            )
            remaining.remove(head)
            done.add(head.slug)
            continue

        # head 는 병렬 후보 — **remaining(NN/task_index) 순서의 *연속* prefix** 로만 묶는다.
        # frontier(준비된 것만) 가 아니라 remaining 을 순회하는 이유: 사이에 *blocked*
        # (아직 미준비) task 가 있으면 그것도 barrier 여야 한다. frontier 만 보면 blocked
        # task 를 건너뛰고 뒤 독립 task 를 당겨 순서가 뒤집힌다 (#636 codex F13 — F10 의
        # 미준비-intervening 변종). join 불가(blocked / serial·고위험 / Scope 겹침 / cap)를
        # 만나면 멈춘다. 그래야 실행/머지 순서 = task_index 순서가 보존돼 3/3 PR 이 story 를
        # 마지막에 닫는 invariant 가 유지된다.
        head_idx = remaining.index(head)
        wave = [head]
        for cand in remaining[head_idx + 1:]:
            if len(wave) >= max_parallel_workers:
                break
            if not _deps_satisfied(cand, done, in_batch):
                break  # blocked intervening task → 순서 barrier
            if _is_serial(cand):
                break  # serial_only / 고위험 → 순서 barrier
            if all(scopes_disjoint(cand.scope_paths, w.scope_paths) for w in wave):
                wave.append(cand)
            else:
                break  # Scope 겹침 → 순서 barrier

        step_index += 1
        if len(wave) >= 2:
            steps.append(
                WaveStep(
                    step_index,
                    "parallel",
                    tuple(wave),
                    _PARALLEL_REASON,
                    cause="parallel",
                )
            )
            for t in wave:
                remaining.remove(t)
                done.add(t.slug)
        else:
            # 짝 없음 → head 단독 직렬. head 자체는 병렬 후보였으나 동시 가능한 짝이 없다
            # (의존 barrier / Scope 겹침 / cap). 형식 결함이 아니라 구조적 사유.
            steps.append(
                WaveStep(
                    step_index,
                    "serial",
                    (head,),
                    "동시 가능한 짝 없음 (Scope 중첩 등) → 직렬",
                    cause="no_disjoint_pair",
                )
            )
            remaining.remove(head)
            done.add(head.slug)

    return WavePlan(tuple(steps), max_parallel_workers)


# ── CLI 보조 (wave-plan 서브커맨드에서 호출) ──────────────────


def _resolve_impl_paths(raw_paths: list[str]) -> list[Path]:
    """경로 인자(파일/디렉토리/glob)를 impl 파일 목록으로 전개 + NN- 순 정렬."""
    found: list[Path] = []
    seen: set[str] = set()
    for raw in raw_paths:
        p = Path(raw)
        candidates: list[Path]
        if p.is_dir():
            candidates = sorted(p.glob("*.md"))
        elif any(ch in raw for ch in "*?["):
            # glob 모듈은 절대/상대 패턴을 모두 처리 (Path.glob 은 절대 패턴에
            # NotImplementedError — #636 codex F5). recursive `**` 도 지원.
            candidates = sorted(Path(m) for m in _globmod.glob(raw, recursive=True))
        elif p.exists():
            candidates = [p]
        else:
            candidates = []
        for c in candidates:
            key = str(c.resolve())
            if key not in seen:
                seen.add(key)
                found.append(c)
    return sorted(found, key=lambda x: x.name)


def _split_csv(value: Optional[str]) -> list[str]:
    if not value:
        return []
    return [x.strip() for x in value.split(",") if x.strip()]


def wave_plan_from_paths(
    raw_paths: list[str],
    max_parallel_workers: int = DEFAULT_MAX_PARALLEL_WORKERS,
    high_risk_slugs: Iterable[str] = (),
) -> WavePlan:
    paths = _resolve_impl_paths(raw_paths)
    tasks = [parse_impl_task(p) for p in paths]
    return compute_waves(tasks, max_parallel_workers, high_risk_slugs)


def main(argv: Optional[list[str]] = None) -> int:
    """`python -m harness.parallel_wave <paths...>` — wave plan JSON 출력."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="parallel_wave",
        description="impl task 들의 병렬 wave 계획 계산 (#636)",
    )
    parser.add_argument("paths", nargs="+", help="impl 파일 / 디렉토리 / glob")
    parser.add_argument(
        "--max-parallel",
        type=int,
        default=DEFAULT_MAX_PARALLEL_WORKERS,
        help=f"동시성 상한 (default {DEFAULT_MAX_PARALLEL_WORKERS})",
    )
    parser.add_argument(
        "--high-risk",
        default="",
        help="메인 dry-preview 가 고위험으로 판정한 task slug (콤마 구분) → 직렬 강제",
    )
    args = parser.parse_args(argv)
    plan = wave_plan_from_paths(
        args.paths, args.max_parallel, _split_csv(args.high_risk)
    )
    print(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
