from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.auth import LoginThrottle, get_current_user, safe_next_url
from app.services.ldap_auth import LdapUnavailable
from app.templating import templates

logger = logging.getLogger(__name__)

router = APIRouter()

_INVALID_CREDENTIALS_MESSAGE = "Invalid username or password"
_UNAVAILABLE_MESSAGE = "Authentication service is temporarily unavailable"
_THROTTLED_MESSAGE = "Too many failed attempts. Please try again later."


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _clean_username(value: str) -> str:
    printable = "".join(ch for ch in value if ch.isprintable())
    return printable.strip()[:256]


def _login_page(request: Request, *, next_url: str, error: str | None, username: str = "", status_code: int = 200):
    return templates.TemplateResponse(
        request,
        "auth/login.html",
        {"next_url": next_url, "error": error, "username": username},
        status_code=status_code,
    )


@router.get("/login")
async def login_page(request: Request):
    if not request.app.state.auth_enabled:
        return RedirectResponse("/reports", status_code=303)
    next_url = safe_next_url(request.query_params.get("next"))
    if get_current_user(request) is not None:
        return RedirectResponse(next_url, status_code=303)
    return _login_page(request, next_url=next_url, error=None)


@router.post("/login")
async def login_submit(
    request: Request,
    username: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    next: Annotated[str, Form()] = "",
):
    if not request.app.state.auth_enabled:
        return RedirectResponse("/reports", status_code=303)

    next_url = safe_next_url(next)
    username = _clean_username(username)
    ip = _client_ip(request)
    key = (ip, username.lower())
    throttle: LoginThrottle = request.app.state.login_throttle

    if throttle.is_limited(key):
        logger.warning("LDAP login throttled ip=%s user=%r", ip, username)
        return _login_page(
            request,
            next_url=next_url,
            error=_THROTTLED_MESSAGE,
            username=username,
            status_code=429,
        )

    if not username or not password:
        throttle.record_failure(key)
        return _login_page(
            request,
            next_url=next_url,
            error=_INVALID_CREDENTIALS_MESSAGE,
            username=username,
            status_code=401,
        )

    try:
        user = await request.app.state.ldap.authenticate(username, password)
    except LdapUnavailable as exc:
        logger.error("LDAP unavailable during login ip=%s user=%r: %s", ip, username, exc)
        return _login_page(
            request,
            next_url=next_url,
            error=_UNAVAILABLE_MESSAGE,
            username=username,
            status_code=503,
        )

    if user is None:
        throttle.record_failure(key)
        logger.info("LDAP login failed ip=%s user=%r", ip, username)
        return _login_page(
            request,
            next_url=next_url,
            error=_INVALID_CREDENTIALS_MESSAGE,
            username=username,
            status_code=401,
        )

    throttle.reset(key)
    request.session.clear()
    request.session.update(
        {
            "username": user.username,
            "display_name": user.display_name,
            "dn": user.dn,
        }
    )
    logger.info("LDAP login succeeded ip=%s user=%r", ip, user.username)
    return RedirectResponse(next_url, status_code=303)


@router.post("/logout")
async def logout(request: Request):
    if request.app.state.auth_enabled:
        request.session.clear()
        return RedirectResponse("/login", status_code=303)
    return RedirectResponse("/reports", status_code=303)
