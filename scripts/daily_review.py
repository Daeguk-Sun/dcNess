#!/usr/bin/env python3
"""Daily, local dcNess review. Only the publisher has a GitHub write path."""

from __future__ import annotations

import argparse
from collections import Counter
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess  # nosec B404 - local CLI clients, no shell
import sys
import tempfile
import time
from pathlib import Path

if __package__:
    from .loop_diagnose import DEFAULT_PROJECTS_FILE, _load_projects, _parse_ts
else:
    from loop_diagnose import DEFAULT_PROJECTS_FILE, _load_projects, _parse_ts

from harness.report_conclusion import parse_report
from harness.run_review import timings

ROOT = Path(__file__).resolve().parents[1]
REPO = "Daeguk-Sun/dcNess"
STATE = DEFAULT_PROJECTS_FILE.parent / "daily-review"
NONE = "결론: 없음"
RUN = re.compile(r"(?<![A-Za-z0-9])run-[0-9a-f]{8}(?:-[0-9]+)?(?![A-Za-z0-9])")
PRIVATE = re.compile(
    r"[\w.$@+\[\]()-]+/(?:[\w.$@+\[\]()-]+/)*[\w.$@+\[\]()-]+\.[a-z0-9]+|"
    r"(?<![\w-])--[a-z0-9][\w-]*(?:=|[ \t]+(?=[a-z0-9_./'\"]+))|"
    r"(?:passw(?:or)?d|passphrase|secret|credential|api[_ -]?key|access[_ -]?key|authorization|비밀번호|비밀키)|"
    r"""(?:token|auth|cookie)['"\s]*[:=]|"""
    r"@|://|/Users/|/home/|/private/|/tmp/|~/|\.\./|\\\\|<|>|"
    r"(?:gh[pousr]_|github_pat_|sk-|AKIA|Bearer\s)\S+|[a-zA-Z0-9_+/=-]{40,}|"
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b",
    re.I,
)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def command(args, *, cwd=ROOT, text=None, timeout=90):
    try:
        result = subprocess.run(  # nosec B603 - fixed tools and flags, separate argv or stdin
            args, cwd=cwd, input=text, capture_output=True, timeout=timeout, text=True, check=True
        )
    except subprocess.CalledProcessError as error:
        print((error.stderr or "").strip(), file=sys.stderr)
        raise
    return result.stdout


def wait_until_awake(attempts=360):
    """Turn the display on, then hold the Mac awake once it is fully up and online.

    launchd can start a missed job in a DarkWake that lasts only seconds. With the
    lid closed the display stays off, so wait for as long as that takes.
    """
    subprocess.Popen(["/usr/bin/caffeinate", "-u", "-t", "5"])  # nosec B603 - fixed tool and flags
    # DarkWake has no Graphics capability.
    while "Graphics" not in command(["/usr/bin/pmset", "-g", "systemstate"]):
        time.sleep(10)
    subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])  # nosec B603 - fixed tool and flags
    for _ in range(attempts):
        # Ask gh itself so its proxy and login settings apply.
        try:
            probe = subprocess.run(  # nosec B603 B607 - fixed tool and flags
                ["gh", "api", "rate_limit"], capture_output=True, text=True, timeout=20, check=False
            )
        except subprocess.TimeoutExpired:
            reason = "응답 시간을 초과했습니다."
        else:
            # Waiting cannot fix a login problem (exit 4, HTTP 4xx): let the query report it.
            if probe.returncode in (0, 4) or "HTTP 4" in probe.stderr:
                return
            reason = probe.stderr.strip()
        time.sleep(10)
    raise RuntimeError(f"GitHub에 연결하지 못해 분석하지 못했습니다. {reason}")


def issues():
    wait_until_awake()
    return json.loads(
        command(
            [
                "gh",
                "issue",
                "list",
                "--repo",
                REPO,
                "--state",
                "all",
                "--limit",
                "300",
                "--json",
                "number,state,title,body",
            ]
        )
    )


