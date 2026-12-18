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
        client, sample_data, sample_html, jenkins="jenkins-a", pipeline="nightly"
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
    assert "Jenkins pipelines" in page.text
    assert "jenkins-a" in page.text
    assert "nightly" in page.text
    assert f"/reports/{report_id}" in page.text


async def test_home_shows_jenkins_pipeline_hierarchy_and_links(
    client, sample_data, sample_html
):
    a_nightly = copy.deepcopy(sample_data)
    a_nightly["build"]["build_id"] = "BUILD-1001"
    a_nightly_second = copy.deepcopy(sample_data)
    a_nightly_second["build"]["build_id"] = "BUILD-1002"
    a_release = copy.deepcopy(sample_data)
    a_release["build"]["build_id"] = "BUILD-2001"
    b_smoke = copy.deepcopy(sample_data)
    b_smoke["build"]["build_id"] = "BUILD-1001"

    first = await post_report(
        client, a_nightly, sample_html, jenkins="jenkins-a", pipeline="nightly"
    )
    second = await post_report(
        client, a_nightly_second, sample_html, jenkins="jenkins-a", pipeline="nightly"
    )
    third = await post_report(
        client, a_release, sample_html, jenkins="jenkins-a", pipeline="release"
    )
    fourth = await post_report(
        client, b_smoke, sample_html, jenkins="jenkins-b", pipeline="smoke"
    )
    assert all(r.status_code == 201 for r in (first, second, third, fourth))

    page = await client.get("/")
    assert page.status_code == 200
    assert "Jenkins pipelines" in page.text
    assert "jenkins-a" in page.text and "jenkins-b" in page.text
    assert "nightly" in page.text and "release" in page.text and "smoke" in page.text
    for result in (first, second, third, fourth):
        assert f"/reports/{result.json()['report_id']}" in page.text
    assert "/reports?jenkins=jenkins-a&amp;pipeline=nightly" in page.text
    assert "/reports?jenkins=jenkins-a" in page.text

    pipeline_list = await client.get(
        "/reports",
        params={
            "jenkins": "jenkins-a",
            "pipeline": "nightly",
            "report_type": "dkms_staging_daily_test",
        },
    )
    assert pipeline_list.status_code == 200
    assert "BUILD-1001" in pipeline_list.text
    assert "BUILD-1002" in pipeline_list.text
    assert "BUILD-2001" not in pipeline_list.text
    assert "Pipeline: nightly" in pipeline_list.text
    assert "jenkins-b" not in pipeline_list.text

    jenkins_list = await client.get("/reports", params={"jenkins": "jenkins-a"})
    assert jenkins_list.status_code == 200
    assert "BUILD-2001" in jenkins_list.text
    assert "jenkins-b" not in jenkins_list.text
