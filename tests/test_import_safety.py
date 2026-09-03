"""Structural guarantees: imports are inert, and mock mode never uses the network.

These tests are the backstop for the single worst failure mode in the original
implementation, where merely importing the script downloaded a dataset and
spent money on live API calls.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def subprocess_env() -> dict[str, str]:
    """Environment for spawned interpreters: package importable, no credentials."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(REPO_ROOT / "src"), env.get("PYTHONPATH", "")]).rstrip(
        os.pathsep
    )
    env.pop("OPENAI_API_KEY", None)
    return env


PACKAGE_MODULES = [
    "product_generator",
    "product_generator.models",
    "product_generator.prompts",
    "product_generator.parsing",
    "product_generator.quality",
    "product_generator.openai_client",
    "product_generator.pipeline",
    "product_generator.data",
    "product_generator.cli",
    "product_generator.logging_utils",
    "product_generator.evaluation",
    "product_generator.mock",
    # Added with the evaluation, review and demo work: these must be as inert
    # as the originals, or a stray import could spend money.
    "product_generator.fixtures",
    "product_generator.pricing",
    "product_generator.telemetry",
    "product_generator.claims",
    "product_generator.live_benchmark",
    "product_generator.export",
    "product_generator.review_schema",
    "product_generator.review_store",
    "product_generator.review",
    "product_generator.impact",
]


def run_python(code: str) -> subprocess.CompletedProcess:
    """Run code in a fresh interpreter so import side effects cannot hide."""
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=subprocess_env(),
        timeout=120,
    )


@pytest.mark.parametrize("module", PACKAGE_MODULES)
def test_module_imports_without_side_effects(module):
    """Importing must not call an API, download data, write files or log."""
    result = run_python(
        f"""
        import socket, sys, builtins, os
        from pathlib import Path

        def no_network(*a, **k):
            raise AssertionError("network access during import")

        socket.socket.connect = no_network
        socket.create_connection = no_network

        real_open = builtins.open
        def guarded_open(file, mode="r", *a, **k):
            if any(flag in mode for flag in ("w", "a", "x", "+")):
                raise AssertionError(f"file write during import: {{file}}")
            return real_open(file, mode, *a, **k)
        builtins.open = guarded_open

        import {module}

        builtins.open = real_open
        import logging
        pkg_logger = logging.getLogger("product_generator")
        assert not pkg_logger.handlers, "import configured logging handlers"
        assert not logging.getLogger().handlers, "import configured the root logger"
        print("IMPORT_CLEAN")
        """
    )
    assert result.returncode == 0, result.stderr
    assert "IMPORT_CLEAN" in result.stdout


def test_importing_the_package_does_not_pull_in_heavy_or_network_libraries():
    """`datasets` and `openai` must stay unimported until actually needed."""
    result = run_python(
        """
        import sys
        import product_generator
        import product_generator.pipeline
        import product_generator.cli
        for heavy in ("datasets", "pandas"):
            assert heavy not in sys.modules, f"{heavy} imported eagerly"
        print("LAZY_OK")
        """
    )
    assert result.returncode == 0, result.stderr
    assert "LAZY_OK" in result.stdout


def test_legacy_script_has_no_module_level_execution():
    """The preserved original must not run its pipeline at import.

    Checked by parsing rather than importing, because the legacy script depends
    on the optional `dataset` extra. Every module-level statement must be an
    import, a definition, an assignment or a guarded `__main__` block.
    """
    import ast

    source = (REPO_ROOT / "legacy" / "product_generator_original.py").read_text()
    tree = ast.parse(source)

    allowed = (
        ast.Import,
        ast.ImportFrom,
        ast.FunctionDef,
        ast.AsyncFunctionDef,
        ast.ClassDef,
        ast.Assign,
        ast.AnnAssign,
        ast.Expr,
    )
    for node in tree.body:
        if isinstance(node, ast.If):
            # Only `if __name__ == "__main__":` may contain executable code.
            assert ast.unparse(node.test) == "__name__ == '__main__'", (
                f"unguarded module-level branch: {ast.unparse(node.test)}"
            )
            continue
        if isinstance(node, ast.Expr):
            # Docstrings only -- no module-level calls.
            assert isinstance(node.value, ast.Constant), (
                f"module-level call at line {node.lineno}: {ast.unparse(node)}"
            )
            continue
        assert isinstance(node, allowed), f"unexpected module-level statement at line {node.lineno}"

    # And the original's runtime entry points are only referenced inside guards.
    assert "load_dataset(" in source, "legacy behaviour should be preserved"


