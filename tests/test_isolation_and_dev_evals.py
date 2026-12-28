"""AST runtime isolation audit & dev-only validator/eval suite tests."""

from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import run_offline_evals  # noqa: E402
import verify_init  # noqa: E402


class TestRuntimeIsolationAndZeroHardcoding(unittest.TestCase):
    def test_runtime_modules_never_import_dev_scripts_tests_or_swarm_helpers(self) -> None:
        forbidden_roots = {"scripts", "tests", "evals", "verify_init", "run_offline_evals", "xqcstack"}
        pkg_files = sorted((SRC_DIR / "refold_grid").glob("*.py"))
        self.assertGreaterEqual(len(pkg_files), 6)

        for py_file in pkg_files:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".", 1)[0]
                        self.assertNotIn(top, forbidden_roots, msg=f"{py_file.name} imports {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".", 1)[0]
                    self.assertNotIn(top, forbidden_roots, msg=f"{py_file.name} imports from {node.module}")

    def test_zero_hardcoded_model_strings_or_legacy_fields_in_runtime_source(self) -> None:
        model_literal_re = re.compile(r'["\']gemini-(?:\d|helium|pro|flash|live|ultra)')
        forbidden_tokens = (
            "2026-05-07",
            ".outputs",
            "generate_content(",
            "google-generativeai",
            "google-cloud-aiplatform",
            "exec(",
            "eval(",
            "shell=True",
        )
        for py_file in sorted((SRC_DIR / "refold_grid").glob("*.py")):
            text = py_file.read_text(encoding="utf-8")
            self.assertIsNone(
                model_literal_re.search(text),
                msg=f"Hardcoded Gemini model string detected in {py_file.name}",
            )
            for tok in forbidden_tokens:
                self.assertNotIn(tok, text, msg=f"Forbidden token {tok!r} in {py_file.name}")

    def test_dev_verify_init_and_offline_eval_suite_pass(self) -> None:
        self.assertEqual(verify_init.main(["--repo-root", str(REPO_ROOT)]), 0)
        ok, lines = run_offline_evals.run_suite(
            REPO_ROOT,
            REPO_ROOT / "evals" / "fixtures" / "phase1_traces.json",
        )
        self.assertTrue(ok, msg="\n".join(lines))
        self.assertGreaterEqual(len(lines), 4)


if __name__ == "__main__":
    unittest.main()
