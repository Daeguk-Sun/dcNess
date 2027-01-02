"""Check local Herdr Codex addresses without sending input to either terminal."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def check_worktree(project, worktree):
    if not worktree.is_absolute() or not worktree.is_dir():
        raise ValueError("작업 폴더의 절대 경로를 확인하십시오.")
    project, worktree = project.resolve(strict=True), worktree.resolve(strict=True)
    if project == worktree:
        return

    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(root, *args):
        return subprocess.run(["git", "-C", str(root), *args], env=env, capture_output=True,
                              check=True, timeout=10, stdin=subprocess.DEVNULL).stdout

    # Check registration as well as discovery. A copied .git file can point to a real tree.
    registered = git(project, "worktree", "list", "--porcelain", "-z").split(b"\0")
    common_dirs = set()
    for root in (project, worktree):
        if b"worktree " + os.fsencode(root) not in registered:
            raise ValueError(f"프로젝트에 등록된 Git 워크트리 루트가 아닙니다: {root}")
        if git(root, "rev-parse", "--show-toplevel") != os.fsencode(root) + b"\n":
            raise ValueError(f"실제 Git 워크트리 루트가 아닙니다: {root}")
        common_dirs.add(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    if len(common_dirs) != 1:
        raise ValueError("프로젝트와 작업 폴더의 Git 저장소가 다릅니다.")


def check(address, cwd, parent, created_ms, sending):
    if not re.fullmatch(r"t[0-9a-z]+", address):
        raise ValueError("로컬 세션의 address를 입력하십시오.")
    result = subprocess.run(["hc", "get", address], capture_output=True, check=True,
                            timeout=10, stdin=subprocess.DEVNULL)
    session = json.loads(result.stdout)
    if not isinstance(session, dict):
        raise ValueError(f"{address}: hc get 응답 오류")
    expected = {"address": address, "state": "live", "parent": parent}
    if created_ms is not None:
        expected["created_ms"] = created_ms
    if type(session.get("created_ms")) is not int or session["created_ms"] <= 0:
        raise ValueError(f"{address}: created_ms 오류")
    for key, value in expected.items():
        if key not in session or session[key] != value:
            raise ValueError(f"{address}: {key} 불일치 (기대값 {value})")
    status = session.get("status")
    if not isinstance(status, dict) or status.get("app") != "codex":
        raise ValueError(f"{address}: status.app에서 Codex를 확인할 수 없습니다.")
    allowed = ("idle", "done") if sending else ("idle", "done", "working")
    if status.get("state") not in allowed:
        raise ValueError(f"{address}: status.state 확인 필요 (허용값 {', '.join(allowed)})")
    if not cwd.is_absolute() or not cwd.is_dir():
        raise ValueError("cwd에 존재하는 디렉터리의 절대 경로를 입력하십시오.")
    folders = {"cwd": session.get("cwd")}
    foreground = session.get("foreground")
    folders["foreground.cwd"] = foreground.get("cwd") if isinstance(foreground, dict) else None
    for key, path in folders.items():
        if (not isinstance(path, str) or not Path(path).is_absolute()
                or Path(path).resolve(strict=True) != cwd.resolve()):
            raise ValueError(f"{address}: {key} 불일치 (기대값 {cwd})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("main")
    parser.add_argument("project", type=Path)
    parser.add_argument("child", nargs="?")
    parser.add_argument("worktree", type=Path, nargs="?")
    parser.add_argument("--check-worktree", type=Path, help="하위 세션 생성 전 작업 폴더 검사")
    parser.add_argument("--main-parent", help="등록된 메인의 부모 주소 (기본값은 부모 없음)")
    parser.add_argument("--main-created-ms", type=int)
    parser.add_argument("--child-created-ms", type=int)
    parser.add_argument("--current-main", action="store_true", help="현재 터미널과 메인 주소 대조")
    parser.add_argument("--send-to", choices=("main", "child"), help="전송 대상은 idle 또는 done만 허용")
    args = parser.parse_intermixed_args()
    if args.check_worktree is not None and args.child is not None:
        parser.error("--check-worktree는 하위 세션을 만들기 전에만 사용하십시오.")
    if args.current_main and os.environ.get("HC_TERMINAL_ID") != args.main:
        parser.error("현재 HC_TERMINAL_ID가 등록된 메인과 다릅니다.")
    if args.main_parent is not None and (
        not re.fullmatch(r"t[0-9a-z]+", args.main_parent)
        or args.main_parent in (args.main, args.child)
    ):
        parser.error("등록된 메인 부모 주소를 확인하십시오.")
    if args.child is None and (args.child_created_ms is not None or args.send_to == "child"):
        parser.error("하위 세션 주소와 작업 폴더가 필요합니다.")
    if (args.child is None) != (args.worktree is None) or args.main == args.child:
        parser.error("메인과 다른 하위 세션 주소와 작업 폴더를 함께 입력하십시오.")
    try:
        check(args.main, args.project, args.main_parent, args.main_created_ms,
              args.send_to == "main")
        if args.check_worktree is not None:
            check_worktree(args.project, args.check_worktree)
        if args.child is not None:
            check_worktree(args.project, args.worktree)
            check(args.child, args.worktree, args.main, args.child_created_ms,
                  args.send_to == "child")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Herdr 세션 확인 실패: {error}")
    print("Herdr 세션 확인 완료", args.main, args.child or "")


if __name__ == "__main__":
    main()
