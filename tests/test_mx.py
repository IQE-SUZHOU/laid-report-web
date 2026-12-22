from unittest.mock import patch

import dns.resolver
import dns.rrset
import pytest

from app.services import mx
from app.services.mail import SmtpMailer, load_smtp_config


async def test_switch_modes(client, app):
    relay = dict(host="relay.example.org", username="user", password="secret")
    await client.post("/email/smtp", data=relay)
    await client.post("/email/smtp", data={"direct_mx": "true"})
    async with app.state.session_factory() as session:
        config = await load_smtp_config(session)
        assert config.direct_mx and not config.password
    assert "hidden disabled" in (await client.get("/email/smtp/modal")).text
    with (
        patch.object(mx.dns.resolver, "resolve") as resolve,
        patch.object(mx, "_PublicSMTP") as smtp,
    ):
        resolve.return_value = dns.rrset.from_text(
            "example.org.",
            60,
            "IN",
            "MX",
            "20 backup.example.org.",
            "10 primary.example.org.",
        )
        server = smtp.return_value
        server.connect.side_effect = [TimeoutError(), (220, b"Ready")]
        await SmtpMailer().send(
            config=config,
            sender="Bot <bot@example.com>",
            recipient="user@example.org",
            subject="Report",
            body="Report",
            attachment=b"test",
            filename="test.html",
        )
        assert [c.args for c in server.connect.call_args_list] == [
            ("primary.example.org", 25),
            ("backup.example.org", 25),
        ]
        server.starttls.assert_called_once()
        server.login.assert_not_called()
        server.send_message.assert_called_once()
    await client.post("/email/smtp", data={**relay, "password": ""})
    async with app.state.session_factory() as session:
        restored = await load_smtp_config(session)
        assert not restored.direct_mx and restored.password == "secret"


def test_mx_dns():
    with patch.object(mx.dns.resolver, "resolve") as resolve:
        resolve.return_value = dns.rrset.from_text(
            "example.org.", 60, "IN", "MX", "0 ."
        )
        with pytest.raises(ValueError, match="null MX"):
            mx._exchangers("example.org")
        resolve.side_effect = dns.resolver.NoAnswer
        assert mx._exchangers("example.org") == ["example.org"]


def test_block_private_mx():
    with (
        patch.object(mx.dns.resolver, "resolve_name") as resolve,
        patch.object(mx.socket, "create_connection") as connect,
    ):
        resolve.return_value.addresses.return_value = ["127.0.0.1", "::1", "10.1.2.3"]
        with pytest.raises(OSError):
            mx._PublicSMTP(local_hostname="test")._get_socket("mail.example.org", 25, 5)
        connect.assert_not_called()


def test_no_retry_after_submission():
    message = mx.EmailMessage()
    message["From"] = "bot@example.com"
    with (
        patch.object(mx, "_exchangers", return_value=["first", "second"]),
        patch.object(mx, "_PublicSMTP") as smtp,
    ):
        server = smtp.return_value
        server.connect.return_value = (220, b"Ready")
        server.send_message.side_effect = TimeoutError()
        with pytest.raises(TimeoutError):
            mx.deliver_mx(message, "user@example.org", mx.ssl.create_default_context())
        server.connect.assert_called_once_with("first", 25)
        server.close.assert_called_once()