def copy_file(source, dest):
    if source.is_symlink() or not source.is_file():
        raise ValueError("일반 파일만 분석할 수 있습니다.")
    shutil.copyfile(source, dest)


def conversation(session, events, out):
    """Keep only the main conversation within this run, not the whole session."""
    start = _parse_ts(events[0].get("ts"))
    end = _parse_ts(events[-1].get("ts"))
    if not start or not end:
        return
    for src in (Path.home() / ".claude/projects").glob(f"*/{session}.jsonl"):
        if src.is_symlink() or not src.is_file():
            continue
        with src.open() as stream, (out / "main.jsonl").open("w") as dest:
            for line in stream:
                msg = json.loads(line)
                when = _parse_ts(msg.get("timestamp"))
                if when and start <= when <= end and msg.get("type") in ("assistant", "user"):
                    dest.write(line)
        return


def collect(projects, seen, folder, private):
    inputs = {}
    failed = False
    logs = [sorted((p / ".claude/harness-state/.sessions").glob("*/runs/*/ledger.jsonl"))
            for p in projects]
    counts = Counter(log.parent.name for group in logs for log in group)
    serial: Counter[str] = Counter()
    for number, project in enumerate(projects):
        context = folder / f"project-{number}"
        for log in logs[number]:
            run = log.parent
            session = run.parent.parent.name
            if not re.fullmatch("run-[0-9a-f]{8}", run.name) or not re.fullmatch("[a-zA-Z0-9_-]+", session):
                continue
            label = run.name
            if counts[label] > 1:
                serial[label] += 1
                label = f"{label}-{serial[label]}"
            out = context / label
            try:
                run_private = set()
                item = collect_run(log, session, seen, out, run_private)
            except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
                # One incomplete project must not stall the other projects.
                if out.exists():
                    shutil.rmtree(out)
                print(
                    f"{run.name} 원문 확인 실패 ({type(exc).__name__}). 다음에 재시도합니다.",
                    file=sys.stderr,
                )
                failed = True
                continue
            if item:
                private.update(run_private)
                key, evidence = item
                inputs[key] = (label, evidence)
        if context.exists() and any(context.iterdir()):
            source = project / ".claude/harness-state/guard-telemetry.jsonl"
            if source.is_file() and source.resolve() == source:
                try:
                    copy_file(source, context / "project-guard-telemetry.jsonl")
                except OSError:
                    print("프로젝트 경고 기록을 읽지 못했습니다.", file=sys.stderr)
    if failed and not inputs:
        raise ValueError("확인에 실패한 실행 기록이 있습니다.")
    return inputs


def worker_block_evidence(events):
    """Only publish fixed descriptions, never ledger reasons, paths or log values."""
    active = None
    blocked = None
    notes = []
    for row in events:
        event = row.get("event")
        if event == "run_finished":
            break
        if event == "step_started":
            active = row
            blocked = None
        elif event in ("step_completed", "step_aborted"):
            active = None
        elif event == "blocked" and row.get("category") == "worker_boundary":
            # Only a new boundary block replaces the pending boundary decision.
            blocked = None
            if (active and active.get("agent") == row.get("agent") == "build-worker"
                    and active.get("mode") == row.get("mode")):
                notes.append("수정 범위 검사에서 구현 작업이 차단됐습니다.")
                blocked = row
        elif event == "boundary_block_accepted" and blocked:
            if all(row.get(f"blocked_{k}") == blocked.get(k)
                   for k in ("agent", "mode", "provider", "raw_log", "reason")):
                notes[-1] += " 이후 차단된 결과를 수용했습니다."
                blocked = None
    return notes


