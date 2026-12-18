"""Deterministic guard-efficacy eval runner contract tests.

The runner itself exercises hook/function behavior without an LLM. These tests
keep the command shape and required coverage categories stable.
"""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "evals" / "guard_efficacy.py"


class GuardEfficacyEvalContractTests(unittest.TestCase):
    def test_runner_reports_required_categories_without_llm(self) -> None:
        self.assertTrue(RUNNER.is_file())

        result = subprocess.run(
            ["python3.11", str(RUNNER), "--json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

        report = json.loads(result.stdout)
        self.assertEqual(report["total"]["failed"], 0)
        self.assertGreater(report["total"]["passed"], 0)

        categories = set(report["categories"])
        for category in (
            "file-boundary",
            "read-boundary",
            "bash-mutation",
            "mcp-mutation",
            "pr-precheck",
            "order-gate",
            "tdd-guard",
            "provider-agnostic-order-gate",
            "provider-agnostic-tdd",
            "known-bypass-boundary",
            "stop-hook",
        ):
            with self.subTest(category=category):
                self.assertIn(category, categories)
                self.assertGreater(report["categories"][category]["passed"], 0)

        case_ids = {case["id"] for case in report["cases"]}
        for case_id in (
            "file_boundary_blocks_infra",
            "file_boundary_allows_exact_impl_task_scope",
            "file_boundary_task_scope_cannot_open_infra",
            "read_boundary_allows_own_agent_instructions",
            "read_boundary_allows_project_harness_state",
            "read_boundary_blocks_designer_source",
            "file_boundary_blocks_dot_claude_write",
            "file_boundary_allows_validator_temp_dir_write",
            "file_boundary_blocks_validator_project_source",
            "bash_mutation_blocks_git_push",
            "mcp_mutation_blocks_pr_merge",
            "order_gate_allows_hook_owned_mode_less_step",
            "order_gate_blocks_blank_current_agent",
            "order_gate_blocks_staged_result",
            "order_gate_blocks_missing_step_counter",
            "order_gate_blocks_logged_stale_step",
            "order_gate_allows_matching_design_step",
            "stop_hook_keeps_run_open_without_block_after_middle_step",
            "stop_hook_reminds_without_ending_after_terminal_pass",
            "begin_step_blocks_build_worker_without_design_artifact",
            "begin_step_allows_impl_validator_after_build_worker_output",
            "begin_step_allows_impl_validator_after_mode_pass",
            "tdd_guard_blocks_impl_without_test",
            "tdd_guard_blocks_bash_write_without_test",
            "headless_tdd_blocks_worker_success_without_test",
        ):
            with self.subTest(case_id=case_id):
                self.assertIn(case_id, case_ids)

    def test_runner_is_documented_in_eval_readme(self) -> None:
        readme = (ROOT / "evals" / "README.md").read_text(encoding="utf-8")
        self.assertIn("python3 evals/guard_efficacy.py", readme)
        self.assertIn("결정적 guard-efficacy", readme)


if __name__ == "__main__":
    unittest.main()
