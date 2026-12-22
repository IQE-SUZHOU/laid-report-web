from __future__ import annotations

import copy
from datetime import datetime

from app.services import report_engine


def test_example_data_valid(sample_data):
    assert report_engine.validate_report(sample_data) == []


def test_schema_diagnostic_has_field_path(data_copy):
    data_copy["build"]["commit_url"] = "ftp://bad"
    issues = report_engine.validate_report(data_copy)
    assert any(i.path == "build.commit_url" for i in issues)


def test_cross_field_diagnostics_have_paths(data_copy):
    data_copy["test_results"]["per_product_family"][2]["passed"] += 1
    issues = report_engine.validate_report(data_copy)
    paths = {i.path for i in issues}
    assert "test_results.per_product_family[2].passed" in paths
    assert "expected.totals.passed" in paths


def test_duplicate_issue_key_diagnostic(data_copy):
    data_copy["open_issues"][1]["key"] = data_copy["open_issues"][0]["key"]
    issues = report_engine.validate_report(data_copy)
    assert any(i.path == "open_issues" and "Duplicate issue keys" in i.message for i in issues)
    assert any(i.path == "expected.failure_issue_mapping" for i in issues)


def test_semantic_date_and_asic_diagnostics(data_copy):
    data_copy["open_issues"][0]["created"] = "2026-02-30"
    data_copy["open_issues"][1]["asic"] = "Navi2x//3x"
    issues = report_engine.validate_report(data_copy)
    assert any(i.path == "open_issues[0].created" for i in issues)
    assert any(i.path == "open_issues[1].asic" for i in issues)


def test_unmatched_failure_blocks_promotable(data_copy):
    del data_copy["expected"]["failure_issue_mapping"]["F12"]
    data_copy["expected"]["promotion_conclusion"] = "PROMOTABLE"
    issues = report_engine.validate_report(data_copy)
    assert any(
        i.path == "expected.promotion_conclusion" and "Unmatched failures" in i.message
        for i in issues
    )


def test_known_issue_blocking_rule(data_copy):
    data_copy["report_config"]["promotion_rules"]["known_issue_is_blocking"] = True
    issues = report_engine.validate_report(data_copy)
    assert any(i.path == "expected.promotion_conclusion" for i in issues)


def test_canonical_digest_ignores_key_order(sample_data):
    reordered = copy.deepcopy(sample_data)
    reordered["build"] = dict(reversed(list(reordered["build"].items())))
    reordered["open_issues"][0] = dict(reversed(list(reordered["open_issues"][0].items())))
    assert report_engine.canonical_digest(reordered) == report_engine.canonical_digest(sample_data)
    reordered["build"]["commit"] = "different"
    assert report_engine.canonical_digest(reordered) != report_engine.canonical_digest(sample_data)


def test_render_is_reproducible_with_fixed_time(sample_data):
    built_at = datetime(2026, 1, 2, 3, 4, 5)
    first = report_engine.render(sample_data, built_at=built_at)
    second = report_engine.render(sample_data, built_at=built_at)
    assert first.html == second.html
    assert first.template_version == "3.1.0"
    assert first.built_at == "2026-01-02 03:04"
    assert f"data sha256:{first.data_digest[:10]}" in first.html.splitlines()[0]
    assert report_engine.canonical_digest(sample_data) == first.data_digest


def test_v11_example_data_valid(sample_data_v11):
    assert sample_data_v11["schema_version"] == "1.1"
    assert report_engine.validate_report(sample_data_v11) == []


def test_v11_requires_reporter(data_copy_v11):
    del data_copy_v11["open_issues"][0]["reporter"]
    issues = report_engine.validate_report(data_copy_v11)
    assert any(
        i.path == "open_issues[0]" and "reporter" in i.message for i in issues
    )


def test_v11_totals_mismatch_diagnostic(data_copy_v11):
    data_copy_v11["test_results"]["per_product_family"][2]["passed"] += 1
    issues = report_engine.validate_report(data_copy_v11)
    paths = {i.path for i in issues}
    assert "test_results.per_product_family[2].passed" in paths
    assert "test_results.totals.passed" in paths


def test_v11_duplicate_issue_key_diagnostic(data_copy_v11):
    data_copy_v11["open_issues"][1]["key"] = data_copy_v11["open_issues"][0]["key"]
    issues = report_engine.validate_report(data_copy_v11)
    assert any(
        i.path == "open_issues" and "Duplicate issue keys" in i.message
        for i in issues
    )
    assert not any(i.path.startswith("expected.") for i in issues)


def test_v11_rejects_legacy_fields_and_paths(data_copy_v11):
    data_copy_v11["expected"] = {
        "totals": {"executed": 248, "passed": 236, "failed": 12},
        "promotion_conclusion": "PROMOTABLE",
        "failure_issue_mapping": {},
    }
    data_copy_v11["test_results"]["failed_cases"] = []
    data_copy_v11["report_config"]["promotion_rules"] = {
        "known_issue_is_blocking": False,
        "unmatched_failure_requires_review": True,
        "blocking_conditions": [],
    }
    issues = report_engine.validate_report(data_copy_v11)
    assert any(i.path == "test_results" and "failed_cases" in i.message for i in issues)
    assert any(
        i.path == "report_config" and "promotion_rules" in i.message for i in issues
    )
    assert any(i.path == "" and "expected" in i.message for i in issues)


def test_v11_rejects_v10_issue_fields_and_column(data_copy_v11):
    data_copy_v11["open_issues"][0]["asic"] = "Navi1x"
    data_copy_v11["report_config"]["open_issue_columns"] = [
        "Key",
        "Summary",
        "Affected Test Cases",
    ]
    issues = report_engine.validate_report(data_copy_v11)
    assert any(i.path == "open_issues[0]" and "asic" in i.message for i in issues)
    assert any(
        i.path == "report_config.open_issue_columns[2]"
        and "Affected Test Cases" in i.message
        for i in issues
    )


def test_v11_render_uses_totals_and_hides_failed_case_details(sample_data_v11):
    built_at = datetime(2026, 1, 2, 3, 4, 5)
    rendered = report_engine.render(sample_data_v11, built_at=built_at)
    assert rendered.template_version == "3.1.0"
    assert "Linux DKMS Staging Daily Test Report" in rendered.html
    assert "PROMOTABLE" in rendered.html
    assert "Failed Cases" not in rendered.html
    assert 'id="asic"' not in rendered.html
    assert ">reporter<" in rendered.html
    assert "Engineer F" in rendered.html
    assert f"data sha256:{rendered.data_digest[:10]}" in rendered.html.splitlines()[0]
