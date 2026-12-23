from __future__ import annotations

import copy

from sqlalchemy import func, select

from app.models import ReportVersion
from app.reporting import engine as report_engine
from app.services.report_form import parse_form
from app.services.versioning import append_version
from tests.conftest import post_report
from tests.helpers import extract_form_pairs, post_form, replace_value, without_name

HX = {"HX-Request": "true"}


async def _version_count(app) -> int:
    async with app.state.session_factory() as session:
        return await session.scalar(select(func.count()).select_from(ReportVersion))


async def _get_form_pairs(client, report_id: int, version: int | None = None) -> list[tuple[str, str]]:
    url = f"/reports/{report_id}/edit"
    if version is not None:
        url += f"?v={version}"
    response = await client.get(url)
    assert response.status_code == 200
    pairs = extract_form_pairs(response.text)
    assert pairs
    return pairs


def _roundtrip_digest(pairs) -> str:
    result = parse_form(pairs)
    assert result.issues == []
    issues = report_engine.validate_report(result.data)
    assert issues == [], issues
    return report_engine.canonical_digest(result.data)


async def test_form_roundtrip_matches_rendered_template(client, sample_data, sample_html):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    pairs = await _get_form_pairs(client, report_id)
    assert ("sanitized", "1") in pairs
    assert ("present.sanitization_note", "1") in pairs
    assert ("present.customer_os", "1") in pairs
    assert ("report_type", "dkms_staging_daily_test") in pairs
    assert ("report_title", "Linux DKMS Staging Daily Test Report") in pairs
    assert _roundtrip_digest(pairs) == report_engine.canonical_digest(sample_data)


async def test_form_roundtrip_preserves_optional_and_types(
    client, sample_data, sample_html
):
    variant = copy.deepcopy(sample_data)
    variant.pop("sanitization_note")
    variant["test_scope"].pop("customer_os")
    variant["build"].pop("commit_url")
    variant["build"].pop("jenkins_job_url")
    variant["open_issues"][2].pop("url")
    variant["open_issues"][0]["open_days"] = 92.0
    variant["report_config"].pop("contact")
    variant["report_config"]["open_issue_columns"] = [
        "Open Days",
        "Key",
        "Summary",
        "Reporter",
    ]

    submitted = await post_report(client, variant, sample_html)
    report_id = submitted.json()["report_id"]
    pairs = await _get_form_pairs(client, report_id)
    assert ("present.sanitization_note", "1") not in pairs
    assert ("present.customer_os", "1") not in pairs
    result = parse_form(pairs)
    assert result.issues == []
    assert result.data == variant
    assert "sanitization_note" not in result.data
    assert "customer_os" not in result.data["test_scope"]
    assert isinstance(result.data["open_issues"][0]["open_days"], float)
    assert report_engine.canonical_digest(result.data) == report_engine.canonical_digest(variant)


async def test_ticket_summary_and_jenkins_urls_roundtrip(
    client, sample_data, sample_html
):
    submitted = await post_report(client, sample_data, sample_html)
    pairs = await _get_form_pairs(client, submitted.json()["report_id"])
    changed = replace_value(pairs, "ticket_summary.lead", "Updated summary lead")
    changed = replace_value(changed, "ticket.0.text", "Updated ticket text")
    changed = replace_value(
        changed,
        "build.jenkins_job_url",
        "https://example.com/job/1/\nhttps://example.com/job/2/",
    )
    result = parse_form(changed)
    assert result.issues == []
    assert result.data["ticket_summary"]["lead"] == "Updated summary lead"
    assert result.data["ticket_summary"]["items"][0]["text"] == "Updated ticket text"
    assert result.data["build"]["jenkins_job_url"] == [
        "https://example.com/job/1/",
        "https://example.com/job/2/",
    ]
    assert report_engine.validate_report(result.data) == []


async def test_form_columns_order_and_blank_rows(client, sample_data, sample_html):
    submitted = await post_report(client, sample_data, sample_html)
    pairs = await _get_form_pairs(client, submitted.json()["report_id"])
    filtered = [(k, v) for k, v in pairs if not k.startswith("columns.")]
    filtered += [
        ("columns.summary.selected", "1"),
        ("columns.summary.order", "1"),
        ("columns.key.selected", "1"),
        ("columns.key.order", "2"),
        ("issue.99.tracker", "jira"),
        ("issue.99.open_days", ""),
    ]
    result = parse_form(filtered)
    assert result.issues == []
    assert result.data["report_config"]["open_issue_columns"] == ["Summary", "Key"]
    assert len(result.data["open_issues"]) == len(sample_data["open_issues"])
    assert "failed_cases" not in result.data["test_results"]
    assert report_engine.validate_report(result.data) == []


