from __future__ import annotations

from sqlalchemy import func, select

from app.models import EmailDelivery, Report, ReportVersion
from app.services.html_artifacts import decompress_html
from tests.conftest import (
    add_recipient,
    add_sender,
    add_smtp_settings,
    post_report,
)
from tests.helpers import extract_form_pairs, post_form, replace_value

HX = {"HX-Request": "true"}


async def _count(app, model) -> int:
    async with app.state.session_factory() as session:
        return await session.scalar(select(func.count()).select_from(model))


async def _deliveries(app) -> list[EmailDelivery]:
    async with app.state.session_factory() as session:
        return list(
            (
                await session.scalars(
                    select(EmailDelivery).order_by(
                        EmailDelivery.id.asc()
                    )
                )
            ).all()
        )


async def _make_second_edit_version(client, report_id: int) -> None:
    edit = await client.get(f"/reports/{report_id}/edit")
    pairs = extract_form_pairs(edit.text)
    pairs = replace_value(pairs, "issue.0.summary", "v2 summary for email")
    saved = await post_form(client, f"/reports/{report_id}/save", pairs, HX)
    assert saved.headers["hx-redirect"].endswith("v=2&notice=saved")


async def test_send_modal_and_missing_settings(
    client, app, mailer, sample_data, sample_html
):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]

    modal = await client.get(f"/reports/{report_id}/versions/1/send")
    assert modal.status_code == 200
    assert "Send Report" in modal.text
    assert "11047" in modal.text
    assert "Complete these settings before sending" in modal.text
    assert "SMTP settings are incomplete" in modal.text
    assert "SMTP host" in modal.text
    assert 'href="/email"' in modal.text
    assert "No default sender is set" in modal.text
    assert "No recipients have been added" in modal.text
    assert "disabled" in modal.text.split('id="send-submit"')[1].split(">")[0]

    await add_sender(app, "reports@example.com", name="Reports Bot")
    recipient_id = await add_recipient(
        app, "someone@example.com", name="Someone"
    )

    still_missing = await client.get(f"/reports/{report_id}/versions/1/send")
    assert "SMTP settings are incomplete" in still_missing.text
    assert "No default sender is set" not in still_missing.text
    assert "No recipients have been added" not in still_missing.text
    assert "disabled" in still_missing.text.split('id="send-submit"')[1].split(">")[0]

    unavailable = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "Report",
            "message": "",
        },
    )
    assert unavailable.status_code == 200
    assert "Email service is not configured" in unavailable.text
    assert mailer.send_count == 0

    await add_smtp_settings(app)
    ready = await client.get(f"/reports/{report_id}/versions/1/send")
    assert "Reports Bot" in ready.text
    assert "reports@example.com" in ready.text
    assert "someone@example.com" in ready.text
    assert 'value="dkms · ' in ready.text
    assert f'value="{recipient_id}"' in ready.text
    assert "SMTP settings are incomplete" not in ready.text
    assert "disabled" not in ready.text.split('id="send-submit"')[1].split(">")[0]


async def test_send_modal_preselects_default_recipient(
    client, app, sample_data, sample_html
):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    await add_smtp_settings(app)
    await add_sender(app)
    other_id = await add_recipient(app, "other@example.com")
    default_id = await add_recipient(
        app, "default@example.com", name="Default", is_default=True
    )

    modal = await client.get(f"/reports/{report_id}/versions/1/send")
    assert modal.status_code == 200
    assert f'value="{default_id}" selected' in modal.text
    assert f'value="{other_id}" selected' not in modal.text
    assert 'value="" selected' not in modal.text


