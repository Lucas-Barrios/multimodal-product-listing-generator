"""The deterministic offline evaluation command."""

from __future__ import annotations

import json

from product_generator.evaluation import (
    HUMAN_REVIEW_DIMENSIONS,
    build_review_template,
    evaluate,
    main,
)


class TestEvaluate:
    def test_reports_deterministic_quality_for_the_fixture_set(self, tmp_path):
        report = evaluate(num_products=3, output_path=tmp_path / "run.json")
        aggregate = report["deterministic_quality"]["aggregate"]
        assert report["mode"] == "mock"
        assert aggregate["listings"] == 3
        assert aggregate["passed"] == 3
        assert aggregate["pass_rate"] == 1.0

    def test_labels_mock_results_and_does_not_claim_production_performance(self, tmp_path):
        report = evaluate(num_products=1, output_path=tmp_path / "run.json")
        assert "NOT live API" in report["caveat"]
        assert "not billing data" in report["operational"]["note"]

    def test_declares_no_human_labelled_dataset(self, tmp_path):
        report = evaluate(num_products=1, output_path=tmp_path / "run.json")
        human = report["human_review"]
        assert human["labelled_dataset_available"] is False
        assert list(human["dimensions"]) == list(HUMAN_REVIEW_DIMENSIONS)

    def test_review_template_is_blank_not_scored(self, tmp_path):
        report = evaluate(num_products=2, output_path=tmp_path / "run.json")
        template = report["human_review"]["template"]
        assert len(template) == 2
        assert all(score is None for entry in template for score in entry["scores"].values())

    def test_template_skips_failed_records(self):
        assert build_review_template([{"status": "error", "id": 1}]) == []


class TestEvaluateCli:
    def test_writes_a_report_and_exits_zero(self, tmp_path, capsys):
        report_path = tmp_path / "report.json"
        code = main(["--report", str(report_path), "--num-products", "2"])
        assert code == 0
        payload = json.loads(report_path.read_text())
        assert payload["deterministic_quality"]["aggregate"]["passed"] == 2
        assert "Deterministic evaluation" in capsys.readouterr().out

    def test_rejects_invalid_product_count(self, capsys):
        assert main(["--num-products", "0"]) == 2
        assert "--num-products" in capsys.readouterr().err

    def test_rejects_missing_input(self, capsys):
        assert main(["--input", "nope.json"]) == 2
        assert "not found" in capsys.readouterr().err
