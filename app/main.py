from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.auth import LoginRequired, LoginThrottle
from app.config import Settings, get_settings
from app.db import create_engine, create_session_factory
from app.middleware import BodySizeLimitMiddleware, SameOriginMiddleware
from app.routers import api, auth, email, home, reports
from app.services.ldap_auth import LdapAuthenticator
from app.services.mail import SmtpMailer
from app.services.report_engine import Renderer
from app.templating import templates

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
_REQUIRED_LDAP_SETTINGS = ("ldap_base_dn", "ldap_user_filter", "session_secret")


def _validate_auth_settings(settings: Settings) -> None:
    if not settings.ldap_url:
        return
    scheme = settings.ldap_url.lower()
    if not scheme.startswith(("ldap://", "ldaps://")):
        raise ValueError("LDAP_URL must start with ldap:// or ldaps://")
    missing = [
        name.upper()
        for name in _REQUIRED_LDAP_SETTINGS
        if not getattr(settings, name)
    ]
    if missing:
        raise ValueError(
            "LDAP_URL is set but required settings are missing: " + ", ".join(missing)
        )
    if scheme.startswith("ldap://") and not settings.ldap_starttls:
        logger.warning(
            "LDAP_URL uses plain ldap:// without STARTTLS; credentials are sent unencrypted"
        )


def create_app(
    settings: Settings | None = None,
    *,
    mailer=None,
    renderer=None,
    ldap_authenticator=None,
) -> FastAPI:
    settings = settings or get_settings()
    _validate_auth_settings(settings)
    auth_enabled = bool(settings.ldap_url)
    engine = create_engine(settings.database_url, echo=settings.debug)
    session_factory = create_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title="Report Hub",
        description="Manage, view, edit, version, and email offline HTML test reports.",
        version="1.0.0",
        debug=settings.debug,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.mailer = mailer if mailer is not None else SmtpMailer()
    app.state.renderer = (
        renderer if renderer is not None else Renderer(settings.render_concurrency)
    )
    app.state.auth_enabled = auth_enabled
    app.state.login_throttle = LoginThrottle()
    app.state.ldap = (
        ldap_authenticator
        if ldap_authenticator is not None
        else LdapAuthenticator(settings)
        if auth_enabled
        else None
    )

    app.add_middleware(
        BodySizeLimitMiddleware,
        max_bytes=settings.max_submission_bytes,
        prefix="/api/",
    )
    app.add_middleware(SameOriginMiddleware)
    if auth_enabled:
        app.add_middleware(
            SessionMiddleware,
            secret_key=settings.session_secret,
            session_cookie="reportweb_session",
            max_age=settings.session_max_age_seconds,
            same_site="lax",
            https_only=settings.session_cookie_secure,
        )

    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                {"detail": exc.detail},
                status_code=exc.status_code,
                headers=exc.headers,
            )
        return templates.TemplateResponse(
            request,
            "error.html",
            {"status": exc.status_code, "detail": exc.detail},
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(LoginRequired)
    async def login_required_handler(request: Request, exc: LoginRequired):
        login_url = "/login"
        if exc.next_url:
            login_url = f"/login?{urlencode({'next': exc.next_url})}"
        if request.headers.get("HX-Request", "").lower() == "true":
            return Response(status_code=200, headers={"HX-Redirect": login_url})
        return RedirectResponse(login_url, status_code=303)

    app.include_router(api.router)
    app.include_router(auth.router)
    app.include_router(home.router)
    app.include_router(email.router)
    app.include_router(reports.router)
    return app


app = create_app()