async def test_send_input_validation(client, app, mailer, sample_data, sample_html):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    await add_smtp_settings(app)
    await add_sender(app)
    recipient_id = await add_recipient(app, "a@example.com")

    no_recipient = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={"recipient_id": "", "subject": "Report", "message": ""},
    )
    assert "Select a recipient" in no_recipient.text

    missing_recipient = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={"recipient_id": "999999", "subject": "Report", "message": ""},
    )
    assert "The selected recipient does not exist" in missing_recipient.text

    bad_subject = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "bad\nsubject",
            "message": "",
        },
    )
    assert "Subject cannot contain line breaks" in bad_subject.text

    empty_subject = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "   ",
            "message": "",
        },
    )
    assert "Subject cannot be empty" in empty_subject.text

    long_message = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "Report",
            "message": "x" * 5001,
        },
    )
    assert "Message cannot exceed 5000 characters" in long_message.text
    assert mailer.send_count == 0
    assert await _count(app, EmailDelivery) == 0


async def test_send_success_and_selected_version_attachments(
    client, app, mailer, sample_data, sample_html
):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    await _make_second_edit_version(client, report_id)
    await add_smtp_settings(app)
    await add_sender(app, "reports@example.com", name="Reports Bot")
    someone_id = await add_recipient(
        app, "someone@example.com", name="Someone"
    )
    other_id = await add_recipient(app, "other@example.com")

    async with app.state.session_factory() as session:
        v1 = await session.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report_id, ReportVersion.version_no == 1
            )
        )
        v2 = await session.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report_id, ReportVersion.version_no == 2
            )
        )
        assert v1 is not None and v2 is not None
        v1_html = decompress_html(v1.html, v1.html_codec)
        v2_html = decompress_html(v2.html, v2.html_codec)
        v1_sha = v1.html_sha256
        v2_sha = v2.html_sha256
    assert v1_html == sample_html
    assert v2_html != v1_html
    assert "v2 summary for email" in v2_html

    first = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(someone_id),
            "subject": "  Daily Report  ",
            "message": "  please review  ",
        },
    )
    assert first.status_code == 200
    assert "Sent to someone@example.com" in first.text
    assert "attempt 1" in first.text
    assert "Daily Report" in first.text
    assert "reports@example.com" in first.text
    assert mailer.send_count == 1
    sent = mailer.sent[0]
    assert sent["sender"] == "Reports Bot <reports@example.com>"
    assert sent["recipient"] == "someone@example.com"
    assert sent["subject"] == "Daily Report"
    assert sent["config"].host == "smtp.example.com"
    assert sent["attachment"] == sample_html.encode("utf-8")
    assert sent["filename"] == "report-11047-v1.html"
    assert "11047" in sent["body"]
    assert "Project: dkms" in sent["body"]
    assert "Version v1" in sent["body"]
    assert "Note: please review" in sent["body"]

    # Same version, same recipient: a new explicit attempt.
    retry = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(someone_id),
            "subject": "Daily Report",
            "message": "",
        },
    )
    assert "attempt 2" in retry.text

    # Different recipient on the same version restarts attempt numbering.
    other = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(other_id),
            "subject": "Daily Report",
            "message": "",
        },
    )
    assert "attempt 1" in other.text

    # Selected new version sends its own rendered HTML, not v1.
    second = await client.post(
        f"/reports/{report_id}/versions/2/send",
        data={
            "recipient_id": str(someone_id),
            "subject": "Daily Report v2",
            "message": "",
        },
    )
    assert "Version v2" in second.text
    assert "attempt 1" in second.text
    assert mailer.send_count == 4
    sent_v2 = mailer.sent[3]
    assert sent_v2["attachment"] == v2_html.encode("utf-8")
    assert sent_v2["filename"] == "report-11047-v2.html"
    assert "Version v2" in sent_v2["body"]

    deliveries = await _deliveries(app)
    assert [(d.version_no, d.recipient, d.attempt_no, d.status) for d in deliveries] == [
        (1, "someone@example.com", 1, "sent"),
        (1, "someone@example.com", 2, "sent"),
        (1, "other@example.com", 1, "sent"),
        (2, "someone@example.com", 1, "sent"),
    ]
    assert all(d.error is None and d.finished_at is not None for d in deliveries)
    assert all(d.sender_email == "reports@example.com" for d in deliveries)
    assert deliveries[0].html_sha256 == v1_sha
    assert deliveries[3].html_sha256 == v2_sha
    assert deliveries[0].build_id == "11047"
    assert deliveries[0].project == "dkms"
    assert deliveries[0].version_id is not None

    history = await client.get(f"/reports/{report_id}/history")
    assert history.status_code == 200
    assert "other@example.com" in history.text
    assert "reports@example.com" in history.text
    assert "Daily Report v2" in history.text


