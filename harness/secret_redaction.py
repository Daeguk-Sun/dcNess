"""headless 실행 로그와 보고에서 로컬 설정 파일의 비밀값을 지운다.

작업자가 `local.properties` 나 `.env` 를 출력하면 provider 로그에 값이 그대로 남는다. 이 모듈은
프로젝트의 커밋되지 않은 설정 파일에서 비밀값을 읽어, 저장된 로그와 보고의 같은 값을
`<redacted:항목 이름>` 으로 바꾼다. 설정 파일은 읽기만 한다.

지우는 것은 dcNess 가 저장한 파일뿐이다. 모델 제공자에게 이미 전송된 출력과 provider CLI 가
따로 저장하는 세션 기록은 대상이 아니다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any, Collection, Iterable, Optional, Sequence

Entry = tuple[str, str]

_CONFIG_NAME = re.compile(r"^\.env(?:rc|\..+)?$|\.(?:env|properties|xcconfig)$")
_CONFIG_PATHSPECS = ("*.properties", "*.xcconfig", "*.env", ":(glob)**/.env*")
# 빌드 산출물에는 커밋된 화면 문구 파일의 사본이 들어간다.
_OUTPUT_DIRS = frozenset(
    {"node_modules", "build", "dist", "target", ".gradle", ".venv", "venv", "Pods", "DerivedData"}
)
# 주석 처리한 항목에도 쓰던 값이 남는다. xcconfig 는 항목 이름 뒤에 [조건] 을 붙인다.
_ENTRY = re.compile(
    r"^\s*(?:(?:#|!|//)[#!/\s]*)?(?:export\s+)?([\w.-]+)(?:\[[^\]]*\])*\s*[=:]\s*(.*?)\s*$"
)
# Java Properties 는 공백만으로도 항목 이름과 값을 나눈다. '#' 과 '!' 로 시작하면 주석이다.
_PROPERTY = re.compile(r"^\s*(?![#!])((?:\\.|[^\s=:\\])+)(?:\s*[=:]\s*|\s+)(.*?)\s*$")
_QUOTED = re.compile(r"([\"'`])((?:\\.|(?!\1)[^\\])*)\1")
_COMMENT = re.compile(r"\s+(?:#|//)")
_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|(.))")
_ESCAPED_CHARS = {"n": "\n", "r": "\r", "t": "\t"}
_NAME_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_SECRET_WORDS = (
    "key", "token", "secret", "password", "passwd", "passphrase", "pwd", "pass", "pat",
    "credential", "credentials", "auth", "cookie",
)
_URL_WITH_LOGIN = re.compile(r"://[^/\s@]+@")


def _is_secret(name: str, value: str) -> bool:
    words = [word.lower() for word in _NAME_WORD.findall(name)]
    return any(word.endswith(_SECRET_WORDS) for word in words) or bool(
        _URL_WITH_LOGIN.search(value)
    )


def _unescape(text: str) -> str:
    return _ESCAPE.sub(
        lambda match: chr(int(match[1], 16))
        if match[1]
        else _ESCAPED_CHARS.get(match[2], match[2]),
        text,
    )


def _values(raw: str) -> set[str]:
    """한 항목이 로그에 나올 수 있는 표기. 형식마다 읽는 법이 달라 가능한 해석을 모두 모은다."""
    quoted = _QUOTED.match(raw)
    if quoted and re.fullmatch(r"\s*(?:(?:#|//).*)?", raw[quoted.end():]):
        # 따옴표까지 값으로 보면 짧은 비밀번호와 같은 일반 문자열("android")까지 지워진다.
        written = {quoted[2]}
    elif len(raw) > 1 and raw[0] == raw[-1] and raw[0] in "\"'`":
        written = {raw[1:-1]}
    else:
        written = {raw, _COMMENT.split(raw, maxsplit=1)[0]}
    return {value for text in written for value in (text, _unescape(text)) if value.strip()}


def _read_entries(path: Path) -> set[Entry]:
    try:
        text = path.read_text(encoding="utf-8-sig", errors="surrogateescape")
    except OSError:
        return set()
    entries = set()
    for line in text.splitlines():
        match = (path.suffix == ".properties" and _PROPERTY.match(line)) or _ENTRY.match(line)
        if match:
            name = _unescape(match[1])
            entries |= {(name, value) for value in _values(match[2]) if _is_secret(name, value)}
    return entries


def _git(root: Path, *args: str) -> Optional[list[str]]:
    """git 저장소가 아니면 None. 시간 초과는 숨기지 않고 호출자에게 올린다."""
    proc = subprocess.run(  # nosec B603 B607
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=False,
        stdin=subprocess.DEVNULL,
        timeout=60,
    )
    if proc.returncode != 0:
        return None
    return [os.fsdecode(item) for item in proc.stdout.split(b"\0") if item]


def _config_files(root: Path) -> set[Path]:
    # 커밋된 파일은 뺀다. 화면 문구를 담은 *.properties 까지 지우면 로그를 읽을 수 없다.
    names = _git(root, "ls-files", "-z", "--others", "--", *_CONFIG_PATHSPECS)
    if names is None:
        names = [path.name for path in root.iterdir()]
    return {
        root / name
        for name in names
        if _CONFIG_NAME.search(Path(name).name) and not _OUTPUT_DIRS.intersection(Path(name).parts)
    }


def secret_entries(roots: Iterable[Path], extra_files: Iterable[Path] = ()) -> set[Entry]:
    files = set(extra_files)
    for root in roots:
        files |= _config_files(root)
    return {entry for path in files if path.is_file() for entry in _read_entries(path)}


def project_secrets(project_root: Path) -> set[Entry]:
    """작업 폴더, 원래 저장소, Gradle 사용자 설정에 있는 비밀값."""
    roots = {project_root}
    worktrees = "".join(_git(project_root, "worktree", "list", "--porcelain") or [])
    if worktrees.startswith("worktree "):
        # 첫 줄이 원래 저장소다. 작업자는 거기 있는 설정 파일도 읽을 수 있다.
        main_checkout = Path(worktrees.splitlines()[0][len("worktree "):])
        if main_checkout.is_dir():
            roots.add(main_checkout)
    gradle_home = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")
    return secret_entries(roots, [gradle_home / "gradle.properties"])


def _is_distinctive(value: str) -> bool:
    # "android" 같은 짧은 비밀번호는 일반 단어와 겹치므로 항목 이름 뒤에서만 지운다.
    return len(value) >= 16 or (len(value) >= 8 and not value.isalpha())


def redact_text(text: str, entries: Collection[Entry]) -> str:
    # 긴 값부터 바꿔 다른 값의 일부인 값이 먼저 지워지지 않게 한다.
    for name, value in sorted(entries, key=lambda entry: (-len(entry[1]), entry)):
        mark = f"<redacted:{name}>"
        for form in {value, json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]}:
            if not _is_distinctive(value):
                assigned = rf"{re.escape(name)}(?:\\?[\"'])?(?:\s*[=:]\s*|[ \t]+)(?:\\?[\"'`])?"
                parts = re.split(rf"({assigned}){re.escape(form)}(?!\w)", text)
                text = parts[0] + "".join(
                    parts[i] + mark + parts[i + 1] for i in range(1, len(parts), 2)
                )
            elif value.isdigit():
                # 더 긴 숫자의 일부는 이 값이 아니다.
                text = mark.join(re.split(rf"(?<!\d){form}(?!\d)", text))
            else:
                text = text.replace(form, mark)
    return text


def _redact_json(value: Any, entries: Collection[Entry], name: str = "") -> Any:
    """JSON 구조는 두고 문자열과, 비밀값과 똑같은 숫자만 바꾼다."""
    if isinstance(value, dict):
        return {
            redact_text(key, entries): _redact_json(item, entries, key)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_json(item, entries, name) for item in value]
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return value
    text = str(value)
    if (name, text) in entries:
        return f"<redacted:{name}>"
    if isinstance(value, str):
        return redact_text(text, entries)
    exact = [entry for entry in entries if entry[1] == text and _is_distinctive(text)]
    return f"<redacted:{exact[0][0]}>" if exact else value


def _delta_text(event: Any) -> Optional[tuple[dict[str, Any], str]]:
    """글자 조각 이벤트면 조각이 든 dict 와 그 key."""
    if not isinstance(event, dict) or event.get("type") != "stream_event":
        return None
    inner = event.get("event")
    delta = inner.get("delta") if isinstance(inner, dict) else None
    if isinstance(delta, dict):
        for key in ("text", "partial_json", "thinking"):
            if isinstance(delta.get(key), str):
                return delta, key
    return None


def _redact_fragments(events: list[Any], entries: Collection[Entry]) -> None:
    """모델이 다시 쓴 값은 글자 조각 이벤트 여러 개로 나뉜다. 같은 블록의 조각을 이어서 검사한다."""
    blocks: dict[Any, list[tuple[dict[str, Any], str]]] = {}
    finished: list[list[tuple[dict[str, Any], str]]] = []
    for event in events:
        if not isinstance(event, dict) or event.get("type") != "stream_event":
            continue
        inner = event.get("event")
        if not isinstance(inner, dict):
            continue
        block = (event.get("parent_tool_use_id"), inner.get("index"))
        if inner.get("type") == "content_block_start" and block in blocks:
            finished.append(blocks.pop(block))
        fragment = _delta_text(event)
        if fragment:
            blocks.setdefault(block, []).append(fragment)
    for fragments in [*finished, *blocks.values()]:
        joined = "".join(delta[key] for delta, key in fragments)
        try:
            # 다 받은 도구 입력은 JSON 이므로 구조를 유지한다. 도중에 끊긴 입력은 글자로 다룬다.
            tool_input = json.loads(joined) if fragments[0][1] == "partial_json" else None
        except ValueError:
            tool_input = None
        if tool_input is None:
            redacted = redact_text(joined, entries)
        else:
            clean = _redact_json(tool_input, entries)
            redacted = joined if clean == tool_input else _dump(clean)
        if redacted != joined:
            for position, (delta, key) in enumerate(fragments):
                delta[key] = redacted if position == 0 else ""


def _dump(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return json.dumps(value)
    return text


def redact_events(text: str, entries: Collection[Entry]) -> str:
    """한 줄에 JSON 하나인 이벤트 로그. 값이 없던 줄은 그대로 둔다."""
    lines = [line for line in re.split(r"(?<=\n)", text) if line]
    events: list[Any] = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except ValueError:
            events.append(None)
    before = [json.dumps(event, sort_keys=True) for event in events]
    _redact_fragments(events, entries)
    output = []
    for line, event, original in zip(lines, events, before):
        if event is None:
            # 도중에 끊긴 마지막 줄처럼 JSON 이 아닌 줄.
            output.append(redact_text(line, entries))
            continue
        fragment = _delta_text(event)
        if fragment:
            # 조각은 위에서 이어서 처리했다. 하나씩 다시 바꾸면 이어 붙인 JSON 이 깨진다.
            delta, key = fragment
            text_part = delta.pop(key)
            event = _redact_json(event, entries)
            event["event"]["delta"][key] = text_part
        else:
            event = _redact_json(event, entries)
        ending = "\n" if line.endswith("\n") else ""
        output.append(line if json.dumps(event, sort_keys=True) == original else _dump(event) + ending)
    return "".join(output)


def redact_file(path: Path, entries: Collection[Entry]) -> bool:
    """값을 지웠으면 True. 같은 inode 에 다시 써서 열려 있는 로그와 권한을 유지한다."""
    original = path.read_bytes().decode("utf-8", "surrogateescape")
    redact = redact_events if path.name.endswith(".events.jsonl") else redact_text
    redacted = redact(original, entries)
    if redacted == original:
        return False
    with path.open("r+b") as handle:
        handle.write(redacted.encode("utf-8", "surrogateescape"))
        handle.truncate()
    return True


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)

    entries = project_secrets(args.project_root)
    if entries:
        for path in args.files:
            if path.is_file() and redact_file(path, entries):
                print(f"[dcness] secret values removed from {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
