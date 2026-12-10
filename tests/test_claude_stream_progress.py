"""Claude headless wrappers treat stream-json events as idle-timeout progress.

`claude -p --output-format text` writes nothing until the run ends, so a long
but healthy run looked idle. The wrappers now run stream-json, count each
event as progress, and still record the final result text as prose.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLAUDE_WORKER = ROOT / "scripts" / "dcness-claude-worker"
CLAUDE_VALIDATOR = ROOT / "scripts" / "dcness-claude-validator"

FINAL_PROSE = "Stream prose\n\n결론: PASS\nMUST FIX: 0"


def _event_line(event: dict) -> str:
    return json.dumps(event, ensure_ascii=False)


def _printf_line(event: dict) -> str:
    # Single-quote the JSON for sh; escape embedded single quotes.
    line = _event_line(event).replace("'", "'\\''")
    return f"printf '%s\\n' '{line}'\n"


def _stub(body: str) -> str:
    return (
        "#!/bin/sh\n"
        'if [ "$1" = "--help" ]; then echo "Usage: claude"; exit 0; fi\n'
        'printf \'%s\\n\' "$*" > "$CLAUDE_ARGS"\n'
        "cat >/dev/null\n" + body
    )


def _progressing_body(result_text: str) -> str:
    # One content block streamed as 6 token deltas 0.4s apart (~2.4s), longer
    # than the 1s idle timeout, before the block completes.
    body = _printf_line({"type": "system", "subtype": "init"})
    body += "i=0\nwhile [ \"$i\" -lt 6 ]; do\n  sleep 0.4\n"
    body += "  " + _printf_line(
        {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "x"}},
        }
    )
    body += "  i=$((i + 1))\ndone\n"
    body += _printf_line({"type": "assistant", "message": {"content": []}})
    body += _printf_line(
        {"type": "result", "subtype": "success", "is_error": False, "result": result_text}
    )
    return body


class ClaudeStreamProgressTests(unittest.TestCase):
    def _run(self, wrapper: Path, body: str, *, hard: int = 10, idle: int = 1) -> dict:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            project = tmp / "project"
            project.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=project, check=True)

            prompt = tmp / "prompt.md"
            prompt.write_text("Do the task.\n", encoding="utf-8")
            prose_capture = tmp / "prose.md"
            claude_args = tmp / "claude-args.txt"
            helper = tmp / "dcness-helper"
            helper.write_text(
                textwrap.dedent(
                    """\
                    #!/bin/sh
                    [ "$1" = "begin-step" ] && exit 0
                    while [ "$#" -gt 0 ]; do
                      case "$1" in
                        --prose-file) cp "$2" "$PROSE_CAPTURE"; exit 0 ;;
                      esac
                      shift
                    done
                    exit 0
                    """
                ),
                encoding="utf-8",
            )
            helper.chmod(0o755)

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            stub = bin_dir / "claude"
            stub.write_text(_stub(body), encoding="utf-8")
            stub.chmod(0o755)

            env = os.environ.copy()
            for key in ("DCNESS_SESSION_ID", "DCNESS_RUN_ID"):
                env.pop(key, None)
            env.update(
                {
                    "PATH": f"{bin_dir}{os.pathsep}/usr/bin:/bin:/usr/sbin:/sbin",
                    "DCNESS_CLAUDE_TIMEOUT": str(hard),
                    "DCNESS_CLAUDE_IDLE_TIMEOUT": str(idle),
                    "PROSE_CAPTURE": str(prose_capture),
                    "CLAUDE_ARGS": str(claude_args),
                }
            )
            agent = "build-worker" if wrapper == CLAUDE_WORKER else "impl-validator"
            result = subprocess.run(
                [
                    str(wrapper),
                    agent,
                    "--prompt-file",
                    str(prompt),
                    "--project-root",
                    str(project),
                    "--helper",
                    str(helper),
                ],
                capture_output=True,
                env=env,
                text=True,
                timeout=hard + 10,
            )
            logs = sorted(
                (project / ".dcness-work" / "headless-logs").rglob("claude-headless-*.log")
            )
            return {
                "rc": result.returncode,
                "stderr": result.stderr,
                "prose": prose_capture.read_text(encoding="utf-8")
                if prose_capture.exists()
                else None,
                "args": claude_args.read_text(encoding="utf-8") if claude_args.exists() else "",
                "log": "\n".join(p.read_text(encoding="utf-8") for p in logs),
                "event_modes": [
                    p.stat().st_mode & 0o777
                    for p in (project / ".dcness-work" / "headless-logs").rglob("*.events.jsonl")
                ],
            }

    def test_stream_events_keep_long_run_alive_and_record_result_prose(self) -> None:
        for wrapper in (CLAUDE_WORKER, CLAUDE_VALIDATOR):
            with self.subTest(wrapper=wrapper.name):
                out = self._run(wrapper, _progressing_body(FINAL_PROSE))
                self.assertEqual(out["rc"], 0, out["stderr"] + out["log"])
                self.assertEqual(out["prose"], FINAL_PROSE + "\n")
                self.assertIn("--output-format stream-json", out["args"])
                self.assertIn("--verbose", out["args"])
                self.assertIn("--include-partial-messages", out["args"])
                self.assertNotIn("idle timeout", out["log"])
                self.assertEqual(out["event_modes"], [0o600])

    def test_no_events_no_output_still_stops_at_idle_timeout(self) -> None:
        for wrapper in (CLAUDE_WORKER, CLAUDE_VALIDATOR):
            with self.subTest(wrapper=wrapper.name):
                out = self._run(wrapper, "sleep 30\n", hard=10, idle=1)
                self.assertEqual(out["rc"], 124, out["stderr"])
                self.assertIn("idle timeout after 1s", out["log"])
                self.assertIsNone(out["prose"])

    def test_empty_result_keeps_empty_prose_failure(self) -> None:
        body = _printf_line({"type": "system", "subtype": "init"}) + _printf_line(
            {"type": "result", "subtype": "success", "is_error": False, "result": ""}
        )
        for wrapper in (CLAUDE_WORKER, CLAUDE_VALIDATOR):
            with self.subTest(wrapper=wrapper.name):
                out = self._run(wrapper, body)
                self.assertEqual(out["rc"], 1, out["stderr"])
                self.assertIn("produced empty prose", out["stderr"])
                self.assertIsNone(out["prose"])

    def test_last_result_event_without_result_text_overrides_earlier_prose(self) -> None:
        body = (
            _printf_line({"type": "system", "subtype": "init"})
            + _printf_line({"type": "result", "subtype": "success", "result": FINAL_PROSE})
            + _printf_line({"type": "result", "subtype": "error_during_execution", "is_error": True})
        )
        for wrapper in (CLAUDE_WORKER, CLAUDE_VALIDATOR):
            with self.subTest(wrapper=wrapper.name):
                out = self._run(wrapper, body)
                self.assertEqual(out["rc"], 1, out["stderr"])
                self.assertIn("produced empty prose", out["stderr"])
                self.assertIsNone(out["prose"])

    def test_stream_without_result_event_is_empty_prose_failure(self) -> None:
        body = _printf_line({"type": "system", "subtype": "init"})
        for wrapper in (CLAUDE_WORKER, CLAUDE_VALIDATOR):
            with self.subTest(wrapper=wrapper.name):
                out = self._run(wrapper, body)
                self.assertEqual(out["rc"], 1, out["stderr"])
                self.assertIn("produced empty prose", out["stderr"])


if __name__ == "__main__":
    unittest.main()