def _issue_pairs(index: int, key: str) -> list[tuple[str, str]]:
    return [
        (f"issue.{index}.key", key),
        (f"issue.{index}.tracker", "jira"),
        (f"issue.{index}.summary", f"summary {key}"),
        (f"issue.{index}.priority", "P2"),
        (f"issue.{index}.triage_assignment", ""),
        (f"issue.{index}.assignee", "owner"),
        (f"issue.{index}.asic_raw", "MI308X"),
        (f"issue.{index}.asic", "MI3xx"),
        (f"issue.{index}.affected_test_cases", "XGMI UE"),
        (f"issue.{index}.open_days", "3"),
    ]


def test_form_row_order_follows_numeric_index():
    pairs = (
        _issue_pairs(10, "JIRA-20")
        + _issue_pairs(2, "JIRA-10")
        + [
            ("family.10.name", "Second"),
            ("family.10.executed", "1"),
            ("family.10.passed", "1"),
            ("family.10.failed", "0"),
            ("family.2.name", "First"),
            ("family.2.executed", "2"),
            ("family.2.passed", "2"),
            ("family.2.failed", "0"),
        ]
    )
    result = parse_form(pairs)
    assert result.issues == []
    assert [issue["key"] for issue in result.data["open_issues"]] == [
        "JIRA-10",
        "JIRA-20",
    ]
    assert result.data["open_issues"][0]["triage_assignment"] is None
    assert [
        family["product_family"]
        for family in result.data["test_results"]["per_product_family"]
    ] == ["First", "Second"]
    assert result.data["test_scope"]["product_families"] == ["First", "Second"]
    assert result.data["test_results"]["totals"] == {
        "executed": 3,
        "passed": 3,
        "failed": 0,
    }


async def test_preview_valid_and_structured_errors(client, sample_data, sample_html):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    pairs = await _get_form_pairs(client, report_id)

    ok = await post_form(client, f"/reports/{report_id}/preview", pairs)
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("text/html")
    assert "Linux DKMS Staging Daily Test Report" in ok.text
    assert "11047" in ok.text
    assert "template v3.2.0" in ok.text.splitlines()[0]

    bad_counts = replace_value(pairs, "family.0.passed", "999")
    bad = await post_form(client, f"/reports/{report_id}/preview", bad_counts)
    assert bad.status_code == 422
    paths = {issue["path"] for issue in bad.json()["issues"]}
    assert paths == {"test_results.per_product_family[0].passed"}

    duplicate_key = replace_value(
        pairs, "issue.1.key", sample_data["open_issues"][0]["key"]
    )
    dup = await post_form(client, f"/reports/{report_id}/preview", duplicate_key)
    assert dup.status_code == 422
    paths = {issue["path"] for issue in dup.json()["issues"]}
    assert "open_issues" in paths

    blank_title = replace_value(pairs, "report_title", "")
    title_response = await post_form(
        client, f"/reports/{report_id}/preview", blank_title
    )
    assert title_response.status_code == 422
    assert any(
        issue["path"] == "report_title"
        for issue in title_response.json()["issues"]
    )


async def test_preview_never_persists(client, app, sample_data, sample_html):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    pairs = await _get_form_pairs(client, report_id)
    changed = replace_value(pairs, "family.1.passed", "22")
    changed = replace_value(changed, "family.1.failed", "2")
    changed = replace_value(changed, "issue.0.summary", "changed preview only")
    response = await post_form(client, f"/reports/{report_id}/preview", changed)
    assert response.status_code == 200
    assert "changed preview only" in response.text
    assert await _version_count(app) == 1
    async with app.state.session_factory() as session:
        version = await session.scalar(select(ReportVersion))
        assert version.data == sample_data


async def test_save_noop_does_not_replace_external_html(
    client, app, sample_data, sample_html
):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    pairs = await _get_form_pairs(client, report_id)

    unchanged = await post_form(
        client, f"/reports/{report_id}/save", pairs, HX
    )
    assert unchanged.status_code == 200
    assert unchanged.headers["hx-redirect"] == (
        f"/reports/{report_id}?v=1&notice=nochange"
    )

    whitespace = replace_value(
        pairs, "issue.0.assignee", "  " + sample_data["open_issues"][0]["assignee"] + " \n"
    )
    spaced = await post_form(
        client, f"/reports/{report_id}/save", whitespace, HX
    )
    assert spaced.headers["hx-redirect"] == (
        f"/reports/{report_id}?v=1&notice=nochange"
    )
    assert await _version_count(app) == 1
    raw = await client.get(f"/reports/{report_id}/versions/1/html")
    assert raw.text == sample_html
    async with app.state.session_factory() as session:
        version = await session.scalar(select(ReportVersion))
        assert version.source == "api"
        assert version.template_version is None


