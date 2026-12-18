from __future__ import annotations

from sqlalchemy import select

from app.models import EmailRecipient, EmailSender, EmailSmtpSettings


async def test_email_management_page_and_sender_crud(client, app):
    page = await client.get("/email")
    assert page.status_code == 200
    assert "Email Management" in page.text
    assert "No senders yet" in page.text
    assert "No recipients yet" in page.text

    invalid = await client.post(
        "/email/senders", data={"name": "Bad", "email": "not-an-email"}
    )
    assert invalid.status_code == 200
    assert "Invalid email address" in invalid.text

    first = await client.post(
        "/email/senders",
        data={"name": " Reports Bot ", "email": " Reports@Example.COM "},
        follow_redirects=True,
    )
    assert first.status_code == 200
    assert "Sender added." in first.text
    assert "reports@example.com" in first.text
    async with app.state.session_factory() as session:
        first_sender = await session.scalar(select(EmailSender))
        assert first_sender is not None
        assert first_sender.name == "Reports Bot"
        assert first_sender.email == "reports@example.com"
        assert first_sender.is_default is True
        first_id = first_sender.id

    second = await client.post(
        "/email/senders",
        data={
            "name": "Ops",
            "email": "ops@example.com",
            "make_default": "1",
        },
        follow_redirects=True,
    )
    assert second.status_code == 200
    assert "Sender added." in second.text
    async with app.state.session_factory() as session:
        rows = (
            await session.scalars(select(EmailSender).order_by(EmailSender.id))
        ).all()
        assert [(s.email, s.is_default) for s in rows] == [
            ("reports@example.com", False),
            ("ops@example.com", True),
        ]
        second_id = rows[1].id

    duplicate = await client.post(
        "/email/senders", data={"name": "Dup", "email": "OPS@example.com"}
    )
    assert "A sender with this email address already exists" in duplicate.text

    updated = await client.post(
        f"/email/senders/{first_id}",
        data={"name": "Primary Reports", "email": "primary@example.com"},
        follow_redirects=True,
    )
    assert "Sender updated." in updated.text
    async with app.state.session_factory() as session:
        sender = await session.get(EmailSender, first_id)
        assert sender.name == "Primary Reports"
        assert sender.email == "primary@example.com"

    set_default = await client.post(
        f"/email/senders/{first_id}/default", follow_redirects=True
    )
    assert "Default sender updated." in set_default.text
    async with app.state.session_factory() as session:
        assert (await session.get(EmailSender, first_id)).is_default is True
        assert (await session.get(EmailSender, second_id)).is_default is False

    deleted = await client.post(
        f"/email/senders/{first_id}/delete", follow_redirects=True
    )
    assert "Sender deleted." in deleted.text
    async with app.state.session_factory() as session:
        remaining = (
            await session.scalars(select(EmailSender).order_by(EmailSender.id))
        ).all()
        assert [(s.email, s.is_default) for s in remaining] == [
            ("ops@example.com", True)
        ]


async def test_email_management_recipient_crud(client, app):
    invalid = await client.post(
        "/email/recipients", data={"name": "Bad", "email": "bad"}
    )
    assert "Invalid email address" in invalid.text

    added = await client.post(
        "/email/recipients",
        data={"name": " Alice ", "email": " ALICE@Example.com "},
        follow_redirects=True,
    )
    assert added.status_code == 200
    assert "Recipient added." in added.text
    assert "alice@example.com" in added.text
    async with app.state.session_factory() as session:
        alice = await session.scalar(select(EmailRecipient))
        assert alice is not None
        assert (alice.name, alice.email) == ("Alice", "alice@example.com")
        assert alice.is_default is True
        alice_id = alice.id

    duplicate = await client.post(
        "/email/recipients", data={"name": "Dup", "email": "alice@example.com"}
    )
    assert "A recipient with this email address already exists" in duplicate.text

    bob = await client.post(
        "/email/recipients", data={"name": "Bob", "email": "bob@example.com"}
    )
    assert bob.status_code == 303
    async with app.state.session_factory() as session:
        bob_id = await session.scalar(
            select(EmailRecipient.id).where(EmailRecipient.email == "bob@example.com")
        )

    updated = await client.post(
        f"/email/recipients/{alice_id}",
        data={"name": "Alicia", "email": "alicia@example.com"},
        follow_redirects=True,
    )
    assert "Recipient updated." in updated.text
    async with app.state.session_factory() as session:
        recipient = await session.get(EmailRecipient, alice_id)
        assert (recipient.name, recipient.email) == ("Alicia", "alicia@example.com")

    deleted = await client.post(
        f"/email/recipients/{bob_id}/delete", follow_redirects=True
    )
    assert "Recipient deleted." in deleted.text
    async with app.state.session_factory() as session:
        remaining = (await session.scalars(select(EmailRecipient))).all()
        assert [r.email for r in remaining] == ["alicia@example.com"]


