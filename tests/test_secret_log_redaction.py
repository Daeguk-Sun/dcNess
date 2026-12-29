"""headless 실행 로그와 보고에 로컬 설정 파일의 비밀값이 남지 않는지 확인한다."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from harness.codex_sandbox_permission import record_permission_required
from harness.secret_redaction import redact_events, redact_text, secret_entries

ROOT = Path(__file__).resolve().parents[1]
FAKE_KEY = "fake-AIzaSyD9-0123456789abcdef"
FAKE_TOKEN = "fake+token/with\"quote=="
SHORT_PASSWORD = "android"
PROPERTIES = (
    "# local\n"
    "sdk.dir=/opt/android-sdk\n"
    f"GEMINI_API_KEY={FAKE_KEY}\n"
    "GEMINI_MODEL=gemini-model-name\n"
    f"serviceToken = {FAKE_TOKEN}\n"
    f"storePassword={SHORT_PASSWORD}\n"
)

CODEX = """\
#!/bin/sh
if [ "$1" = "--help" ]; then echo "Usage: codex"; exit 0; fi
out=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --output-last-message) out="$2"; shift 2 ;;
    *) shift ;;
  esac
done
cat > "$PROMPT_CAPTURE"
__BODY__
printf 'Prose __KEY__\\n\\n결론: PASS\\nMUST FIX: 0\\n' > "$out"
"""

CLAUDE = """\
#!/bin/sh
if [ "$1" = "--help" ]; then echo "Usage: claude"; exit 0; fi
cat > "$PROMPT_CAPTURE"
cat "$EVENTS_SOURCE"
{
__BODY__
} >&2
"""

HELPER = """\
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


def _claude_events() -> str:
    final = f"Prose {FAKE_KEY}\n\n결론: PASS\nMUST FIX: 0"
    half = len(FAKE_KEY) // 2
    events: list[dict] = [
        {
            "type": "stream_event",
            "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": part}},
        }
        for part in (FAKE_KEY[:half], FAKE_KEY[half:])
    ]
    events += [
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": PROPERTIES}]}},
        {"type": "result", "subtype": "success", "is_error": False, "result": final},
    ]
    return "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)


