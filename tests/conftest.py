from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.models import EmailRecipient, EmailSender, EmailSmtpSettings, utcnow
from app.services import report_engine
from app.services.mail import MailSendError

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PATH = ROOT / "skills" / "offline-report-html" / "assets" / "data.1.0.example.json"
EXAMPLE_V11_PATH = ROOT / "skills" / "offline-report-html" / "assets" / "data.1.example.json"
FIXED_BUILT_AT = datetime(2026, 1, 2, 3, 4, 5)


class FakeMailer:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.send_count = 0
        self.fail_message: str | None = None

    async def send(self, **kwargs) -> None:
        self.send_count += 1
        if self.fail_message:
            raise MailSendError(self.fail_message)
        self.sent.append(kwargs)


@pytest.fixture(scope="session")
def sample_data() -> dict:
    return json.loads(EXAMPLE_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def sample_html(sample_data: dict) -> str:
    return report_engine.render(sample_data, built_at=FIXED_BUILT_AT).html


@pytest.fixture(scope="session")
def sample_data_v11() -> dict:
    return json.loads(EXAMPLE_V11_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def sample_html_v11(sample_data_v11: dict) -> str:
    return report_engine.render(sample_data_v11, built_at=FIXED_BUILT_AT).html


@pytest.fixture
def data_copy(sample_data: dict) -> dict:
    return copy.deepcopy(sample_data)


@pytest.fixture
def data_copy_v11(sample_data_v11: dict) -> dict:
    return copy.deepcopy(sample_data_v11)


@pytest.fixture
def mailer() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        api_token="test-token",
        max_submission_bytes=2 * 1024 * 1024,
        max_html_bytes=1024 * 1024,
    )


@pytest.fixture
async def app(settings: Settings, mailer: FakeMailer):
    application = create_app(settings, mailer=mailer)
    async with application.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield application
    await application.state.engine.dispose()


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as http_client:
        yield http_client


AUTH = {"Authorization": "Bearer test-token"}


async def post_report(
    client: httpx.AsyncClient,
    data: dict,
    html: str,
    *,
    note: str = "",
    jenkins: str = "",
    pipeline: str = "",
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    request_headers = dict(AUTH)
    if headers:
        request_headers.update(headers)
    return await client.post(
        "/api/v1/reports",
        headers=request_headers,
        json={
            "data": data,
            "html": html,
            "note": note,
            "jenkins": jenkins,
            "pipeline": pipeline,
        },
    )


async def add_smtp_settings(
    app,
    host: str = "smtp.example.com",
    *,
    port: int = 587,
    security: str = "starttls",
    username: str = "",
    password: str = "",
) -> None:
    async with app.state.session_factory() as session:
        async with session.begin():
            row = await session.get(EmailSmtpSettings, 1)
            if row is None:
                row = EmailSmtpSettings(id=1)
                session.add(row)
            row.host = host
            row.port = port
            row.security = security
            row.username = username
            row.password = password
            row.updated_at = utcnow()


async def add_sender(
    app,
    email: str = "reports@example.com",
    *,
    name: str = "Reports",
    is_default: bool = True,
) -> int:
    async with app.state.session_factory() as session:
        async with session.begin():
            now = utcnow()
            sender = EmailSender(
                name=name,
                email=email,
                is_default=is_default,
                created_at=now,
                updated_at=now,
            )
            session.add(sender)
            await session.flush()
            return sender.id


async def add_recipient(
    app,
    email: str,
    *,
    name: str = "",
    is_default: bool = False,
) -> int:
    async with app.state.session_factory() as session:
        async with session.begin():
            now = utcnow()
            recipient = EmailRecipient(
                name=name,
                email=email,
                is_default=is_default,
                created_at=now,
                updated_at=now,
            )
            session.add(recipient)
            await session.flush()
            return recipient.id