def private_block_values(text):
    """Keep the worker's path and reason local, even when quoted separately."""
    for line in text.casefold().splitlines():
        if not line.strip():
            continue
        yield line.strip()
        path, sep, detail = line.partition(": ")
        if sep and path.strip() and detail.strip():
            yield path.strip()
            name = Path(path.strip()).name
            if name:
                yield name
            yield detail.strip()


def worker_log_violations(log):
    """Both worker wrappers append path: reason lines at the end of the log.
    The provider can quote earlier attempts, so only keep the final section.
    """
    details = None
    with log.open(errors="replace") as stream:
        for line in stream:
            if line.strip() == "----- MUTATION-TIME BOUNDARY GUARD -----":
                details = set()
            elif details is not None and line.strip():
                if ": " in line:
                    details.update(private_block_values(line))
                else:
                    details = None
    return details or set()


def collect_run(log, session, seen, out, private):
    run = log.parent
    if log.resolve() != log:
        raise ValueError("연결된 실행 경로는 사용할 수 없습니다.")
    blob = log.read_bytes()
    key = digest(str(log).encode() + b"\0" + blob)
    if key in seen:
        return None
    if b"run_finished" not in blob:
        return None
    events = [json.loads(line) for line in blob.splitlines() if line.strip()]
    if not any(e.get("event") == "run_finished" for e in events):
        return None
    out.mkdir(parents=True)
    (out / log.name).write_bytes(blob)
    (out / "timings.json").write_text(json.dumps(timings(events), ensure_ascii=False))
    for row in events:
        if row.get("event") in ("blocked", "boundary_block_accepted"):
            for field in ("reason", "blocked_reason", "raw_log", "blocked_raw_log"):
                value = row.get(field)
                if isinstance(value, str):
                    private.update(private_block_values(value))
    evidence = worker_block_evidence(events)
    validation_blocked = False
    for index, row in enumerate(events):
        if row.get("event") == "run_finished":
            break
        if row.get("event") != "step_completed":
            continue
        name = Path(row["prose_file"]).name
        copy_file(run / name, out / name)
        report = (out / name).read_bytes()
        if digest(report) != row["sha256"]:
            raise ValueError(f"{run.name} 원문이 기록과 다릅니다.")
        if row.get("agent") == "build-worker":
            # session_state writes the block immediately after its completed receipt.
            block = events[index + 1]
            if (
                block.get("event") == "blocked"
                and block.get("category") == "headless_validation_blocked"
                and row.get("provider") in ("codex-headless", "claude-headless")
                and all(row.get(k) == block.get(k) for k in ("agent", "mode", "provider", "prose_file"))
                and parse_report(report.decode(), agent="build-worker").conclusion == "VALIDATION_BLOCKED"
            ):
                evidence.append("구현 작업자가 검증을 실행하지 못했습니다.")
                validation_blocked = True
                private.add(out / name)
            continue
        lines = [
            s.strip()
            for s in report.decode().splitlines()
            if re.fullmatch(r"(?:결론: [A-Z_]+|MUST FIX: [0-9]+)", s.strip())
        ]
        if lines and re.fullmatch(
            r"(?:impl-validator|architecture-validator|product-acceptance)"
            r"(?:-(?:retry|epic-batch|CODE_VALIDATION|STORY_ACCEPTANCE|EPIC_ACCEPTANCE|[0-9]+))*\.md",
            name,
        ):
            evidence.append(f"{name} · " + " · ".join(lines[-2:]))
    telemetry = run / "guard-telemetry.jsonl"
    if telemetry.exists():
        copy_file(telemetry, out / telemetry.name)
    logs = run / "headless-logs"
    if logs.is_dir() and not logs.is_symlink():
        for source in logs.glob("*.log"):
            target = out / source.name
            copy_file(source, target)
            # The chain records one generic reason. Every attempt's actual
            # violations are in the worker log, not just the last attempt.
            # A successful retry can leave no block event in the ledger.
            private.update(worker_log_violations(target))
            if validation_blocked:
                private.add(target)
    conversation(session, events, out)
    return key, evidence


