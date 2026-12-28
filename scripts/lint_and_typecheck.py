#!/usr/bin/env python3
"""Static lint, signature typecheck, JS syntax, and zero-slop UI verifier.

Runs offline using Python AST + `node --check` + declarative rules in
`config/design_tokens.json` and `config/multimodal.json`.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from verify_init import _validate_against_json_schema  # noqa: E402


def check_python_lint_and_annotations(root: Path) -> list[str]:
    errors: list[str] = []
    pkg_dir = root / "src" / "refold_grid"
    model_re = re.compile(r'["\']gemini-(?:\d|helium|pro|flash|live|ultra)')

    for py_file in sorted(pkg_dir.glob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=str(py_file))
        except SyntaxError as exc:
            errors.append(f"{py_file.name}: SyntaxError: {exc}")
            continue

        if model_re.search(source):
            errors.append(f"{py_file.name}: hardcoded Gemini model string")

        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                errors.append(f"{py_file.name}:{node.lineno}: bare 'except:' is forbidden")
            if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
                errors.append(f"{py_file.name}:{node.lineno}: wildcard star-import is forbidden")
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Enforce return type and parameter annotations on all public functions/methods
                is_public = not node.name.startswith("_") or node.name == "__init__"
                if is_public and node.returns is None:
                    errors.append(
                        f"{py_file.name}:{node.lineno}: missing return type annotation on {node.name}()"
                    )
                for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
                    if arg.arg in {"self", "cls"}:
                        continue
                    if is_public and arg.annotation is None:
                        errors.append(
                            f"{py_file.name}:{node.lineno}: missing type annotation for arg {arg.arg!r} in {node.name}()"
                        )
                for default in [*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)]:
                    if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                        errors.append(
                            f"{py_file.name}:{node.lineno}: mutable default argument in {node.name}()"
                        )
    return errors


def check_ui_zero_slop_and_js_syntax(root: Path) -> list[str]:
    errors: list[str] = []

    # Validate design_tokens.json and multimodal.json against their schemas
    for cfg_name, schema_name in (
        ("design_tokens.json", "design_tokens.schema.json"),
        ("multimodal.json", "multimodal.schema.json"),
    ):
        cfg = json.loads((root / "config" / cfg_name).read_text(encoding="utf-8"))
        schema = json.loads((root / "config" / schema_name).read_text(encoding="utf-8"))
        errors.extend(_validate_against_json_schema(cfg, schema, schema, f"config/{cfg_name}"))

    tokens = json.loads((root / "config" / "design_tokens.json").read_text(encoding="utf-8"))
    lint_rules = tokens["zero_slop_lint_rules"]
    ui_dir = root / "src" / "refold_grid" / "ui"

    css_text = (ui_dir / "workbench.css").read_text(encoding="utf-8")
    html_text = (ui_dir / "index.html").read_text(encoding="utf-8")
    js_text = (ui_dir / "workbench.js").read_text(encoding="utf-8")

    # Strip CSS comments before checking forbidden CSS tokens
    css_code = re.sub(r"/\*[\s\S]*?\*/", "", css_text)
    for bad_css in lint_rules["forbidden_css_substrings"]:
        if bad_css in css_code:
            errors.append(f"workbench.css: forbidden decorative CSS token {bad_css!r}")

    combined_ui = "\n".join((html_text, css_code, js_text))
    for bad_copy in lint_rules["forbidden_ui_substrings"]:
        if bad_copy in combined_ui:
            errors.append(f"ui/: forbidden marketing or hardcoded demo substring {bad_copy!r}")

    for req_a11y in lint_rules["required_a11y_tokens"]:
        if req_a11y not in combined_ui:
            errors.append(f"ui/: missing required accessibility/tabular token {req_a11y!r}")

    node_bin = shutil.which("node")
    if node_bin is None:
        errors.append("node binary not found for JS syntax verification")
    else:
        proc = subprocess.run(
            [node_bin, "--check", str(ui_dir / "workbench.js")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            errors.append(f"node --check workbench.js failed: {(proc.stderr or '').strip()}")

    return errors


def main() -> int:
    py_errs = check_python_lint_and_annotations(REPO_ROOT)
    ui_errs = check_ui_zero_slop_and_js_syntax(REPO_ROOT)
    all_errs = [*py_errs, *ui_errs]

    if all_errs:
        for err in all_errs:
            print(f"  FAIL  {err}", file=sys.stderr)
        print(f"\nLint & Typecheck: FAIL ({len(all_errs)} issue(s))", file=sys.stderr)
        return 1

    print("  PASS  python_ast_lint_and_public_type_annotations (src/refold_grid/*.py)")
    print("  PASS  design_tokens.json & multimodal.json schema validation")
    print("  PASS  ui_zero_slop_and_a11y_rules (tabular-nums, focus-visible, reduced-motion, aria-live)")
    print("  PASS  node --check src/refold_grid/ui/workbench.js (exit_code=0)")
    print("\nLint & Typecheck: PASS (0 errors)")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    raise SystemExit(main())
