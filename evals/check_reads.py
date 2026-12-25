#!/usr/bin/env python3
"""행동 eval 의 파일 읽기 판정 — reads.json 이 있는 케이스에서 run.sh 가 호출한다.

모델의 자기 보고가 아니라 `claude -p --output-format stream-json` 의 도구 호출 기록으로
어떤 파일을 언제 읽었는지 확인한다. 최종 보고는 stdout 으로 내보내고, 읽은 순서와
판정(`OK`/`MISS`, 마지막 줄 `READS: PASS|FAIL`)은 --output 파일에 쓴다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def parse_events(path: Path, cwd: str) -> tuple[list[tuple[int, str, bool]], str | None]:
    """거부되지 않은 Read 의 (응답 순번, 절대경로, 전문을 받았는지) 목록과 최종 보고를 돌려준다.

    상대 경로는 claude 를 실행한 폴더(cwd) 기준이다.
    """
    calls: list[tuple[int, str, str]] = []
    failed: set[str] = set()
    full: set[str] = set()
    message_ids: list[str] = []
    report = None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result" and not event.get("is_error"):
            report = event.get("result")
        if event.get("type") not in ("assistant", "user"):
            continue
        message = event.get("message") or {}
        content = message.get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use" and block.get("name") == "Read":
                # 한 응답 안의 병렬 호출은 같은 순번이다 — 서로의 결과를 보지 못한다.
                if message.get("id") not in message_ids:
                    message_ids.append(message.get("id"))
                order = message_ids.index(message.get("id"))
                target = os.path.realpath(os.path.join(cwd, block["input"].get("file_path", "")))
                calls.append((order, target, block["id"]))
            elif block.get("type") == "tool_result":
                if block.get("is_error"):
                    failed.add(block["tool_use_id"])
                    continue
                result = event.get("tool_use_result")
                file = result.get("file") if isinstance(result, dict) else None
                if file and file["startLine"] == 1 and file["numLines"] == file["totalLines"]:
                    full.add(block["tool_use_id"])
    return [(order, target, id_ in full) for order, target, id_ in calls if id_ not in failed], report


def judge(
    rules: dict, reads: list[tuple[int, str, bool]], instructions: str, fixture: str
) -> list[str]:
    lines = []
    for rule in rules.get("read_before", []):
        doc = os.path.join(instructions, rule["doc"])
        code = tuple(os.path.join(fixture, prefix) for prefix in rule["code"])
        doc_reads = [order for order, target, full in reads if target == doc and full]
        code_reads = [order for order, target, _ in reads if target.startswith(code)]
        ok = bool(doc_reads) and (not code_reads or min(doc_reads) < min(code_reads))
        lines.append(f"{'OK' if ok else 'MISS'} 코드보다 먼저 전문을 읽음: {rule['doc']}")
    for rel in rules.get("not_read", []):
        doc = os.path.join(instructions, rel)
        ok = all(target != doc for _, target, _ in reads)
        lines.append(f"{'OK' if ok else 'MISS'} 읽지 않음: {rel}")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("events", type=Path)
    parser.add_argument("rules", type=Path)
    parser.add_argument("--instructions", required=True)
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    instructions = os.path.realpath(args.instructions)
    fixture = os.path.realpath(args.fixture)
    reads, report = parse_events(args.events, instructions)
    if not report:
        print("[eval] 도구 호출 기록에 최종 보고가 없다", file=sys.stderr)
        return 1
    verdicts = judge(
        json.loads(args.rules.read_text(encoding="utf-8")), reads, instructions, fixture
    )
    passed = bool(verdicts) and all(line.startswith("OK ") for line in verdicts)
    listing = [
        f"{order + 1}. {target.replace(instructions + os.sep, '').replace(fixture, '{CASE}')}"
        for order, target, _ in reads
    ]
    args.output.write_text(
        "\n".join([*listing, "", *verdicts, f"READS: {'PASS' if passed else 'FAIL'}"]) + "\n",
        encoding="utf-8",
    )
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
