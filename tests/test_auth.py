from __future__ import annotations

import httpx
import pytest
from conftest import post_report

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.services.ldap_auth import AuthenticatedUser, LdapUnavailable


class FakeLdapAuthenticator:
    def __init__(self, users: dict[str, str] | None = None):
        self.users = {"alice": "secret"} if users is None else users
        self.calls: list[tuple[str, str]] = []
        self.unavailable = False

    async def authenticate(self, username: str, password: str):
        self.calls.append((username, password))
        if self.unavailable:
            raise LdapUnavailable("directory down")
        if self.users.get(username) == password:
            return AuthenticatedUser(
                username=username,
                display_name=f"{username.title()} Example",
                dn=f"uid={username},dc=example,dc=com",
            )
        return None


@pytest.fixture
def ldap() -> FakeLdapAuthenticator:
    return FakeLdapAuthenticator()


@pytest.fixture
def auth_settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'auth.db'}",
        api_token="test-token",
        ldap_url="ldaps://ldap.example.com",
        ldap_base_dn="dc=example,dc=com",
        session_secret="test-session-secret",
    )


@pytest.fixture
async def auth_app(auth_settings, mailer, ldap):
    application = create_app(auth_settings, mailer=mailer, ldap_authenticator=ldap)
    async with application.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield application
    await application.state.engine.dispose()


@pytest.fixture
async def auth_client(auth_app):
    transport = httpx.ASGITransport(app=auth_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as http_client:
        yield http_client


async def login(client: httpx.AsyncClient, username="alice", password="secret", next=""):
    return await client.post(
        "/login",
        data={"username": username, "password": password, "next": next},
        follow_redirects=False,
    )


async def test_unauthenticated_pages_redirect_to_login(auth_client):
    resp = await auth_client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=%2F"

    resp = await auth_client.get("/reports", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=%2Freports"

    resp = await auth_client.get("/reports/7?v=2", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=%2Freports%2F7%3Fv%3D2"

    resp = await auth_client.get("/email", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=%2Femail"


async def test_htmx_unauthenticated_returns_hx_redirect(auth_client):
    resp = await auth_client.get(
        "/reports", headers={"HX-Request": "true"}, follow_redirects=False
    )
    assert resp.status_code == 200
    assert resp.headers["hx-redirect"] == "/login?next=%2Freports"


async def test_unauthenticated_mutation_is_blocked_and_does_not_execute(
    auth_client, sample_data, sample_html
):
    uploaded = await post_report(auth_client, sample_data, sample_html)
    report_id = uploaded.json()["report_id"]
    resp = await auth_client.post(
        f"/reports/{report_id}/delete", follow_redirects=False
    )
    assert resp.status_code == 303
    assert resp.headers["location"].startswith("/login?next=")

    login_resp = await login(auth_client)
    assert login_resp.status_code == 303
    page = await auth_client.get(f"/reports/{report_id}")
    assert page.status_code == 200


async def test_login_success_sets_session_and_returns_to_next(auth_client):
    resp = await login(auth_client, next="/email")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/email"
    assert "reportweb_session" in auth_client.cookies

    page = await auth_client.get("/email")
    assert page.status_code == 200
    assert "Alice Example" in page.text
    assert "Sign out" in page.text

    reports = await auth_client.get("/reports")
    assert reports.status_code == 200


async def test_root_returns_home_after_login(auth_client):
    resp = await login(auth_client, next="/")
    assert resp.status_code == 303
    assert resp.headers["location"] == "/"
    home = await auth_client.get("/")
    assert home.status_code == 200
    assert "Total reports" in home.text
    assert "Home" in home.text


async def test_login_failure_and_empty_credentials(auth_client, ldap):
    resp = await login(auth_client, password="wrong")
    assert resp.status_code == 401
    assert "Invalid username or password" in resp.text
    assert len(ldap.calls) == 1

    resp = await login(auth_client, password="")
    assert resp.status_code == 401
    assert len(ldap.calls) == 1

    resp = await login(auth_client, username="")
    assert resp.status_code == 401
    assert len(ldap.calls) == 1

    resp = await auth_client.get("/reports", follow_redirects=False)
    assert resp.status_code == 303


async def test_ldap_unavailable_returns_503(auth_client, ldap):
    ldap.unavailable = True
    resp = await login(auth_client)
    assert resp.status_code == 503
    assert "Authentication service is temporarily unavailable" in resp.text
    page = await auth_client.get("/reports", follow_redirects=False)
    assert page.status_code == 303


async def test_repeated_failures_are_throttled(auth_client, ldap):
    for _ in range(5):
        resp = await login(auth_client, password="wrong")
        assert resp.status_code == 401
    assert len(ldap.calls) == 5

    resp = await login(auth_client)
    assert resp.status_code == 429
    assert "Too many failed attempts" in resp.text
    assert len(ldap.calls) == 5


@pytest.mark.parametrize(
    "target", ["https://evil.example/", "//evil.example/x", "evil", "/\\evil"]
)
async def test_unsafe_next_falls_back_to_reports(auth_client, target):
    resp = await login(auth_client, next=target)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/reports"


async def test_logout_clears_session(auth_client):
    await login(auth_client)
    assert (await auth_client.get("/reports")).status_code == 200

    resp = await auth_client.post("/logout", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"

    resp = await auth_client.get("/reports", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=%2Freports"


async def test_login_page_and_static_are_public(auth_client):
    page = await auth_client.get("/login")
    assert page.status_code == 200
    assert "Sign in" in page.text

    css = await auth_client.get("/static/css/app.css")
    assert css.status_code == 200


async def test_upload_api_still_uses_bearer_token(auth_client, sample_data, sample_html):
    resp = await post_report(auth_client, sample_data, sample_html)
    assert resp.status_code == 201

    unauthorized = await auth_client.post(
        "/api/v1/reports", json={"data": sample_data, "html": sample_html}
    )
    assert unauthorized.status_code == 401


def test_ldap_settings_are_validated(auth_settings):
    broken = auth_settings.model_copy(
        update={"ldap_base_dn": "", "session_secret": ""}
    )
    with pytest.raises(ValueError) as exc_info:
        create_app(broken)
    message = str(exc_info.value)
    assert "LDAP_BASE_DN" in message
    assert "SESSION_SECRET" in message

    bad_url = auth_settings.model_copy(update={"ldap_url": "http://ldap.example.com"})
    with pytest.raises(ValueError):
        create_app(bad_url)


async def test_auth_disabled_keeps_pages_open(client, app):
    assert app.state.auth_enabled is False
    resp = await client.get("/reports")
    assert resp.status_code == 200
    assert "Sign out" not in resp.text

    resp = await client.get("/login", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/reports"
