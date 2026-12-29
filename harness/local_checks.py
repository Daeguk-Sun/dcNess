"""Run the installed local suite and consume its success once on push."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import subprocess  # nosec B404
import sys
from pathlib import Path


def git(*args: str) -> str:
    return subprocess.check_output(  # nosec B603 B607
        ["git", *args], text=True, stderr=subprocess.DEVNULL
    ).strip()


def check_environment() -> dict[str, str] | None:
    # Keep the original environment for custom checks. Only the shipped
    # Android suite has known inputs and output directories.
    template = Path(__file__).resolve().parents[1] / "templates/local-checks/lint-build-test/android.sh"
    try:
        if Path(".dcness/lint-build-test.sh").read_bytes() != template.read_bytes():
            return None
    except OSError:
        return None
    env = dict(os.environ)
    # Git prepends its own command directory to PATH in a hook. Run the
    # same shell with the same environment in both phases.
    for key in ("_", "SHLVL", "OLDPWD", "GIT_PREFIX"):
        env.pop(key, None)
    env["PWD"] = os.getcwd()
    exec_path = env.pop("GIT_EXEC_PATH", "")
    if exec_path:
        env["PATH"] = env.get("PATH", "").removeprefix(exec_path + os.pathsep)
    # Apple Git and Python can both prepend the same SDK manual directories.
    if "MANPATH" in env:
        env["MANPATH"] = os.pathsep.join(dict.fromkeys(env["MANPATH"].split(os.pathsep)))
    return env


def gradle_inputs() -> list[Path]:
    home = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle")
    files = [home / name for name in ("gradle.properties", "init.gradle", "init.gradle.kts", "init.d")]
    if os.environ.get("GRADLE_HOME"):
        files.append(Path(os.environ["GRADLE_HOME"]) / "init.d")
    return files


def snapshot(head: str, env: dict[str, str] | None, *, before_run: bool = False) -> tuple[str, str] | None:
    """Reject ambiguous inputs. Include ignored settings and untracked sources."""
    try:
        if env is None or head != git("rev-parse", "HEAD") or git("status", "--porcelain", "-uno"):
            return None
        # Launcher options can redirect the Gradle user home (including
        # via JVM argument files). Do not try to interpret those options.
        if any(env.get(key) for key in (
            "GRADLE_OPTS", "JAVA_OPTS", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS"
        )):
            return None
        root = Path.cwd()
        outputs = ("app/build", "build", ".gradle")
        records = (".claude/harness-state", ".dcness-work/product-journey")
        if git("ls-files", "--", *outputs, *records):
            return None
        excluded = {root / ".git", *(root / name for name in records)}
        generated = {root / name for name in outputs}
        record_parents = {(root / name).parent for name in records}
        digest = hashlib.sha256()
        digest.update(json.dumps(
            [str(root), head, "sh .dcness/lint-build-test.sh", env],
            sort_keys=True,
        ).encode())
        # Gradle may produce files during the check. Compare these directories
        # from completion to push, including any ignored project settings.
        result = hashlib.sha256()
        pending = [root]
        for path in gradle_inputs():
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            pending.append(path)
        while pending:
            path = pending.pop()
            in_output = path in generated or not generated.isdisjoint(path.parents)
            if before_run and in_output:
                continue
            info = path.lstat()
            target = result if in_output else digest
            if stat.S_ISDIR(info.st_mode):
                children = sorted(child for child in path.iterdir() if child not in excluded)
                # A run may create both the evidence directory and its parent.
                if children or path not in record_parents:
                    target.update(json.dumps([str(path), info.st_mode]).encode())
                pending.extend(children)
            elif stat.S_ISREG(info.st_mode):
                target.update(json.dumps([str(path), info.st_mode, info.st_size]).encode())
                with path.open("rb") as source:
                    while block := source.read(1024 * 1024):
                        target.update(block)
            else:
                return None
        result.update(digest.digest())
        return digest.hexdigest(), result.hexdigest()
    except (OSError, subprocess.CalledProcessError):
        return None


def run_suite(env: dict[str, str] | None) -> int:
    return subprocess.call(  # nosec B603 B607
        ["sh", str(Path.cwd() / ".dcness/lint-build-test.sh")], env=env, stdin=subprocess.DEVNULL
    )


def only_documents_changed(head: str) -> bool:
    """Compare with origin/main. Treat any uncertainty as a code change."""
    # Local replace refs and grafts can make Git report a different ancestor.
    env = {**os.environ, "GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": os.devnull}

    def read(*args: str) -> bytes:
        return subprocess.check_output(  # nosec B603 B607
            ["git", *args], env=env, stderr=subprocess.DEVNULL
        )

    try:
        # A shallow history can also hide the real common ancestor.
        if read("rev-parse", "--is-shallow-repository").strip() != b"false":
            return False
        # Looking a ref up by name can return a different ref. Compare listed names.
        name = "refs/remotes/origin/main"
        listed = read("for-each-ref", "--format=%(refname) %(objectname)", name)
        main = dict(line.split() for line in listed.splitlines())[name.encode()].decode()
        bases = read("merge-base", "--all", main, head).decode().split()
        if len(bases) != 1:
            return False
        # Without rename detection, a move also lists the original path.
        changed = read(
            "diff-tree", "-r", "-z", "--name-only", "--no-renames",
            "--ignore-submodules=none", bases[0], head,
        ).split(b"\0")[:-1]
    except (OSError, subprocess.CalledProcessError, KeyError):
        return False
    # Tests can read mockups, so docs/design-variants counts as code.
    return bool(changed) and all(
        path.startswith(b"docs/") and path.split(b"/")[1] != b"design-variants" for path in changed
    )


def run(finish: bool, head: str) -> int:
    env = check_environment()
    try:
        receipt = Path(git("rev-parse", "--absolute-git-dir")) / "dcness-local-checks"
        handle = open(
            receipt, "a+b", opener=lambda path, flags: os.open(path, flags | os.O_NOFOLLOW, 0o600)
        )
    except (OSError, subprocess.CalledProcessError):
        return run_suite(env)

    with handle:
        if os.fstat(handle.fileno()).st_nlink != 1:
            return run_suite(env)
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.seek(0)
        previous = handle.read(65)
        handle.truncate(0)
        if not finish:
            current = snapshot(head, env) if len(previous) == 64 and head else None
            if current and current[1].encode("ascii") == previous:
                print("[pre-push] 동일한 작업 파일과 환경에서 로컬 검사를 통과했습니다.", file=sys.stderr)
                return 0
            return run_suite(env)

        before = snapshot(head, env, before_run=True) if head else None
        status = run_suite(env)
        after = snapshot(head, env) if status == 0 and before else None
        if before and after and before[0] == after[0]:
            handle.write(after[1].encode("ascii"))
        return status


if __name__ == "__main__":
    if sys.argv[1:2] == ["finish"]:
        # A script cannot infer arbitrary Gradle inputs. Only the caller that
        # reviewed the actual project can establish the scope for reuse.
        candidate = ""
        if sys.argv[2:] == ["--project-inputs"]:
            try:
                candidate = git("rev-parse", "HEAD")
            except subprocess.CalledProcessError:
                candidate = ""
        sys.exit(run(True, candidate))
    if sys.argv[2] and only_documents_changed(sys.argv[2]):
        print(
            "[pre-push] origin/main과 비교해 docs/ 아래 문서만 바뀌어 로컬 lint·빌드·테스트를 건너뜁니다.",
            file=sys.stderr,
        )
        sys.exit(0)
    sys.exit(run(False, sys.argv[2]))
