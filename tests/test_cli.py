"""CLI argument validation, exit codes and console output."""

from __future__ import annotations

import json

import pytest

from product_generator.cli import (
    EXIT_BAD_CONFIG,
    EXIT_FAILED_PRODUCTS,
    EXIT_OK,
    EXIT_RUNTIME_ERROR,
    build_parser,
    main,
    validate_args,
)


def parse(argv):
    return build_parser().parse_args(argv)


class TestArgumentValidation:
    def test_defaults_are_valid(self):
        assert validate_args(parse([])) == []

    @pytest.mark.parametrize(
        "argv,expected",
        [
            (["--num-products", "0"], "--num-products"),
            (["--price", "0"], "--price"),
            (["--price", "-1"], "--price"),
            (["--max-retries", "0"], "--max-retries"),
            (["--timeout", "0"], "--timeout"),
            (["--request-delay", "-1"], "--request-delay"),
            (["--max-tokens", "0"], "--max-tokens"),
            (["--model", "  "], "--model"),
        ],
    )
    def test_invalid_values_are_reported(self, argv, expected):
        errors = validate_args(parse(argv))
        assert any(expected in message for message in errors)

    def test_missing_input_file_is_reported(self):
        errors = validate_args(parse(["--input", "does/not/exist.json"]))
        assert any("not found" in message for message in errors)

    def test_unknown_log_level_is_rejected_by_the_parser(self):
        with pytest.raises(SystemExit):
            parse(["--log-level", "LOUD"])


class TestExitCodes:
    def test_mock_run_exits_zero(self, tmp_path, capsys):
        code = main(["--mock", "--num-products", "2", "--output", str(tmp_path / "o.json")])
        assert code == EXIT_OK
        out = capsys.readouterr().out
        assert "mock (offline, deterministic)" in out
        assert "Quality passed   : 2/2" in out

    def test_invalid_config_exits_two(self, capsys):
        assert main(["--mock", "--num-products", "-3"]) == EXIT_BAD_CONFIG
        assert "--num-products" in capsys.readouterr().err

    def test_live_mode_without_a_key_exits_two(self, capsys, monkeypatch, tmp_path):
        """Live mode with no credential must fail fast, before any network use."""
        monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: None)
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.setattr(
            "product_generator.pipeline.load_products",
            lambda *a, **k: [],
        )
        code = main(["--output", str(tmp_path / "o.json")])
        assert code == EXIT_BAD_CONFIG
        assert "OPENAI_API_KEY" in capsys.readouterr().err

    def test_failed_products_exit_one(self, tmp_path, monkeypatch, capsys):
        from product_generator.pipeline import BatchResult

        monkeypatch.setattr(
            "product_generator.cli.run_pipeline",
            lambda **kwargs: BatchResult(
                records=[],
                summary={
                    "processed": 1,
                    "successful": 0,
                    "failed": 1,
                    "success_rate": 0.0,
                    "retry_rate": 0.0,
                    "mean_latency_seconds": None,
                    "total_tokens": None,
                    "total_estimated_cost_usd": None,
                    "quality": {"passed": 0, "listings": 0},
                },
            ),
        )
        assert main(["--mock", "--output", str(tmp_path / "o.json")]) == EXIT_FAILED_PRODUCTS
        assert "unavailable" in capsys.readouterr().out

    def test_unexpected_error_exits_three(self, tmp_path, monkeypatch, capsys):
        def explode(**kwargs):
            raise RuntimeError("disk on fire")

        monkeypatch.setattr("product_generator.cli.run_pipeline", explode)
        assert main(["--mock", "--output", str(tmp_path / "o.json")]) == EXIT_RUNTIME_ERROR
        assert "disk on fire" in capsys.readouterr().err


class TestCliOptions:
    def test_output_path_is_honoured(self, tmp_path):
        output = tmp_path / "custom" / "results.json"
        main(["--mock", "--num-products", "1", "--output", str(output)])
        assert len(json.loads(output.read_text())) == 1

    def test_price_override_reaches_the_prompt_path(self, tmp_path):
        output = tmp_path / "o.json"
        main(["--mock", "--num-products", "1", "--price", "12.34", "--output", str(output)])
        assert json.loads(output.read_text())[0]["status"] == "success"

    def test_explicit_input_fixture_is_accepted(self, tmp_path):
        from tests.conftest import FIXTURES

        code = main(
            [
                "--mock",
                "--num-products",
                "1",
                "--input",
                str(FIXTURES / "sample_products.json"),
                "--output",
                str(tmp_path / "o.json"),
            ]
        )
        assert code == EXIT_OK

    def test_quiet_suppresses_per_product_lines(self, tmp_path, capsys):
        main(["--mock", "--quiet", "--num-products", "2", "--output", str(tmp_path / "o.json")])
        out = capsys.readouterr().out
        assert "Processing:" not in out
        assert "Processed        : 2" in out

    def test_log_file_is_written(self, tmp_path):
        log_file = tmp_path / "run.log"
        main(
            [
                "--mock",
                "--num-products",
                "1",
                "--log-file",
                str(log_file),
                "--output",
                str(tmp_path / "o.json"),
            ]
        )
        assert log_file.is_file() and log_file.read_text()

    def test_version_flag_exits_cleanly(self):
        with pytest.raises(SystemExit) as exc:
            main(["--version"])
        assert exc.value.code == 0