async def test_send_failure_then_explicit_retry(client, app, mailer, sample_data, sample_html):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    await add_smtp_settings(app)
    await add_sender(app)
    recipient_id = await add_recipient(app, "person@example.com")
    mailer.fail_message = "SMTP 535 authentication failed"

    failed = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "Report",
            "message": "keep me",
        },
    )
    assert failed.status_code == 200
    assert "Attempt 1 failed" in failed.text
    assert "SMTP 535 authentication failed" in failed.text
    assert "Retry Send" in failed.text
    assert mailer.send_count == 1

    deliveries = await _deliveries(app)
    assert len(deliveries) == 1
    first = deliveries[0]
    assert first.status == "failed"
    assert first.attempt_no == 1
    assert first.error == "SMTP 535 authentication failed"
    assert first.finished_at is not None
    assert first.message == "keep me"
    assert first.sender_email == "reports@example.com"

    mailer.fail_message = None
    retried = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "Report",
            "message": "keep me",
        },
    )
    assert retried.status_code == 200
    assert "Sent to person@example.com" in retried.text
    assert "attempt 2" in retried.text
    assert mailer.send_count == 2

    deliveries = await _deliveries(app)
    assert [(d.attempt_no, d.status, d.error) for d in deliveries] == [
        (1, "failed", "SMTP 535 authentication failed"),
        (2, "sent", None),
    ]


async def test_delete_keeps_delivery_audit_without_html(
    client, app, mailer, sample_data, sample_html
):
    submitted = await post_report(client, sample_data, sample_html)
    report_id = submitted.json()["report_id"]
    await _make_second_edit_version(client, report_id)
    await add_smtp_settings(app)
    await add_sender(app)
    recipient_id = await add_recipient(app, "audit@example.com")

    sent = await client.post(
        f"/reports/{report_id}/versions/1/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "Audit",
            "message": "",
        },
    )
    assert "Sent to" in sent.text
    mailer.fail_message = "boom"
    failed = await client.post(
        f"/reports/{report_id}/versions/2/send",
        data={
            "recipient_id": str(recipient_id),
            "subject": "Audit 2",
            "message": "",
        },
    )
    assert "Attempt 1 failed" in failed.text
    deliveries_before = await _deliveries(app)
    assert len(deliveries_before) == 2
    report_type = deliveries_before[0].report_type
    branch = deliveries_before[0].branch
    report_date = deliveries_before[0].report_date
    html_sha_v1 = deliveries_before[0].html_sha256

    deleted = await client.post(f"/reports/{report_id}/delete", headers=HX)
    assert deleted.status_code == 200
    assert deleted.headers["hx-redirect"] == "/reports"
    assert await _count(app, Report) == 0
    assert await _count(app, ReportVersion) == 0

    missing = await client.get(f"/reports/{report_id}")
    assert missing.status_code == 404
    raw_missing = await client.get(f"/reports/{report_id}/versions/1/html")
    assert raw_missing.status_code == 404

    deliveries = await _deliveries(app)
    assert len(deliveries) == 2
    assert all(d.version_id is None for d in deliveries)
    assert all(d.report_ref == report_id for d in deliveries)
    assert all(d.build_id == "11047" for d in deliveries)
    assert all(d.report_type == report_type for d in deliveries)
    assert all(d.branch == branch for d in deliveries)
    assert all(d.report_date == report_date for d in deliveries)
    assert deliveries[0].html_sha256 == html_sha_v1
    assert [d.status for d in deliveries] == ["sent", "failed"]
    assert [d.version_no for d in deliveries] == [1, 2]
    assert deliveries[1].subject == "Audit 2"
    assert deliveries[1].error == "boom"

    listing = await client.get("/reports")
    assert listing.status_code == 200
    assert "11047" not in listing.text