def issue_context(folder, history, previous):
    """Make issue bodies searchable without putting them all in the prompt."""
    archive = folder / "issues"
    archive.mkdir()
    titles = set(previous)
    index = []
    for issue in history:
        number = int(issue["number"])
        title = issue["title"]
        titles.discard(title)
        index.append(f"#{number} {issue['state']} {title}")
        (archive / f"{number}.md").write_text(issue.get("body") or "")
    return index + sorted(titles)


def instructions():
    return "\n".join((ROOT / path).read_text() for path in (
        "docs/plugin/run-review.md", "scripts/daily_review.md",
    ))


def analyze(folder, titles):
    brief = (ROOT / "skills/to-issue/templates/issue-brief.md").read_text()
    prompt = f"{instructions()}\n\n{brief}\n\n이미 등록한 이슈(닫힌 이슈 포함)\n" + "\n".join(titles)
    output = command(
        [
            "claude",
            "--safe-mode",
            "--restricted",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--permission-mode",
            "dontAsk",
            "--tools",
            "Read,Grep,Glob",
            "--output-format",
            "json",
            "-p",
        ],
        cwd=folder,
        text=prompt,
        timeout=1800,
    )
    response = json.loads(output)
    if (
        response.get("is_error")
        or response.get("subtype") != "success"
        or response.get("permission_denials")
    ):
        raise RuntimeError("Claude가 원자료를 읽거나 분석하지 못했습니다.")
    return response["result"].strip()


def title_key(title):
    return digest(re.sub(r"\W+", "", title.casefold()).encode())


def reject_worker_quotes(answer, private):
    template = (ROOT / "skills/to-issue/templates/issue-brief.md").read_text().casefold()
    fields = tuple(s.partition("{{")[0].strip() for s in template.splitlines() if s.startswith("**"))
    public = template + "\n" + instructions().casefold()

    def normalize(line):
        text = " ".join(line.casefold().strip().lstrip("- >").strip('`"').split())
        if text.startswith(fields):
            text = text.partition(":**")[2].strip()
        return text

    lines = set(map(normalize, answer.splitlines()))
    text = "\n".join(lines)
    for path in private:
        if not isinstance(path, Path):
            continue
        with path.open(errors="replace") as stream:
            for line in map(normalize, stream):
                if not line or line not in text or line in public or RUN.fullmatch(line):
                    continue
                # Markdown table delimiters have no cell contents.
                if "|" in line and all(re.fullmatch(":?-+:?", cell.strip())
                                       for cell in line.strip("|").split("|")):
                    continue
                # Match complete quotations and embedded phrases/identifiers.
                # A lone CLI word or number in surrounding prose is not a quote.
                token = line.strip(".,:;!?")
                if line in lines or (any(c.isalpha() for c in token) and not token.isalpha()):
                    raise ValueError("검증 중단 원문이 포함돼 게시하지 않았습니다.")


def proposal(answer, sources, projects, private):
    title, sep, body = answer.partition("\n")
    body = body.strip()
    if not sep or not title.startswith("[task] ") or not body.startswith("## Issue Brief"):
        raise ValueError("Issue Brief 형식을 확인할 수 없습니다.")
    folded = answer.casefold()
    # Run IDs are checked against the collected sources below. Their fixed
    # prefix must not be mistaken for a filename from the worker's output.
    prose = RUN.sub(" ", folded)
    # A filename or reason can itself contain a whole run ID. Compare
    # those values against the original text, including the ID.
    reject_worker_quotes(folded, private)
    if any(value in (folded if RUN.search(value) else prose) for value in private if isinstance(value, str)):
        raise ValueError("차단 기록 원문이 포함돼 게시하지 않았습니다.")
    if PRIVATE.search(answer) or any(
        len(p.name) >= 3 and p.name.casefold() in folded
        for p in projects
        if p.name.casefold() != "dcness"
    ):
        raise ValueError("외부 프로젝트 정보일 수 있어 게시하지 않았습니다.")
    cited = set(RUN.findall(answer.lower()))
    evidence = dict(sources.values())
    if not cited.issubset(evidence) or not any(evidence[r] for r in RUN.findall(body.lower())):
        raise ValueError("실행 번호나 검증·차단 근거를 확인할 수 없습니다.")
    notes = []
    for rid in sorted(cited):
        if not evidence[rid]:
            notes.append(f"- {rid} · 공개할 수 있는 리뷰·차단 근거 없음")
            continue
        selected = [line for line in evidence[rid] if "결론: PASS" not in line]
        if evidence[rid][-1] not in selected:
            selected.append(evidence[rid][-1])
        notes.extend(f"- {rid} · {line}" for line in selected)
    return title, body + "\n\n### 실행 기록에서 확인한 근거\n\n" + "\n".join(notes)


