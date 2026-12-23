from __future__ import annotations

import copy

from tests.conftest import (
    add_recipient,
    add_sender,
    add_smtp_settings,
    post_report,
)


async def test_home_empty_state(client):
    response = await client.get("/")
    assert response.status_code == 200
    assert "Total reports" in response.text
    assert "Pass rate" in response.text
    assert "Failed tests" in response.text
    assert "Email deliveries" in response.text
    assert "No test data yet" in response.text
    assert "No deliveries yet" in response.text
    assert "No reports yet" in response.text


async def test_home_dashboard_shows_stats_and_activity(
    client, app, sample_data, sample_html
):
    submitted = await post_report(
        client, sample_data, sample_html, project="dkms"
    )
    report_id = submitted.json()["report_id"]
    await add_smtp_settings(app)
    await add_sender(app, "reports@example.com", name="Reports Bot")
    await add_recipient(
        app, "someone@example.com", name="Someone", is_default=True
    )
    sent = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": "1",
            "subject": "Daily Report",
            "message": "",
        },
    )
    assert sent.status_code == 200
    assert "Sent to someone@example.com" in sent.text

    page = await client.get("/")
    assert page.status_code == 200
    assert "Total reports" in page.text
    assert "Pass rate" in page.text
    assert "Failed tests" in page.text
    assert "Email deliveries" in page.text
    assert "1 sent" in page.text
    assert "Projects" in page.text
    assert "dkms" in page.text
    assert "1 review required" in page.text
    assert f"/reports/{report_id}" in page.text


async def test_home_shows_project_groups_and_links(
    client, sample_data, sample_html
):
    first_data = copy.deepcopy(sample_data)
    first_data["build"]["build_id"] = "BUILD-1001"
    second_data = copy.deepcopy(sample_data)
    second_data["build"]["build_id"] = "BUILD-1002"
    other_project_data = copy.deepcopy(sample_data)
    other_project_data["build"]["build_id"] = "BUILD-2001"

    first = await post_report(
        client, first_data, sample_html, project="dkms"
    )
    second = await post_report(
        client, second_data, sample_html, project="dkms"
    )
    third = await post_report(
        client, other_project_data, sample_html, project="rocm-validation"
    )
    assert all(r.status_code == 201 for r in (first, second, third))

    page = await client.get("/")
    assert page.status_code == 200
    assert "Projects" in page.text
    assert "dkms" in page.text and "rocm-validation" in page.text
    for result in (first, second, third):
        assert f"/reports/{result.json()['report_id']}" in page.text
    assert "/reports?project=dkms&amp;report_type=dkms_staging_daily_test" in page.text
    assert "/reports?project=dkms" in page.text

    project_list = await client.get(
        "/reports",
        params={
            "project": "dkms",
            "report_type": "dkms_staging_daily_test",
        },
    )
    assert project_list.status_code == 200
    assert "BUILD-1001" in project_list.text
    assert "BUILD-1002" in project_list.text
    assert "BUILD-2001" not in project_list.text
    assert "Project: dkms" in project_list.text
    assert "rocm-validation" not in project_list.text

    other_list = await client.get(
        "/reports", params={"project": "rocm-validation"}
    )
    assert other_list.status_code == 200
    assert "BUILD-2001" in other_list.text
    assert "BUILD-1002" not in other_list.text
    assert "Project: rocm-validation" in other_list.text
