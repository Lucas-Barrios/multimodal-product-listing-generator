"""The review CLI: summaries, exports and the no-Streamlit path."""

from __future__ import annotations

import json

import pytest

from product_generator.review import (
    EXIT_BAD_CONFIG,
    EXIT_OK,
    build_parser,
    launch_app,
    main,
    summarize_run,
)
from product_generator.review_store import ReviewStore


def _run_dir(tmp_path, claims=None):
    result = {
        "fixture_id": "f1",
        "listing_id": "l1",
        "listing": {"title": "t", "description": "d", "features": [], "keywords": ""},
        "claim_candidates": claims
        if claims is not None
        else [
            {
                "fixture_id": "f1",
                "listing_id": "l1",
                "claim_id": "c1",
                "claim_text": "Made from 100% cotton",
                "claim_type": "material",
                "review_status": "unreviewed",
            }
        ],
    }
    (tmp_path / "live_run.jsonl").write_text(json.dumps(result) + "\n")
    (tmp_path / "live_run_manifest.json").write_text(
        json.dumps({"run_id": "run_1", "model": "gpt-4o", "dataset_version": "v1"})
    )
    return tmp_path


def test_parser_requires_a_run_directory():
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


def test_missing_run_directory_is_rejected(tmp_path, capsys):
    assert main(["--run", str(tmp_path / "absent")]) == EXIT_BAD_CONFIG
    assert "not found" in capsys.readouterr().err


def test_summary_of_a_fresh_run_reports_nothing_measured(tmp_path, capsys):
    assert main(["--run", str(_run_dir(tmp_path)), "--summary"]) == EXIT_OK
    summary = json.loads(capsys.readouterr().out)
    assert summary["human_review"]["status"] == "not_measured"
    assert summary["hallucination"]["status"] == "not_measured"
    assert summary["run_id"] == "run_1"


def test_summary_reflects_real_reviews(tmp_path):
    run_dir = _run_dir(tmp_path)
    store = ReviewStore(run_dir)
    store.save_review(
        {
            "run_id": "run_1",
            "fixture_id": "f1",
            "listing_id": "l1",
            "reviewer_id": "rev_a",
            "scores": {"visual_accuracy": 4},
        }
    )
    store.save_claims(
        [
            {
                "fixture_id": "f1",
                "listing_id": "l1",
                "claim_id": "c1",
                "claim_text": "Made from 100% cotton",
                "claim_type": "material",
                "review_status": "unsupported",
                "reviewer_id": "rev_a",
            }
        ]
    )

    summary = summarize_run(run_dir)
    assert summary["human_review"]["status"] == "measured"
    assert summary["human_review"]["dimensions"]["visual_accuracy"]["mean"] == 4
    assert summary["hallucination"]["claim_hallucination_rate"] == 1.0


def test_export_writes_a_sanitized_summary(tmp_path, capsys):
    run_dir = _run_dir(tmp_path)
    destination = tmp_path / "out" / "summary.json"
    assert main(["--run", str(run_dir), "--export", str(destination)]) == EXIT_OK

    payload = json.loads(destination.read_text())
    assert payload["human_review"]["status"] == "not_measured"
    assert "written to" in capsys.readouterr().out


def test_summary_handles_an_empty_run_directory(tmp_path):
    summary = summarize_run(tmp_path)
    assert summary["listings_available"] == 0
    assert summary["human_review"]["status"] == "not_measured"


def test_launch_reports_missing_streamlit(tmp_path, monkeypatch, capsys):
    import product_generator.review as module

    monkeypatch.setattr(module, "_streamlit_available", lambda: False)
    assert launch_app(tmp_path) == EXIT_BAD_CONFIG
    assert "Streamlit is not installed" in capsys.readouterr().err


def test_launch_invokes_streamlit_without_usage_stats(tmp_path, monkeypatch):
    import product_generator.review as module

    captured = {}
    monkeypatch.setattr(module, "_streamlit_available", lambda: True)

    def fake_call(cmd):
        captured["cmd"] = cmd
        return 0

    monkeypatch.setattr(module.subprocess, "call", fake_call)

    assert launch_app(tmp_path, port=8599) == 0
    command = captured["cmd"]
    assert "streamlit" in command
    assert "--browser.gatherUsageStats" in command
    assert command[command.index("--browser.gatherUsageStats") + 1] == "false"
    assert "8599" in command


def test_main_launches_the_app_by_default(tmp_path, monkeypatch):
    import product_generator.review as module

    monkeypatch.setattr(module, "launch_app", lambda run_dir, port: 0)
    assert main(["--run", str(_run_dir(tmp_path))]) == 0


def test_review_app_argument_parsing():
    from product_generator.review_app import parse_args

    assert str(parse_args(["--run", "evaluation/runs/x"]).run) == "evaluation/runs/x"


def test_review_app_anchors_cover_every_dimension():
    from product_generator.review_app import ANCHORS
    from product_generator.review_schema import RUBRIC_DIMENSIONS

    assert set(ANCHORS) == set(RUBRIC_DIMENSIONS)
    for text in ANCHORS.values():
        assert "1 =" in text and "3 =" in text and "5 =" in text