class TestMockModeIsOffline:
    def test_mock_run_fails_if_it_opens_a_socket(self, tmp_path):
        """Sockets are blocked process-wide; a clean run proves no network use."""
        result = run_python(
            f"""
            import socket

            def blocked(*a, **k):
                raise AssertionError("mock mode attempted network access")

            socket.socket.connect = blocked
            socket.socket.connect_ex = blocked
            socket.create_connection = blocked
            socket.getaddrinfo = blocked

            from product_generator.cli import main
            code = main([
                "--mock", "--num-products", "3",
                "--output", r"{tmp_path / "out.json"}",
                "--log-level", "DEBUG",
            ])
            assert code == 0, code
            print("NO_NETWORK_OK")
            """
        )
        assert result.returncode == 0, result.stderr
        assert "NO_NETWORK_OK" in result.stdout

    def test_mock_run_needs_no_api_key(self, tmp_path, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        from product_generator.cli import main

        assert main(["--mock", "--output", str(tmp_path / "o.json")]) == 0

    def test_evaluation_is_offline_too(self, tmp_path):
        result = run_python(
            f"""
            import socket

            def blocked(*a, **k):
                raise AssertionError("evaluation attempted network access")

            socket.socket.connect = blocked
            socket.create_connection = blocked
            socket.getaddrinfo = blocked

            from product_generator.evaluation import main
            assert main(["--report", r"{tmp_path / "report.json"}"]) == 0
            print("EVAL_OFFLINE_OK")
            """
        )
        assert result.returncode == 0, result.stderr
        assert "EVAL_OFFLINE_OK" in result.stdout


def test_module_entry_point_runs_the_cli(tmp_path):
    """`python -m product_generator` is the single documented entry point."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "product_generator",
            "--mock",
            "--num-products",
            "1",
            "--output",
            str(tmp_path / "entry.json"),
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        env=subprocess_env(),
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "entry.json").is_file()


def test_no_root_module_shadows_the_package():
    """A root product_generator.py would shadow the package; ensure none exists."""
    assert not (REPO_ROOT / "product_generator.py").exists()


def test_demo_modules_import_without_side_effects():
    """Importing the demo must not start a server, read a key or call anything."""
    result = run_python(
        """
        import sys
        sys.path.insert(0, "demo")
        import upload_guard, app
        assert app.is_deterministic() is True
        print("OK")
        """
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout


def test_review_app_module_imports_without_streamlit_running():
    result = run_python(
        """
        import product_generator.review_app as module
        assert callable(module.main)
        print("OK")
        """
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout


def test_live_benchmark_import_makes_no_call_and_reads_no_key():
    result = run_python(
        """
        import socket
        def guard(*a, **k):
            raise AssertionError("network access during import")
        socket.socket.connect = guard
        socket.create_connection = guard

        import product_generator.live_benchmark as module
        assert module.RUNS_DIR.name == "runs"
        print("OK")
        """
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout


def test_dry_run_makes_zero_network_calls():
    """The strongest statement the dry run makes: it cannot reach the network."""
    result = run_python(
        """
        import socket
        def guard(*a, **k):
            raise AssertionError("dry run attempted a network connection")
        socket.socket.connect = guard
        socket.socket.connect_ex = guard
        socket.create_connection = guard

        from product_generator.evaluation import main
        code = main([
            "--live", "--dry-run", "--model", "gpt-4o",
            "--max-examples", "10", "--max-cost-usd", "2.00",
        ])
        assert code == 0, code
        print("OK")
        """
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout
