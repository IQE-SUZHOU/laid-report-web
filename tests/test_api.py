from __future__ import annotations

import asyncio
import copy

import httpx
from sqlalchemy import func, select

from app.models import EmailDelivery, Report, ReportVersion
from tests.conftest import (
    AUTH,
    add_recipient,
    add_sender,
    add_smtp_settings,
    post_report,
)


async def _count(app, model, *conditions) -> int:
    async with app.state.session_factory() as session:
        return await session.scalar(
            select(func.count()).select_from(model).where(*conditions)
        )


async def test_submit_persists_original_json_and_html_and_views(
    client, app, sample_data, sample_html
):
    response = await post_report(client, sample_data, sample_html, note="initial")
    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "created"
    assert payload["version_no"] == 1
    report_id = payload["report_id"]
    assert payload["links"]["view"] == f"/reports/{report_id}?v=1"

    async with app.state.session_factory() as session:
        version = await session.scalar(select(ReportVersion))
        assert version.data == sample_data
        assert version.source == "api"
        assert version.template_version is None
        assert version.note == "initial"
        assert version.html_codec == "zlib"
        assert version.conclusion == "PROMOTABLE"
        assert version.total_executed == 248
        report = await session.get(Report, report_id)
        assert report.latest_version_no == 1
        assert report.total_failed == 12
        assert "watchpoint" in report.search_text

    index = await client.get("/reports")
    assert index.status_code == 200
    assert "BUILD-0001" in index.text
    assert "PROMOTABLE" in index.text

    view = await client.get(f"/reports/{report_id}?v=1")
    assert view.status_code == 200
    assert f"/reports/{report_id}/versions/1/html" in view.text
    assert 'sandbox="allow-scripts allow-popups"' in view.text
    assert "App Edit" not in view.text
    assert "Linux DKMS Staging Daily Test Report" in view.text

    raw = await client.get(f"/reports/{report_id}/versions/1/html")
    assert raw.status_code == 200
    assert raw.text == sample_html
    csp = raw.headers["content-security-policy"]
    assert "sandbox allow-scripts allow-popups" in csp
    assert "allow-same-origin" not in csp
    assert "connect-src 'none'" in csp
    assert raw.headers["x-content-type-options"] == "nosniff"

    download = await client.get(f"/reports/{report_id}/versions/1/download")
    assert download.status_code == 200
    assert download.text == sample_html
    assert download.headers["content-disposition"] == (
        'attachment; filename="report-BUILD-0001-v1.html"'
    )


async def test_api_auth_and_disabled(client, app, sample_data, sample_html):
    no_auth = await client.post(
        "/api/v1/reports", json={"data": sample_data, "html": sample_html}
    )
    assert no_auth.status_code == 401
    assert no_auth.headers["www-authenticate"] == "Bearer"

    wrong = await client.post(
        "/api/v1/reports",
        headers={"Authorization": "Bearer wrong"},
        json={"data": sample_data, "html": sample_html},
    )
    assert wrong.status_code == 401

    original = app.state.settings.api_token
    app.state.settings.api_token = ""
    try:
        disabled = await post_report(client, sample_data, sample_html)
        assert disabled.status_code == 503
    finally:
        app.state.settings.api_token = original
    assert await _count(app, ReportVersion) == 0


async def test_repeat_upload_appends_new_version_under_same_build(
    client, app, sample_data, sample_html
):
    first = await post_report(client, sample_data, sample_html)
    assert first.status_code == 201
    assert first.json()["status"] == "created"
    report_id = first.json()["report_id"]

    second = await post_report(client, sample_data, sample_html)
    assert second.status_code == 201
    assert second.json()["status"] == "created"
    assert second.json()["report_id"] == report_id
    assert second.json()["version_no"] == 2

    new_html = sample_html.replace("</body>", "<!-- external-template-v2 --></body>")
    third = await post_report(client, sample_data, new_html)
    assert third.status_code == 201
    assert third.json()["status"] == "created"
    assert third.json()["report_id"] == report_id
    assert third.json()["version_no"] == 3

    raw_v1 = await client.get(f"/reports/{report_id}/versions/1/html")
    assert raw_v1.text == sample_html
    raw_v2 = await client.get(f"/reports/{report_id}/versions/2/html")
    assert raw_v2.text == sample_html
    raw_v3 = await client.get(f"/reports/{report_id}/versions/3/html")
    assert "<!-- external-template-v2 -->" in raw_v3.text
    assert await _count(app, ReportVersion) == 3

    async with app.state.session_factory() as session:
        report = await session.get(Report, report_id)
        assert report.latest_version_no == 3


async def test_same_build_id_on_different_instances_stays_separate(
    client, app, sample_data, sample_html
):
    first = await post_report(
        client, sample_data, sample_html, jenkins="jenkins-a"
    )
    assert first.status_code == 201
    first_payload = first.json()
    assert first_payload["version_no"] == 1

    second = await post_report(
        client, sample_data, sample_html, jenkins="jenkins-b"
    )
    assert second.status_code == 201
    second_payload = second.json()
    assert second_payload["version_no"] == 1
    assert second_payload["report_id"] != first_payload["report_id"]

    again = await post_report(
        client, sample_data, sample_html, jenkins=" jenkins-a "
    )
    assert again.status_code == 201
    again_payload = again.json()
    assert again_payload["report_id"] == first_payload["report_id"]
    assert again_payload["version_no"] == 2

    legacy = await post_report(client, sample_data, sample_html)
    assert legacy.status_code == 201
    assert legacy.json()["report_id"] not in {
        first_payload["report_id"],
        second_payload["report_id"],
    }

    assert await _count(app, Report) == 3
    assert await _count(app, ReportVersion) == 4
    async with app.state.session_factory() as session:
        report = await session.get(Report, first_payload["report_id"])
        assert report.jenkins == "jenkins-a"
        assert "jenkins-a" in report.search_text

    found = await client.get("/reports?q=jenkins-b")
    assert found.status_code == 200
    assert "BUILD-0001" in found.text


async def test_same_build_id_on_different_pipelines_stays_separate(
    client, app, sample_data, sample_html
):
    first = await post_report(
        client, sample_data, sample_html, jenkins="jenkins-a", pipeline="nightly"
    )
    assert first.status_code == 201
    first_payload = first.json()

    second = await post_report(
        client, sample_data, sample_html, jenkins="jenkins-a", pipeline="release"
    )
    assert second.status_code == 201
    second_payload = second.json()
    assert second_payload["report_id"] != first_payload["report_id"]
    assert second_payload["version_no"] == 1

    again = await post_report(
        client, sample_data, sample_html, jenkins=" jenkins-a ", pipeline=" nightly "
    )
    assert again.status_code == 201
    assert again.json()["report_id"] == first_payload["report_id"]
    assert again.json()["version_no"] == 2

    assert await _count(app, Report) == 2
    async with app.state.session_factory() as session:
        report = await session.get(Report, first_payload["report_id"])
        assert report.jenkins == "jenkins-a"
        assert report.pipeline == "nightly"
        assert "nightly" in report.search_text


async def test_grouping_identity_and_latest_search(
    client, app, data_copy, sample_data, sample_html
):
    first = await post_report(client, sample_data, sample_html)
    report_id = first.json()["report_id"]

    data_copy["build"]["report_date"] = "2026-01-16"
    data_copy["build"]["commit"] = "newcommit999"
    second = await post_report(client, data_copy, sample_html)
    assert second.status_code == 201
    assert second.json()["report_id"] == report_id
    assert second.json()["version_no"] == 2

    assert await _count(app, Report) == 1
    found_new = await client.get("/reports?q=newcommit999")
    assert "BUILD-0001" in found_new.text
    old_search = await client.get("/reports?q=abc1234")
    assert "BUILD-0001" not in old_search.text
    assert "No matching reports" in old_search.text

    found_issue = await client.get("/reports?q=watchpoint")
    assert "BUILD-0001" in found_issue.text
    found_family = await client.get("/reports?q=Navi4x")
    assert "BUILD-0001" in found_family.text

    view = await client.get(f"/reports/{report_id}")
    assert view.status_code == 200
    assert "v2" in view.text
    assert "2026-01-16" in view.text


async def test_conclusion_filter_and_pagination(client, sample_data, sample_html):
    conditional = copy.deepcopy(sample_data)
    conditional["build"]["build_id"] = "BUILD-COND-0099"
    conditional["expected"]["promotion_conclusion"] = "CONDITIONAL"
    response = await post_report(client, conditional, sample_html)
    assert response.status_code == 201

    base = await post_report(client, sample_data, sample_html)
    assert base.status_code == 201

    filtered = await client.get("/reports?conclusion=CONDITIONAL")
    assert "BUILD-COND-0099" in filtered.text
    assert "BUILD-0001" not in filtered.text
    promotable = await client.get("/reports?conclusion=PROMOTABLE")
    assert "BUILD-0001" in promotable.text
    assert "BUILD-COND-0099" not in promotable.text

    for index in range(2, 27):
        data = copy.deepcopy(sample_data)
        data["build"]["build_id"] = f"BUILD-PAGE-{index:04d}"
        result = await post_report(client, data, sample_html)
        assert result.status_code == 201

    first_page = await client.get("/reports")
    assert "Page 1 of 2" in first_page.text
    assert "27 total" in first_page.text
    second_page = await client.get("/reports?page=2")
    assert "Page 2 of 2" in second_page.text
    assert "BUILD-0001" in second_page.text
    assert "BUILD-PAGE-0002" not in second_page.text


async def test_validation_errors_do_not_create_versions(
    client, app, data_copy, sample_data, sample_html
):
    data_copy["test_results"]["per_product_family"][2]["passed"] += 1
    response = await post_report(client, data_copy, sample_html)
    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "Report validation failed"
    paths = {error["path"] for error in body["errors"]}
    assert "test_results.per_product_family[2].passed" in paths
    assert "expected.totals.passed" in paths

    bad_html = sample_html.replace(
        "</body>", '<script src="https://evil.example/x.js"></script></body>'
    )
    response = await post_report(client, sample_data, bad_html)
    assert response.status_code == 422
    assert any(e["path"] == "html" and "external script" in e["message"] for e in response.json()["errors"])

    incomplete = await post_report(client, sample_data, "<div>not a document</div>")
    assert incomplete.status_code == 422
    assert any(e["path"] == "html" for e in incomplete.json()["errors"])

    assert await _count(app, Report) == 0
    assert await _count(app, ReportVersion) == 0


async def test_body_and_html_size_limits(client, sample_data, sample_html):
    too_large = b"x" * (2 * 1024 * 1024 + 10)
    response = await client.post(
        "/api/v1/reports",
        headers={**AUTH, "Content-Type": "application/json"},
        content=too_large,
    )
    assert response.status_code == 413

    huge_html = "<html><body>" + ("x" * (1024 * 1024)) + "</body></html>"
    response = await post_report(client, sample_data, huge_html)
    assert response.status_code == 413


async def test_concurrent_ingest_creates_distinct_versions(
    client, app, sample_data, sample_html
):
    payloads = []
    for index in range(4):
        data = copy.deepcopy(sample_data)
        data["build"]["commit"] = f"concurrent-{index}"
        payloads.append(data)

    responses = await asyncio.gather(
        *[post_report(client, data, sample_html) for data in payloads]
    )
    assert all(r.status_code == 201 for r in responses), [r.text for r in responses]
    report_ids = {r.json()["report_id"] for r in responses}
    assert len(report_ids) == 1
    numbers = sorted(r.json()["version_no"] for r in responses)
    assert numbers == [1, 2, 3, 4]
    assert await _count(app, Report) == 1
    assert await _count(app, ReportVersion) == 4

    report_id = next(iter(report_ids))
    async with app.state.session_factory() as session:
        report = await session.get(Report, report_id)
        assert report.latest_version_no == 4


async def test_same_origin_guard_on_web_mutations(client, sample_data, sample_html):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]

    evil = await client.post(
        f"/reports/{report_id}/delete",
        headers={"Origin": "http://evil.example"},
    )
    assert evil.status_code == 403

    same_origin = await client.post(
        f"/reports/{report_id}/versions/1/send",
        headers={
            "Origin": "http://testserver",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={"recipient": "a@example.com", "subject": "hi", "message": ""},
    )
    assert same_origin.status_code == 200

    # API routes are protected by the bearer token instead of same-origin.
    api_response = await post_report(
        client,
        sample_data,
        sample_html,
        headers={"Origin": "http://evil.example"},
    )
    assert api_response.status_code == 201


async def test_report_delete_cascades_versions_but_keeps_delivery_audit(
    client, app, sample_data, sample_html, mailer
):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    await add_smtp_settings(app)
    await add_sender(app)
    recipient_id = await add_recipient(app, "audit@example.com")
    sent = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "snapshot",
            "message": "",
        },
    )
    assert sent.status_code == 200
    assert "Sent to audit@example.com" in sent.text

    hx_delete = await client.post(
        f"/reports/{report_id}/delete", headers={"HX-Request": "true"}
    )
    assert hx_delete.status_code == 200
    assert hx_delete.headers["hx-redirect"] == "/reports"

    assert await _count(app, Report) == 0
    assert await _count(app, ReportVersion) == 0
    deliveries = await _count(app, EmailDelivery)
    assert deliveries == 1
    async with app.state.session_factory() as session:
        delivery = await session.scalar(select(EmailDelivery))
        assert delivery.version_id is None
        assert delivery.report_ref == report_id
        assert delivery.build_id == "BUILD-0001"
        assert delivery.status == "sent"
        assert delivery.version_no == 1

    missing = await client.get(f"/reports/{report_id}")
    assert missing.status_code == 404
    assert "Report not found" in missing.text


async def test_v11_submit_persists_and_validates_totals(
    client, app, sample_data_v11, sample_html_v11
):
    response = await post_report(
        client, sample_data_v11, sample_html_v11, note="schema 1.1"
    )
    assert response.status_code == 201
    report_id = response.json()["report_id"]
    async with app.state.session_factory() as session:
        version = await session.scalar(select(ReportVersion))
        assert version.data == sample_data_v11
        assert version.data["schema_version"] == "1.1"
        assert version.source == "api"
        assert version.template_version is None
        assert version.conclusion == "PROMOTABLE"
        assert version.total_executed == 248
        assert version.total_failed == 12

    view = await client.get(f"/reports/{report_id}?v=1")
    assert view.status_code == 200
    assert "Linux DKMS Staging Daily Test Report" in view.text

    invalid = copy.deepcopy(sample_data_v11)
    invalid["build"]["build_id"] = "BUILD-0002"
    invalid["test_results"]["totals"]["passed"] = 999
    rejected = await post_report(client, invalid, sample_html_v11)
    assert rejected.status_code == 422
    assert rejected.json()["detail"] == "Report validation failed"
    paths = {error["path"] for error in rejected.json()["errors"]}
    assert "test_results.totals.passed" in paths
    assert await _count(app, Report) == 1
    assert await _count(app, ReportVersion) == 1