class SecretLogRedactionTests(unittest.TestCase):
    def _run(
        self,
        wrapper: str,
        *,
        body: str = "cat local.properties",
        linked: bool = False,
        conclusion: str = "PASS",
        timeout: str = "50",
    ) -> dict:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            main = tmp / "project"
            main.mkdir()
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run(["git", "init", "-q"], cwd=main, check=True)
            (main / ".gitignore").write_text(
                "local.properties\n.dcness-work/\nbuild.out\n", encoding="utf-8"
            )
            # 빌드 스크립트는 로컬 설정 파일의 키를 읽어야 성공한다.
            (main / "build.sh").write_text(
                "#!/bin/sh\ngrep -q '^GEMINI_API_KEY=fake-' local.properties"
                " && echo BUILD-OK > build.out && echo BUILD-OK\n",
                encoding="utf-8",
            )
            subprocess.run([*git, "add", "."], cwd=main, check=True)
            subprocess.run([*git, "commit", "-qm", "init"], cwd=main, check=True)
            (main / "local.properties").write_text(PROPERTIES, encoding="utf-8")
            project = main
            if linked:
                project = tmp / "linked"
                subprocess.run(
                    [*git, "worktree", "add", "-q", str(project), "-b", "linked"],
                    cwd=main,
                    check=True,
                )

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            for name, text in (("codex", CODEX), ("claude", CLAUDE)):
                stub = bin_dir / name
                stub.write_text(
                    text.replace("__BODY__", body)
                    .replace("__KEY__", FAKE_KEY)
                    .replace("결론: PASS", f"결론: {conclusion}"),
                    encoding="utf-8",
                )
                stub.chmod(0o755)
            helper = tmp / "dcness-helper"
            helper.write_text(textwrap.dedent(HELPER), encoding="utf-8")
            helper.chmod(0o755)
            events = tmp / "events.jsonl"
            events.write_text(_claude_events(), encoding="utf-8")
            prompt = tmp / "prompt.md"
            prompt.write_text("Do the task.\n", encoding="utf-8")

            env = {
                key: value
                for key, value in os.environ.items()
                if key not in ("DCNESS_SESSION_ID", "DCNESS_RUN_ID", "CLAUDE_CODE_SESSION_ID")
            }
            env.update(
                HOME=str(tmp),
                PATH=f"{bin_dir}{os.pathsep}{env['PATH']}",
                PROSE_CAPTURE=str(tmp / "prose.md"),
                PROMPT_CAPTURE=str(tmp / "prompt-capture.md"),
                EVENTS_SOURCE=str(events),
                MAIN_ROOT=str(main),
                DCNESS_CODEX_TIMEOUT=timeout,
                DCNESS_CLAUDE_TIMEOUT=timeout,
            )
            env.pop("GRADLE_USER_HOME", None)
            agent = "build-worker" if wrapper.endswith("worker") else "impl-validator"
            result = subprocess.run(
                [
                    str(ROOT / "scripts" / wrapper), agent,
                    "--prompt-file", str(prompt),
                    "--project-root", str(project),
                    "--helper", str(helper),
                ],
                capture_output=True, env=env, text=True, cwd=project, timeout=60,
            )
            logs = {
                path.name: path.read_text(encoding="utf-8")
                for path in (project / ".dcness-work" / "headless-logs").rglob("*")
                if path.is_file()
            }
            prose = tmp / "prose.md"
            return {
                "rc": result.returncode,
                "output": result.stdout + result.stderr,
                "logs": logs,
                "prose": prose.read_text(encoding="utf-8") if prose.exists() else "",
                "prompt": (tmp / "prompt-capture.md").read_text(encoding="utf-8"),
                "config": (main / "local.properties").read_text(encoding="utf-8"),
                "built": (project / "build.out").exists(),
            }

    def _assert_no_secret(self, run: dict) -> None:
        for name, text in run["logs"].items():
            if name.endswith(".jsonl"):
                for line in text.splitlines():
                    json.loads(line)
            elif name.endswith(".json"):
                json.loads(text)
        saved = "\n".join([*run["logs"].values(), run["prose"], run["output"]])
        for secret in (FAKE_KEY, FAKE_TOKEN, json.dumps(FAKE_TOKEN)[1:-1]):
            self.assertNotIn(secret, saved)
        self.assertNotIn(f"storePassword={SHORT_PASSWORD}", saved)
        self.assertNotIn(FAKE_KEY[len(FAKE_KEY) // 2:], saved)

    def test_printed_local_config_leaves_no_secret_in_logs_or_report(self) -> None:
        for wrapper in (
            "dcness-codex-worker",
            "dcness-claude-worker",
            "dcness-codex-validator",
            "dcness-claude-validator",
        ):
            with self.subTest(wrapper=wrapper):
                run = self._run(wrapper)
                self.assertEqual(run["rc"], 0, run["output"])
                self.assertTrue(run["logs"])
                self._assert_no_secret(run)
                logs = "\n".join(run["logs"].values())
                # 진단에 필요한 항목 이름과 비밀이 아닌 값은 남는다.
                for kept in ("GEMINI_API_KEY=", "sdk.dir=/opt/android-sdk", "gemini-model-name"):
                    self.assertIn(kept, logs)
                self.assertIn("결론: PASS", run["prose"])

    def test_log_is_redacted_when_the_run_fails_or_times_out(self) -> None:
        for wrapper in (
            "dcness-codex-worker",
            "dcness-claude-worker",
            "dcness-codex-validator",
            "dcness-claude-validator",
        ):
            for ending, timeout in (("exit 3", "50"), ("exec sleep 60", "4")):
                with self.subTest(wrapper=wrapper, ending=ending):
                    run = self._run(
                        wrapper, body=f"cat local.properties\n{ending}", timeout=timeout
                    )
                    self.assertNotEqual(run["rc"], 0)
                    self.assertIn("GEMINI_API_KEY=", "\n".join(run["logs"].values()))
                    self._assert_no_secret(run)

    def test_permission_receipt_written_by_the_worker_has_no_secret(self) -> None:
        run = self._run(
            "dcness-codex-worker",
            body=f'echo "GET http://x/?k={FAKE_KEY} socket: Operation not permitted"',
            conclusion="VALIDATION_BLOCKED",
        )
        receipts = [text for name, text in run["logs"].items() if name.endswith(".json")]
        self.assertEqual(len(receipts), 1, run["output"])
        self.assertIn("<redacted:GEMINI_API_KEY>", receipts[0])
        self._assert_no_secret(run)

    def test_secret_read_from_the_main_checkout_is_redacted(self) -> None:
        run = self._run(
            "dcness-codex-worker", body='cat "$MAIN_ROOT/local.properties"', linked=True
        )
        self.assertEqual(run["rc"], 0, run["output"])
        self._assert_no_secret(run)

    def test_build_that_needs_the_local_config_still_runs(self) -> None:
        run = self._run("dcness-codex-worker", body="cat local.properties\nsh build.sh || exit 9")
        self.assertEqual(run["rc"], 0, run["output"])
        self.assertTrue(run["built"])
        self.assertIn("BUILD-OK", "\n".join(run["logs"].values()))
        self.assertEqual(run["config"], PROPERTIES)

    def test_worker_prompt_always_forbids_printing_secret_files(self) -> None:
        for wrapper in ("dcness-codex-worker", "dcness-claude-worker"):
            with self.subTest(wrapper=wrapper):
                prompt = self._run(wrapper)["prompt"]
                self.assertNotIn("비밀", prompt.split("BEGIN CALLER PROMPT")[1])
                self.assertIn("비밀값이 들 수 있는 설정 파일의 내용은 출력하지 않는다", prompt)

    def test_only_secret_entries_of_untracked_config_are_collected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            (root / "fn").mkdir()
            (root / "messages.properties").write_text("login.password=비밀번호를 입력하세요\n")
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            (root / ".gitignore").write_text(".env\n")
            (root / "fn" / ".env").write_text(
                "export SERVICE_ROLE_KEY='abc 123 def'  # prod\n"
                "DATABASE_URL=postgres://u:pw-12345@db/x\n"
                "MODE=production\nEMPTY_KEY=\n"
            )
            # 통째로 무시되는 폴더 안의 설정 파일은 찾고, 빌드 산출물의 문구 파일은 뺀다.
            for name, text in (
                ("secrets/.env", "API_TOKEN=folder-token-123\n"),
                ("build/res/messages.properties", "login.password=Enter your password\n"),
            ):
                (root / name).parent.mkdir(parents=True)
                (root / name).write_text(text)
            with (root / ".gitignore").open("a") as handle:
                handle.write("secrets/\nbuild/\n")
            entries = secret_entries([root])
            self.assertEqual(
                {name for name, _ in entries}, {"SERVICE_ROLE_KEY", "DATABASE_URL", "API_TOKEN"}
            )
            for entry in (
                ("SERVICE_ROLE_KEY", "abc 123 def"),
                ("DATABASE_URL", "postgres://u:pw-12345@db/x"),
                ("API_TOKEN", "folder-token-123"),
            ):
                self.assertIn(entry, entries)

    def test_every_supported_notation_is_removed_as_written_and_as_read(self) -> None:
        """(파일, 적힌 줄, 앱이 읽는 값). 로그에는 줄 전체가 나올 수도, 읽은 값만 나올 수도 있다."""
        cases = (
            (".env", "API_KEY=plain-123456789", "plain-123456789"),
            (".env", "API_KEY: plain-123456789", "plain-123456789"),
            (".env", "export API_KEY=plain-123456789 # prod", "plain-123456789"),
            (".env", 'API_KEY="quoted 123456789" # prod', "quoted 123456789"),
            (".env", r'API_KEY="a\"demo-123456789"', 'a"demo-123456789'),
            (".env", r"API_KEY='a\'demo-123456789'", "a'demo-123456789"),
            (".env", "API_KEY=`tick-123456789`", "tick-123456789"),
            (".env", "API_KEY='tail-123456789\\'", "tail-123456789\\"),
            (".env", r'API_KEY="line-1234\nnext-5678"', "line-1234\nnext-5678"),
            (".env", "# API_KEY=plain-123456789", "plain-123456789"),
            (".env", "\ufeffAPI_KEY=plain-123456789", "plain-123456789"),
            ("a.properties", "#api.key=plain-123456789", "plain-123456789"),
            ("a.xcconfig", "API_KEY[config=Debug] = plain-123456789", "plain-123456789"),
            ("a.xcconfig", "// API_KEY = plain-123456789", "plain-123456789"),
            ("a.properties", "api.key=plain-123456789", "plain-123456789"),
            ("a.properties", "api.key : plain-123456789", "plain-123456789"),
            ("a.properties", "api.key plain-123456789", "plain-123456789"),
            ("a.properties", "api.key\tplain-123456789", "plain-123456789"),
            ("a.properties", "api.key=abc-1234 #def-5678", "abc-1234 #def-5678"),
            ("a.properties", r"api.key=a\=b\:c-123456789", "a=b:c-123456789"),
            ("a.properties", r"api.key=\u0061bc-123456789", "abc-123456789"),
            ("a.properties", r"my\ api.key=plain-123456789", "plain-123456789"),
            ("a.properties", "storePassword android", None),
            ("a.xcconfig", "API_KEY = plain-123456789 // prod", "plain-123456789"),
        )
        for file_name, line, read in cases:
            with self.subTest(line=line), tempfile.TemporaryDirectory() as td:
                root = Path(td)
                subprocess.run(["git", "init", "-q"], cwd=root, check=True)
                (root / file_name).write_text(line + "\n", encoding="utf-8")
                entries = secret_entries([root])
                shown = [line] if read is None else [line, f"read: {read}", json.dumps(read)]
                text = redact_text("\n".join(shown), entries)
                for part in ("123456789", "1234", "5678", "android"):
                    self.assertNotIn(part, text)
                self.assertEqual(text.count("<redacted:"), len(shown))

    def test_event_log_stays_valid_json_and_keeps_unrelated_events(self) -> None:
        entries = {("TOKEN", "12345678"), ("DB_PASSWORD", "android")}
        lines = [
            json.dumps({"data": 12345678, "ms": 123456789, "ok": True}),
            json.dumps({"DB_PASSWORD": "android", "os": "android"}),
            json.dumps({"content": '{"DB_PASSWORD": "android"} on android'}),
            '{"spacing":   "kept"}',
        ]
        events = [
            json.loads(line) for line in redact_events("\n".join(lines), entries).splitlines()
        ]
        self.assertEqual(events[0], {"data": "<redacted:TOKEN>", "ms": 123456789, "ok": True})
        self.assertEqual(events[1], {"DB_PASSWORD": "<redacted:DB_PASSWORD>", "os": "android"})
        self.assertEqual(
            events[2], {"content": '{"DB_PASSWORD": "<redacted:DB_PASSWORD>"} on android'}
        )
        self.assertTrue(redact_events("\n".join(lines), entries).endswith(lines[3]))

    def test_value_split_over_stream_fragments_is_removed_without_a_final_message(self) -> None:
        def fragment(index: int, text: str) -> str:
            delta = {"type": "text_delta", "text": text}
            return json.dumps(
                {
                    "type": "stream_event",
                    "event": {"type": "content_block_delta", "index": index, "delta": delta},
                }
            )

        half = len(FAKE_KEY) // 2
        lines = [
            fragment(0, "키는 " + FAKE_KEY[:half]),
            fragment(1, "무관한 블록"),
            fragment(0, FAKE_KEY[half:] + " 입니다"),
        ]
        output = redact_events("\n".join(lines) + "\n", {("KEY", FAKE_KEY)})
        texts = [json.loads(line)["event"]["delta"]["text"] for line in output.splitlines()]
        self.assertEqual(texts, ["키는 <redacted:KEY> 입니다", "무관한 블록", ""])

    def test_streamed_tool_input_stays_valid_json_wherever_it_is_split(self) -> None:
        entries = {("TOKEN", "12345678"), ("DB_PASSWORD", "android")}
        source = '{"timeout": 123456789, "id": 12345678, "pattern": "android", "cmd": "a 12345678"}'
        for cut in range(1, len(source)):
            lines = [
                json.dumps(
                    {
                        "type": "stream_event",
                        "event": {
                            "type": "content_block_delta",
                            "index": 0,
                            "delta": {"type": "input_json_delta", "partial_json": part},
                        },
                    }
                )
                for part in (source[:cut], source[cut:])
            ]
            output = redact_events("\n".join(lines), entries).splitlines()
            joined = "".join(json.loads(line)["event"]["delta"]["partial_json"] for line in output)
            self.assertEqual(
                json.loads(joined),
                {
                    "timeout": 123456789,
                    "id": "<redacted:TOKEN>",
                    "pattern": "android",
                    "cmd": "a <redacted:TOKEN>",
                },
            )

    def test_short_quoted_password_does_not_remove_the_same_plain_word(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            (root / ".env").write_text('DB_PASSWORD="android"\n')
            text = redact_text('{"pattern":"android"} DB_PASSWORD="android"', secret_entries([root]))
            self.assertEqual(text, '{"pattern":"android"} DB_PASSWORD="<redacted:DB_PASSWORD>"')

    def test_permission_receipt_evidence_has_no_secret(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            (root / ".env").write_text(f"API_KEY={FAKE_KEY}\n")
            prose = root / "prose.md"
            prose.write_text("막혔습니다.\n\n결론: VALIDATION_BLOCKED\n")
            log = root / "raw.log"
            log.write_text(f"GET http://x/?k={FAKE_KEY} socket: Operation not permitted\n")
            receipt = root / "receipt.json"
            record_permission_required(
                prose_path=prose, raw_log_path=log, project_root=root, receipt_path=receipt
            )
            saved = receipt.read_text()
            self.assertIn("Operation not permitted", saved)
            self.assertIn("<redacted:API_KEY>", saved)
            self.assertNotIn(FAKE_KEY, saved)


if __name__ == "__main__":
    unittest.main()
