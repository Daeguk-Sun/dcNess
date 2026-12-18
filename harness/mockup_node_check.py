"""Read-only checker for impl design-reference node ids (#989)."""
from __future__ import annotations

import glob
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable

__all__ = [
    "check_mockup_nodes",
    "collect_mockup_node_ids",
    "extract_design_reference_node_ids",
    "extract_design_reference_screens",
    "is_confirmed_mockup_html",
]

_NODE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_DESIGN_REF_HEADER_RE = re.compile(r"^##\s+디자인\s+참조\s*$")
_SECTION_HEADER_RE = re.compile(r"^##\s+")
_BACKTICK_RE = re.compile(r"`([^`]+)`")
_DENY_LITERALS = {
    "data-node-id",
    "design",
    "docs",
    "node-id",
    "optional",
    "required",
}


class _NodeIdParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.node_ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name.lower() == "data-node-id" and value:
                self.node_ids.add(value.strip())


def is_confirmed_mockup_html(path: Path) -> bool:
    """Return whether ``path`` is a confirmed screen mockup HTML file."""
    parts = set(path.parts)
    return (
        path.suffix.lower() == ".html"
        and path.name not in {"canvas.html", "index.html", "prototype.html", "screen-states.html"}
        and not path.name.startswith("_")
        and "boards" not in parts
        and "drafts" not in parts
        and "_lib" not in parts
    )


def _resolve_mockup_files(mockup_dir: str | Path) -> list[Path]:
    root = Path(mockup_dir)
    if root.is_file():
        return [root] if is_confirmed_mockup_html(root) else []
    if not root.is_dir():
        return []
    screens = root / "screens"
    screen_files = [
        path
        for path in sorted(screens.glob("*.html"))
        if path.is_file() and is_confirmed_mockup_html(path)
    ] if screens.is_dir() else []
    if screen_files:
        return screen_files
    return [
        path
        for path in sorted(root.glob("*.html"))
        if path.is_file() and is_confirmed_mockup_html(path)
    ]


def collect_mockup_node_ids(mockup_dir: str | Path) -> tuple[set[str], list[Path]]:
    """Collect data-node-id values from confirmed mockup HTML files."""
    node_ids: set[str] = set()
    files = _resolve_mockup_files(mockup_dir)
    for path in files:
        parser = _NodeIdParser()
        parser.feed(path.read_text(encoding="utf-8"))
        node_ids.update(parser.node_ids)
    return node_ids, files


def _resolve_impl_files(raw_paths: Iterable[str]) -> tuple[list[Path], list[dict]]:
    files: list[Path] = []
    input_errors: list[dict] = []
    seen: set[Path] = set()
    for raw in raw_paths:
        matches = glob.glob(raw, recursive=True) or [raw]
        raw_found = False
        for match in matches:
            path = Path(match)
            candidates: Iterable[Path]
            if path.is_dir():
                candidates = sorted(path.rglob("*.md"))
            elif path.is_file() and path.suffix.lower() == ".md":
                candidates = [path]
            else:
                candidates = []
            for candidate in candidates:
                raw_found = True
                resolved = candidate.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                files.append(candidate)
        if not raw_found:
            input_errors.append({"path": raw, "reason": "not_found_or_no_markdown"})
    return files, input_errors


def _design_reference_section(text: str) -> str:
    in_section = False
    lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if _DESIGN_REF_HEADER_RE.match(stripped):
            in_section = True
            continue
        if in_section and _SECTION_HEADER_RE.match(stripped):
            break
        if in_section:
            lines.append(line)
    return "\n".join(lines)


def _clean_node_id_candidate(raw: str) -> str | None:
    candidate = raw.strip().strip("`'\"“”‘’,:;")
    if not candidate:
        return None
    if any(token in candidate for token in ("<", ">", "{", "}", "/", "\\")):
        return None
    if any(ch.isspace() for ch in candidate):
        return None
    lowered = candidate.lower()
    if lowered in _DENY_LITERALS or lowered.endswith((".html", ".md")):
        return None
    if not _NODE_ID_RE.match(candidate):
        return None
    return candidate


_ARROWS = ("→", "->", "=>")
_ATTR_RE = re.compile(r"data-node-id\s*=\s*[\"']([^\"']+)[\"']")


def _arrow_left(line: str) -> str:
    for sep in _ARROWS:
        if sep in line:
            return line.split(sep, 1)[0]
    return line


def _strip_list_marker(text: str) -> str:
    text = re.sub(r"^\s*[-*]\s*", "", text).strip()
    return re.sub(r"^\d+\.\s*", "", text).strip()


def _line_candidates(
    line: str, *, labeled: bool, in_mapping: bool, prefixes: tuple[str, ...] | None
) -> list[str | None]:
    """Node-id candidates on the left side of a mapping line.

    A line carrying the ``data-node-id`` label and a direct list item under such
    a label header are mappings. Any other arrow line counts only when its left
    side starts with a screen id (``<screen-id>.<node>``), so state descriptions
    such as ```idle` → `loading``` or ``Result.Idle → Result.Loading`` are not
    read as node ids. Without known screens, a dotted left side counts.
    """
    left = _arrow_left(line)
    out: list[str | None] = [_clean_node_id_candidate(m.group(1)) for m in _ATTR_RE.finditer(left)]
    if labeled:
        ticked = [_clean_node_id_candidate(m.group(1)) for m in _BACKTICK_RE.finditer(left)]
        out.extend(ticked)
        if not any(ticked) and not out and ":" in left:
            out.append(_clean_node_id_candidate(left.rsplit(":", 1)[-1]))
    elif left != line:
        candidate = _clean_node_id_candidate(_strip_list_marker(left))
        if candidate and (
            in_mapping
            or (prefixes is None and "." in candidate)
            or (prefixes is not None and candidate.startswith(prefixes))
        ):
            out.append(candidate)
    return out