def publish(title, body, preview=False):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "issue.md"
        path.write_text(body)
        command(
            ["node", "scripts/check_issue_body.mjs", "--body-file", str(path), "--labels", "task"]
        )
        if preview:
            return title + "\n\n" + body
        return command(
            [
                "gh",
                "issue",
                "create",
                "--repo",
                REPO,
                "--title",
                title,
                "--body-file",
                str(path),
                "--label",
                "task",
            ]
        ).strip()


def save(record, data):
    staged = record.with_suffix(".tmp")
    staged.write_text(json.dumps(data, ensure_ascii=False))
    staged.replace(record)


def run(registry, state, preview=False):
    projects = _load_projects(registry)
    if not projects:
        raise ValueError("활성 프로젝트 목록을 확인할 수 없습니다.")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / "lock").open("a") as lock, tempfile.TemporaryDirectory() as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = state / "processed.json"
        prior = json.loads(record.read_text()) if record.exists() else {"seen": [], "titles": []}
        # Recover an interrupted GitHub write before adding the next day's inputs.
        pending = state / "publishing.json"
        history = None
        if pending.exists():
            batch = json.loads(pending.read_text())
            history = issues()
            if any(batch["marker"] in (i.get("body") or "") for i in history):
                prior["seen"] = sorted(set(prior["seen"]) | set(batch["inputs"]))
                if batch["title"] not in prior["titles"]:
                    prior["titles"].append(batch["title"])
                if not preview:
                    save(record, prior)
                    pending.unlink()
        private = set()
        inputs = collect(projects, set(prior["seen"]), Path(tmp), private)
        if not inputs:
            return "새로 완료된 실행이 없습니다."
        if history is None:
            history = issues()
        marker = "<!-- dcness-daily:" + digest("".join(sorted(inputs)).encode()) + " -->"
        # A previous publication may have succeeded before the local state was saved.
        posted = next((i for i in history if marker in (i.get("body") or "")), None)
        if posted:
            prior["titles"].append(posted["title"])
        answer = NONE if posted else analyze(Path(tmp), issue_context(Path(tmp), history, prior["titles"]))
        result = f"{len(inputs)}건 분석. 새 후보가 없습니다."
        if not answer or answer.splitlines()[-1].strip() != NONE:
            title, body = proposal(answer, inputs, projects, private)
            # Closed issues may recur. The batch marker still protects retries.
            titles = set(prior["titles"]) - {i["title"] for i in history}
            titles.update(i["title"] for i in history if i["state"] == "OPEN")
            if title_key(title) not in {title_key(t) for t in titles}:
                if not preview:
                    save(pending, {"marker": marker, "inputs": list(inputs), "title": title})
                result = publish(title, body + "\n\n" + marker, preview)
                prior["titles"].append(title)
        if not preview:
            prior["seen"].extend(inputs)
            save(record, prior)
            pending.unlink(missing_ok=True)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    print(run(DEFAULT_PROJECTS_FILE, STATE, args.preview))