async def test_email_management_smtp_settings(client, app):
    page = await client.get("/email")
    assert page.status_code == 200
    assert "SMTP Configuration" in page.text
    assert "Not configured" in page.text
    assert "Sender Configuration" in page.text
    assert "Recipient Configuration" in page.text

    missing_host = await client.post(
        "/email/smtp",
        data={
            "host": "  ",
            "port": "587",
            "security": "starttls",
            "username": "",
            "password": "",
        },
    )
    assert missing_host.status_code == 200
    assert "SMTP host is required" in missing_host.text

    bad_port = await client.post(
        "/email/smtp",
        data={
            "host": "smtp.example.com",
            "port": "70000",
            "security": "starttls",
            "username": "",
            "password": "",
        },
    )
    assert "SMTP port must be an integer between 1 and 65535" in bad_port.text

    bad_security = await client.post(
        "/email/smtp",
        data={
            "host": "smtp.example.com",
            "port": "587",
            "security": "tls",
            "username": "",
            "password": "",
        },
    )
    assert "Security mode must be starttls, ssl, or none" in bad_security.text
    async with app.state.session_factory() as session:
        assert await session.get(EmailSmtpSettings, 1) is None

    saved = await client.post(
        "/email/smtp",
        data={
            "host": " smtp.example.com ",
            "port": "465",
            "security": "ssl",
            "username": " mailer@example.com ",
            "password": "sup3r-secret",
        },
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert "SMTP settings saved." in saved.text
    assert "smtp.example.com" in saved.text
    assert "mailer@example.com" in saved.text
    assert "sup3r-secret" not in saved.text
    assert "Password saved" in saved.text
    async with app.state.session_factory() as session:
        row = await session.get(EmailSmtpSettings, 1)
        assert row is not None
        assert (row.host, row.port, row.security) == (
            "smtp.example.com",
            465,
            "ssl",
        )
        assert (row.username, row.password) == ("mailer@example.com", "sup3r-secret")

    modal = await client.get("/email/smtp/modal")
    assert modal.status_code == 200
    assert "SMTP Configuration" in modal.text
    assert "smtp.example.com" in modal.text
    assert "Clear saved password" in modal.text
    assert "sup3r-secret" not in modal.text

    kept = await client.post(
        "/email/smtp",
        data={
            "host": "smtp2.example.com",
            "port": "587",
            "security": "starttls",
            "username": "mailer@example.com",
            "password": "",
        },
        follow_redirects=True,
    )
    assert "SMTP settings saved." in kept.text
    assert "sup3r-secret" not in kept.text
    async with app.state.session_factory() as session:
        row = await session.get(EmailSmtpSettings, 1)
        assert row.host == "smtp2.example.com"
        assert row.password == "sup3r-secret"

    replaced = await client.post(
        "/email/smtp",
        data={
            "host": "smtp2.example.com",
            "port": "587",
            "security": "starttls",
            "username": "mailer@example.com",
            "password": "new-secret",
        },
        follow_redirects=True,
    )
    assert "new-secret" not in replaced.text
    async with app.state.session_factory() as session:
        assert (await session.get(EmailSmtpSettings, 1)).password == "new-secret"

    cleared = await client.post(
        "/email/smtp",
        data={
            "host": "smtp2.example.com",
            "port": "587",
            "security": "starttls",
            "username": "mailer@example.com",
            "password": "",
            "clear_password": "1",
        },
        follow_redirects=True,
    )
    assert "SMTP settings saved." in cleared.text
    async with app.state.session_factory() as session:
        row = await session.get(EmailSmtpSettings, 1)
        assert row.password == ""
        assert row.username == "mailer@example.com"
    cleared_modal = await client.get("/email/smtp/modal")
    assert "Clear saved password" not in cleared_modal.text


async def test_email_management_modals_and_htmx(client, app):
    smtp_modal = await client.get("/email/smtp/modal")
    assert smtp_modal.status_code == 200
    assert 'hx-post="/email/smtp"' in smtp_modal.text
    sender_modal = await client.get("/email/senders/modal")
    assert sender_modal.status_code == 200
    assert 'hx-post="/email/senders"' in sender_modal.text
    recipient_modal = await client.get("/email/recipients/modal")
    assert recipient_modal.status_code == 200
    assert 'hx-post="/email/recipients"' in recipient_modal.text

    bad = await client.post(
        "/email/senders",
        headers={"HX-Request": "true"},
        data={"name": "Bad", "email": "not-an-email"},
    )
    assert bad.status_code == 200
    assert "hx-redirect" not in bad.headers
    assert "Invalid email address" in bad.text
    assert 'value="not-an-email"' in bad.text

    added = await client.post(
        "/email/senders",
        headers={"HX-Request": "true"},
        data={"name": "Ops", "email": "ops@example.com", "make_default": "1"},
    )
    assert added.status_code == 200
    assert added.headers["hx-redirect"] == "/email?notice=sender_added"
    async with app.state.session_factory() as session:
        sender = await session.scalar(
            select(EmailSender).where(EmailSender.email == "ops@example.com")
        )
        assert sender is not None
        edit_modal = await client.get(f"/email/senders/{sender.id}/modal")
    assert edit_modal.status_code == 200
    assert "Sender Configuration" in edit_modal.text
    assert 'value="Ops"' in edit_modal.text
    assert "checked" in edit_modal.text

    smtp_bad = await client.post(
        "/email/smtp",
        headers={"HX-Request": "true"},
        data={
            "host": "smtp.example.com",
            "port": "99999",
            "security": "starttls",
            "username": "",
            "password": "",
        },
    )
    assert smtp_bad.status_code == 200
    assert "SMTP port must be an integer between 1 and 65535" in smtp_bad.text
    assert 'value="smtp.example.com"' in smtp_bad.text

    smtp_ok = await client.post(
        "/email/smtp",
        headers={"HX-Request": "true"},
        data={
            "host": "smtp.example.com",
            "port": "587",
            "security": "starttls",
            "username": "",
            "password": "",
        },
    )
    assert smtp_ok.status_code == 200
    assert smtp_ok.headers["hx-redirect"] == "/email?notice=smtp_saved"


async def test_email_management_recipient_default(client, app):
    new_modal = await client.get("/email/recipients/modal")
    assert "Set as default recipient" in new_modal.text
    assert "checked" in new_modal.text

    await client.post(
        "/email/recipients",
        data={"name": "Alice", "email": "alice@example.com"},
    )
    async with app.state.session_factory() as session:
        alice_id = await session.scalar(
            select(EmailRecipient.id).where(EmailRecipient.email == "alice@example.com")
        )
        assert (await session.get(EmailRecipient, alice_id)).is_default is True

    second = await client.post(
        "/email/recipients",
        data={
            "name": "Bob",
            "email": "bob@example.com",
            "make_default": "1",
        },
        follow_redirects=True,
    )
    assert "Recipient added." in second.text
    async with app.state.session_factory() as session:
        rows = (
            await session.scalars(select(EmailRecipient).order_by(EmailRecipient.id))
        ).all()
        assert [(r.email, r.is_default) for r in rows] == [
            ("alice@example.com", False),
            ("bob@example.com", True),
        ]
        bob_id = rows[1].id

    set_default = await client.post(
        f"/email/recipients/{alice_id}/default", follow_redirects=True
    )
    assert "Default recipient updated." in set_default.text
    async with app.state.session_factory() as session:
        assert (await session.get(EmailRecipient, alice_id)).is_default is True
        assert (await session.get(EmailRecipient, bob_id)).is_default is False

    edit_modal = await client.get(f"/email/recipients/{alice_id}/modal")
    assert edit_modal.status_code == 200
    assert "Recipient Configuration" in edit_modal.text
    assert "Set as default recipient" in edit_modal.text
    assert "checked" in edit_modal.text

    deleted = await client.post(
        f"/email/recipients/{alice_id}/delete", follow_redirects=True
    )
    assert "Recipient deleted." in deleted.text
    async with app.state.session_factory() as session:
        remaining = (await session.scalars(select(EmailRecipient))).all()
        assert [(r.email, r.is_default) for r in remaining] == [
            ("bob@example.com", True)
        ]


async def test_email_management_rejects_cross_origin(client):
    response = await client.post(
        "/email/senders",
        headers={"Origin": "http://evil.example"},
        data={"name": "Evil", "email": "evil@example.com"},
    )
    assert response.status_code == 403