def extract_design_reference_node_ids(
    text: str, screen_ids: Iterable[str] | None = None
) -> list[str]:
    """Extract cited node ids from an impl document's ``## 디자인 참조`` section.

    ``screen_ids`` are the screen ids (file stems) a loose arrow line may start with.
    """
    section = _design_reference_section(text)
    prefixes = None if screen_ids is None else tuple(f"{sid}." for sid in screen_ids)
    out: list[str] = []
    seen: set[str] = set()
    header_indent: int | None = None
    child_indent: int | None = None
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        indent = len(line) - len(line.lstrip())
        if header_indent is not None and indent <= header_indent:
            header_indent = child_indent = None
        labeled = "data-node-id" in line
        if labeled and stripped.endswith(":"):
            # ``- 핵심 `data-node-id` → 구현 컴포넌트/상태:`` opens a mapping list.
            header_indent, child_indent = indent, None
            continue
        if header_indent is not None and child_indent is None:
            child_indent = indent
        # Only direct items of the mapping list are mappings; deeper lines describe them.
        in_mapping = header_indent is not None and indent == child_indent
        for candidate in _line_candidates(
            line, labeled=labeled, in_mapping=in_mapping, prefixes=prefixes
        ):
            if candidate and candidate not in seen:
                seen.add(candidate)
                out.append(candidate)
    return out


_HTML_PATH_RE = re.compile(r"[\w./-]+\.html\b")


def extract_design_reference_screens(text: str) -> list[str]:
    """Confirmed mockup paths cited in the ``## 디자인 참조`` section.

    Paths are read as plain text, inline code or markdown links; a ``#only=``
    fragment is dropped.
    """
    out: list[str] = []
    for match in _HTML_PATH_RE.finditer(_design_reference_section(text)):
        token = match.group(0)
        if is_confirmed_mockup_html(Path(token)) and token not in out:
            out.append(token)
    return out


def _resolve_cited_screen(token: str, mockup_files: list[Path]) -> Path | None:
    # Match by path suffix so --mockup-dir may name either the design-variants
    # root or its screens/ directory.
    tail = token.split("design-variants/", 1)[1] if "design-variants/" in token else token
    tail = "/" + tail.lstrip("./")
    matches = [path for path in mockup_files if path.resolve().as_posix().endswith(tail)]
    return matches[0] if len(matches) == 1 else None


def check_mockup_nodes(raw_paths: Iterable[str], *, mockup_dir: str | Path) -> dict:
    """Check cited impl design-reference node ids against confirmed mockup files.

    When the design reference cites confirmed screen files, ids are checked
    only against those screens; otherwise against every confirmed mockup.
    """
    mockup_files = _resolve_mockup_files(mockup_dir)
    screen_ids = {path: collect_mockup_node_ids(path)[0] for path in mockup_files}
    available_ids = set().union(*screen_ids.values())
    files_payload: list[dict] = []
    all_missing: set[str] = set()
    all_cited: set[str] = set()
    all_missing_screens: set[str] = set()
    impl_files, input_errors = _resolve_impl_files(raw_paths)
    for impl_path in impl_files:
        text = impl_path.read_text(encoding="utf-8")
        screens = extract_design_reference_screens(text)
        scope = available_ids
        screen_files: list[Path] = []
        missing_screens: list[str] = []
        if screens:
            scope = set()
            for token in screens:
                resolved = _resolve_cited_screen(token, mockup_files)
                if resolved is None:
                    missing_screens.append(token)
                else:
                    screen_files.append(resolved)
                    scope |= screen_ids[resolved]
        # Read ids with every confirmed screen's prefix; only the existence check is scoped.
        cited = extract_design_reference_node_ids(
            text, [path.stem for path in mockup_files] + [Path(t).stem for t in missing_screens]
        )
        existing = sorted(node_id for node_id in cited if node_id in scope)
        missing = sorted(node_id for node_id in cited if node_id not in scope)
        all_cited.update(cited)
        all_missing.update(missing)
        all_missing_screens.update(missing_screens)
        files_payload.append(
            {
                "path": str(impl_path),
                "screen_files": [str(path) for path in screen_files],
                "missing_screen_files": missing_screens,
                "cited_node_ids": sorted(cited),
                "existing_node_ids": existing,
                "missing_node_ids": missing,
            }
        )
    return {
        "ok": not all_missing and not all_missing_screens and not input_errors,
        "mockup_dir": str(mockup_dir),
        "mockup_files": [str(path) for path in mockup_files],
        "input_errors": input_errors,
        "available_node_ids": sorted(available_ids),
        "cited_node_ids": sorted(all_cited),
        "missing_node_ids": sorted(all_missing),
        "missing_screen_files": sorted(all_missing_screens),
        "files": files_payload,
    }