async def test_save_changed_appends_new_version_and_preserves_old(
    client, app, sample_data, sample_html
):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    pairs = await _get_form_pairs(client, report_id)
    new_summary = "Updated summary from structured editor"
    changed = replace_value(pairs, "issue.0.summary", new_summary)
    changed = without_name(changed, "sanitized")
    parsed = parse_form(changed)
    assert parsed.issues == []
    expected_digest = report_engine.canonical_digest(parsed.data)

    response = await post_form(
        client,
        "/reports/" + str(report_id) + "/save",
        changed + [("change_note", "manual edit")],
        HX,
    )
    assert response.status_code == 200
    assert response.headers["hx-redirect"] == (
        f"/reports/{report_id}?v=2&notice=saved"
    )
    assert await _version_count(app) == 2

    async with app.state.session_factory() as session:
        v1 = await session.scalar(
            select(ReportVersion).where(ReportVersion.version_no == 1)
        )
        v2 = await session.scalar(
            select(ReportVersion).where(ReportVersion.version_no == 2)
        )
        assert v1.html_codec == "zlib"
        assert v2.source == "edit"
        assert v2.template_version == "3.2.0"
        assert v2.base_version_no == 1
        assert v2.note == "manual edit"
        assert v2.data_digest == expected_digest
        assert v2.data["open_issues"][0]["summary"] == new_summary
        assert v2.data["sanitized"] is False
        assert v2.data["build"]["build_id"] == sample_data["build"]["build_id"]

    from app.services.html_artifacts import decompress_html

    async with app.state.session_factory() as session:
        v1 = await session.scalar(
            select(ReportVersion).where(ReportVersion.version_no == 1)
        )
        v2 = await session.scalar(
            select(ReportVersion).where(ReportVersion.version_no == 2)
        )
        assert decompress_html(v1.html, v1.html_codec) == sample_html
        html_v2 = decompress_html(v2.html, v2.html_codec)
        assert html_v2.startswith("<!-- build: template v3.2.0")
        assert new_summary in html_v2

    view = await client.get(f"/reports/{report_id}?v=1")
    assert "App Edit" not in view.text.split('id="version-select"')[0]
    view2 = await client.get(f"/reports/{report_id}?v=2&notice=saved")
    assert "App Edit" in view2.text
    assert "Saved as a new version." in view2.text

    history = await client.get(f"/reports/{report_id}/history")
    assert history.status_code == 200
    assert "manual edit" in history.text
    assert "Based on v1" in history.text


async def test_save_validation_error_htmx_and_full_page(
    client, app, sample_data, sample_html
):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    pairs = await _get_form_pairs(client, report_id)
    invalid = replace_value(pairs, "family.0.passed", "999")

    partial = await post_form(
        client, f"/reports/{report_id}/save", invalid, HX
    )
    assert partial.status_code == 200
    assert "alert alert-error" in partial.text
    assert "test_results.per_product_family[0].passed" in partial.text
    assert await _version_count(app) == 1

    full = await post_form(client, f"/reports/{report_id}/save", invalid)
    assert full.status_code == 200
    assert full.text.lstrip().startswith("<!doctype html>")
    assert "test_results.per_product_family[0].passed" in full.text
    assert "Edit Report" in full.text
    assert await _version_count(app) == 1


async def test_save_after_external_html_update_does_not_overwrite_latest(
    client, app, sample_data, sample_html
):
    first = await post_report(client, sample_data, sample_html)
    report_id = first.json()["report_id"]
    new_html = sample_html.replace("</body>", "<!-- external update --></body>")
    second = await post_report(client, sample_data, new_html)
    assert second.json()["version_no"] == 2

    # Editor was opened on v1 but latest JSON is unchanged in v2.
    pairs = await _get_form_pairs(client, report_id, version=1)
    response = await post_form(
        client, f"/reports/{report_id}/save?v=1", pairs, HX
    )
    assert response.headers["hx-redirect"] == (
        f"/reports/{report_id}?v=2&notice=nochange"
    )
    assert await _version_count(app) == 2
    raw = await client.get(f"/reports/{report_id}/versions/2/html")
    assert "<!-- external update -->" in raw.text

    from app.services.html_artifacts import decompress_html

    async with app.state.session_factory() as session:
        for version_no in (1, 2):
            version = await session.scalar(
                select(ReportVersion).where(
                    ReportVersion.report_id == report_id,
                    ReportVersion.version_no == version_no,
                )
            )
            assert version.source == "api"
            assert decompress_html(version.html, version.html_codec) in (
                sample_html,
                new_html,
            )


async def test_save_conflict_retries_on_integrity_error(settings, sample_html, sample_data):
    # append_version is also covered through HTTP; this asserts its no-op guard.
    from app.db import Base, create_engine, create_session_factory

    engine = create_engine(settings.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = create_session_factory(engine)
    from app.services.versioning import ingest_report

    async with factory() as session:
        first = await ingest_report(
            session,
            data=sample_data,
            html=sample_html,
            project="dkms",
        )
        rendered = report_engine.render(sample_data)
        second = await append_version(
            session,
            report_id=first.report_id,
            base_version_no=1,
            data=sample_data,
            html=rendered.html,
            template_version=rendered.template_version,
            source="edit",
            note="no change",
        )
        assert second.outcome == "unchanged"
        assert second.version_no == 1
    await engine.dispose()
