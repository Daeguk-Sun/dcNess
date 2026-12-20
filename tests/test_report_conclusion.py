"""Progress decisions use explicit report lines only."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness.report_conclusion import parse_report


class ReportConclusionTests(unittest.TestCase):
    def test_body_is_never_a_verdict(self):
        for body in ('PASS 아님 — FAIL', '검증 결과는 TESTS_FAIL입니다.', 'MUST FIX 없음'):
            with self.subTest(body=body):
                result = parse_report(body + '\n결론: PASS\nMUST FIX: 0')
                self.assertEqual(result.conclusion, 'PASS')
                self.assertEqual(result.must_fix_count, 0)
                self.assertEqual(result.error, '')

    def test_missing_and_malformed(self):
        for prose, error in [('PASS', '결론 줄 없음'), ('결론: UNKNOWN', '결론 줄 형식 오류'),
                             ('결론: PASS 설명', '결론 줄 형식 오류'),
                             ('**결론: PASS**', '결론 줄 형식 오류')]:
            with self.subTest(prose=prose):
                result = parse_report(prose)
                self.assertEqual(result.conclusion, '')
                self.assertIn(error, result.error)

    def test_last_line_and_whitespace(self):
        self.assertEqual(parse_report('결론: FAIL\n  결론: PASS  \n설명').conclusion, 'PASS')
        self.assertIn('형식 오류', parse_report('결론: PASS\n결론: INVALID').error)

    def test_counts(self):
        for value in ('-1', '없음', '0개', '1.5'):
            self.assertIn('MUST FIX 줄 형식 오류', parse_report('결론: PASS\nMUST FIX: ' + value).error)
        self.assertIn('MUST FIX 줄 없음', parse_report('결론: PASS', require_must_fix=True).error)
        self.assertEqual(parse_report('결론: FAIL\nMUST FIX: 2\nMUST FIX: 1').must_fix_count, 1)

    def test_last_decorated_declaration_is_rejected(self):
        for label, value in (('결론', 'FAIL'), ('MUST FIX', '2')):
            for template in ('**{label}**: {value}', '__{label}__: {value}',
                             '`{label}: {value}`', '- **{label}**: {value}',
                             '# {label}: {value}', '> {label}: {value}',
                             '+ {label}: {value}', '_{label}_: {value}',
                             '{label}： {value}', '**{label}** ： {value}',
                             ' \t> __{label}__\t: {value} '):
                raw = template.format(label=label, value=value)
                with self.subTest(raw=raw):
                    result = parse_report('결론: PASS\nMUST FIX: 0\n' + raw)
                    self.assertEqual(result.conclusion, '')
                    self.assertEqual(result.error, f'{label} 줄 형식 오류: {raw.strip()}')

    def test_declaration_candidates_require_label_followed_by_colon(self):
        result = parse_report('결론: PASS\nMUST FIX: 0\n'
                              '**결론적으로**: 설명\n결론적으로 통과했다.\n'
                              '- **MUST FIX 원인**: 설명')
        self.assertEqual(result.conclusion, 'PASS')
        self.assertEqual(result.must_fix_count, 0)
        self.assertEqual(result.error, '')

    def test_receipt_rejects_missing_and_malformed_contract(self):
        from harness.ledger import build_receipt
        for prose in ("PASS", "결론: UNKNOWN", "결론: PASS\nMUST FIX: 없음"):
            with self.subTest(prose=prose), self.assertRaisesRegex(ValueError, "줄"):
                build_receipt("impl-validator", None, "PROSE_LOGGED", prose, "/tmp/report.md")

    def test_body_after_conclusion_is_free(self):
        result = parse_report("결론: FAIL\nMUST FIX: 1\n결론은 본문에서 설명한다.\nMUST FIX 원인은 아래와 같다.")
        self.assertEqual(result.conclusion, "FAIL")
        self.assertEqual(result.must_fix_count, 1)

    def test_agent_enums_and_required_count(self):
        self.assertIn('형식 오류', parse_report('결론: UX_FLOW_READY', agent='build-worker').error)
        self.assertIn('MUST FIX 줄 없음', parse_report('결론: PASS', agent='impl-validator').error)
        self.assertEqual(parse_report('결론: VALIDATION_BLOCKED', agent='build-worker').error, '')

    def test_positive_count_after_rework_is_not_a_citation(self):
        from harness.run_review import unresolved_must_fix_flags
        rounds = [('impl-validator', None, True, 'FAIL'),
                  ('build-worker', None, False, 'PASS'),
                  ('impl-validator', None, True, 'PASS')]
        self.assertEqual(unresolved_must_fix_flags(rounds), [True, False, True])
        rounds[-1] = ('impl-validator', None, False, 'PASS')
        self.assertEqual(unresolved_must_fix_flags(rounds), [False, False, False])

    def test_stop_rejects_legacy_report(self):
        import json
        from contextlib import redirect_stdout
        from io import StringIO
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from harness.hooks import _holds_auto_end_run
        with TemporaryDirectory() as directory:
            Path(directory, 'build-worker.md').write_text('PASS', encoding='utf-8')
            output = StringIO()
            with patch('harness.hooks._close_validation_sequence_status', return_value=None), \
                 patch('harness.ledger.read_step_completed', return_value=[]), redirect_stdout(output):
                held = _holds_auto_end_run(sid='sid', rid='rid', slot={'run_dir': directory},
                                          active={}, last_agent='build-worker', last_mode=None,
                                          base_dir=Path(directory))
            self.assertTrue(held)
            self.assertIn('결론 줄 없음', json.loads(output.getvalue())['reason'])

    def test_every_allowed_enum_and_agent_guidance(self):
        from harness.report_conclusion import CONCLUSIONS, AGENT_CONCLUSIONS
        for enum in CONCLUSIONS:
            self.assertEqual(parse_report('결론: ' + enum).conclusion, enum)
        root = Path(__file__).resolve().parents[1]
        for agent in AGENT_CONCLUSIONS:
            for path in (root / 'agents' / f'{agent}.md',
                         root / 'docs/plugin/agents' / agent / f'{agent}-agent.md'):
                self.assertIn('보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다', path.read_text())
        for path in (root / 'codex/skills').glob('*/SKILL.md'):
            self.assertIn('보고 끝에 별도 줄 `결론: <ENUM>`을 쓴다', path.read_text())

    def test_consumers_share_parser(self):
        root = Path(__file__).resolve().parents[1]
        for name in ('harness/hooks.py', 'harness/session_state.py',
                     'harness/session_state_cli_finalize.py', 'harness/ledger.py',
                     'harness/run_review.py', 'harness/codex_sandbox_permission.py',
                     'scripts/dcness-implementation-chain', 'scripts/lib/headless_context.sh'):
            with self.subTest(name=name):
                source = (root / name).read_text()
                self.assertIn('from harness.report_conclusion import', source)
                self.assertRegex(source, r'\b(?:parse_report|conclusion_enum)\(')


class HeadlessReportContractTests(unittest.TestCase):
    def test_invalid_reports_do_not_reach_end_step_even_when_degraded(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            prose = Path(directory) / 'report.md'
            for agent, body, diagnostic in (
                ('build-worker', 'PASS', '결론 줄 없음'),
                ('build-worker', '결론: UNKNOWN', '결론 줄 형식 오류'),
                ('build-worker', '결론: ESCALATE', '결론 줄 형식 오류'),
                ('impl-validator', '결론: PASS', 'MUST FIX 줄 없음'),
            ):
                prose.write_text(body, encoding='utf-8')
                for degraded in ('0', '1'):
                    with self.subTest(agent=agent, body=body, degraded=degraded):
                        result = subprocess.run(
                            ['bash', '-c',
                             'source "$1/lib/headless_context.sh"; '
                             'SCRIPT_DIR="$1"; '
                             'dcness_record_end_step test test /nonexistent-helper '
                             '"$2" "" "$3" "$4"',
                             'bash', str(root / 'scripts'), agent, str(prose),
                             str(Path(directory) / 'raw.log')],
                            env={**os.environ, 'DCNESS_HEADLESS_CONTEXT_DEGRADED': degraded},
                            capture_output=True, text=True, check=False,
                        )
                        self.assertEqual(result.returncode, 76, result.stderr)
                        self.assertIn(diagnostic, result.stderr)
                        self.assertNotIn('nonexistent-helper', result.stderr)

    def test_record_failure_preserves_findings_and_error_status(self):
        scripts = Path(__file__).resolve().parents[1] / "scripts"
        with tempfile.TemporaryDirectory() as directory:
            prose = Path(directory) / "report.md"
            report = "검증 근거\n결론: FAIL\nMUST FIX: 1\n"
            prose.write_text(report, encoding="utf-8")
            result = subprocess.run(
                ["bash", "-c",
                 'source "$1/lib/headless_context.sh"; SCRIPT_DIR="$1"; '
                 'failed_save() { return 42; }; '
                 'dcness_record_end_step test codex-headless failed_save impl-validator "" "$2" "$3"',
                 "bash", scripts, prose, Path(directory) / "raw.log"],
                env={**os.environ, "DCNESS_HEADLESS_CONTEXT_DEGRADED": "0"},
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 42, result.stderr)
            self.assertIn(report, result.stderr)
            self.assertNotIn("PROSE_LOGGED", result.stdout)
