from __future__ import annotations

import copy
from datetime import datetime

from app.reporting import engine as report_engine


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
    assert "test_results.totals.passed" in paths


def test_totals_mismatch_diagnostic(data_copy):
    data_copy["test_results"]["totals"]["passed"] += 1
    issues = report_engine.validate_report(data_copy)
    assert any(i.path == "test_results.totals.passed" for i in issues)


def test_duplicate_issue_key_diagnostic(data_copy):
    data_copy["open_issues"][1]["key"] = data_copy["open_issues"][0]["key"]
    issues = report_engine.validate_report(data_copy)
    assert any(i.path == "open_issues" and "Duplicate issue keys" in i.message for i in issues)


def test_old_schema_fields_are_rejected(data_copy):
    data_copy["test_results"]["failed_cases"] = []
    data_copy["expected"] = {"promotion_conclusion": "PROMOTABLE"}
    data_copy["report_config"]["promotion_rules"] = {}
    data_copy["open_issues"][0]["reporter"] = "Someone"
    issues = report_engine.validate_report(data_copy)
    paths = {i.path for i in issues}
    assert "test_results" in paths
    assert "report_config" in paths
    assert "open_issues[0]" in paths
    assert any(i.path == "" and "expected" in i.message for i in issues)


def test_old_jenkins_string_and_conditional_rejected(data_copy):
    data_copy["build"]["jenkins_job_url"] = "https://example.com/job/1/"
    data_copy["test_results"]["promotion_conclusion"] = "CONDITIONAL"
    issues = report_engine.validate_report(data_copy)
    paths = {i.path for i in issues}
    assert "build.jenkins_job_url" in paths
    assert "test_results.promotion_conclusion" in paths


def test_ticket_summary_and_new_issue_fields_required(data_copy):
    data_copy.pop("ticket_summary")
    data_copy["open_issues"][0].pop("asic_raw")
    data_copy["open_issues"][0].pop("asic")
    data_copy["open_issues"][0].pop("affected_test_cases")
    issues = report_engine.validate_report(data_copy)
    paths = {i.path for i in issues}
    assert any(i.path == "" and "ticket_summary" in i.message for i in issues)
    assert "open_issues[0]" in paths


def test_schema_version_1_1_only(data_copy):
    data_copy["schema_version"] = "1.0"
    issues = report_engine.validate_report(data_copy)
    assert any(i.path == "schema_version" for i in issues)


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
    assert first.template_version == "3.2.0"
    assert first.built_at == "2026-01-02 03:04"
    assert f"data sha256:{first.data_digest[:10]}" in first.html.splitlines()[0]
    assert report_engine.canonical_digest(sample_data) == first.data_digest


def test_render_contains_1_1_sections_without_removed_features(sample_html):
    assert "Linux DKMS Staging Daily Test Report" in sample_html
    assert "Failed Cases" not in sample_html
    assert "failed-table" not in sample_html
    assert "data-asic" not in sample_html
    assert 'id="asic"' not in sample_html
    assert "Promotion Rules" not in sample_html
    assert "Ticket Summary" in sample_html
    assert "REVIEW_REQUIRED" in sample_html
    assert "Jenkins job 1" in sample_html
    assert "Jenkins job 3" in sample_html
    assert "Affected Test Cases" in sample_html
    assert ">ASIC<span" in sample_html
    assert ">Reporter<span" in sample_html


def test_render_zero_executed_families_show_dash(sample_html):
    row = sample_html.split('data-v="Navi1x"', 1)[1].split("</tr>", 1)[0]
    assert ">—</td>" in row
    assert "0.0%" not in row


def test_render_ticket_summary_links_and_issue_fields(sample_data, sample_html):
    first_ticket = sample_data["ticket_summary"]["items"][0]
    first_issue = next(
        issue for issue in sample_data["open_issues"] if issue["key"] == first_ticket["key"]
    )
    assert sample_data["ticket_summary"]["lead"] in sample_html
    assert first_ticket["text"] in sample_html
    assert f'href="{first_issue["url"]}"' in sample_html
    assert first_issue["affected_test_cases"] in sample_html
    assert first_issue["asic"] in sample_html
    reporter_cell = sample_html.split('data-v="-">-</td>')
    assert len(reporter_cell) > 1


def test_extract_facts_uses_latest_fields(sample_data):
    facts = report_engine.extract_facts(sample_data)
    assert facts.build_id == "11047"
    assert facts.conclusion == "REVIEW_REQUIRED"
    assert facts.total_executed == 123
    assert facts.total_passed == 119
    assert facts.total_failed == 4
    assert facts.failed_case_count == 4
    assert facts.issue_count == len(sample_data["open_issues"])
    assert "watchpoint" in facts.search_text
    assert "unassigned" in facts.search_text
    assert "live-fetched" in facts.search_text
    assert "mi308x" in facts.search_text
    assert "xgmi ue" in facts.search_text
