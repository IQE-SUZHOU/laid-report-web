from __future__ import annotations

import asyncio
import logging
import ssl
from dataclasses import dataclass

from ldap3 import ANONYMOUS, SIMPLE, SUBTREE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars

from app.config import Settings

logger = logging.getLogger(__name__)

_SIZE_LIMIT_EXCEEDED = 4
_INVALID_CREDENTIALS = 49


@dataclass(frozen=True)
class AuthenticatedUser:
    username: str
    display_name: str
    dn: str


class LdapUnavailable(Exception):
    """The directory could not be reached or rejected the service configuration."""


class LdapAuthenticator:
    def __init__(self, settings: Settings):
        self.url = settings.ldap_url
        self.use_ssl = self.url.lower().startswith("ldaps://")
        self.starttls = settings.ldap_starttls and not self.use_ssl
        self.base_dn = settings.ldap_base_dn
        self.bind_dn = settings.ldap_bind_dn
        self.bind_password = settings.ldap_bind_password
        self.user_filter = settings.ldap_user_filter
        self.name_attr = settings.ldap_name_attr
        self.timeout = settings.ldap_timeout_seconds
        self.server = Server(
            self.url,
            use_ssl=self.use_ssl,
            tls=Tls(
                validate=ssl.CERT_REQUIRED,
                ca_certs_file=settings.ldap_ca_cert or None,
            ),
            connect_timeout=self.timeout,
        )

    async def authenticate(
        self, username: str, password: str
    ) -> AuthenticatedUser | None:
        if not username or not password:
            return None
        try:
            return await asyncio.to_thread(self._authenticate_sync, username, password)
        except LDAPException as exc:
            raise LdapUnavailable(str(exc)) from exc

    def _connect(self, user: str | None, password: str | None) -> Connection:
        connection = Connection(
            self.server,
            user=user,
            password=password,
            authentication=SIMPLE if user else ANONYMOUS,
            receive_timeout=self.timeout,
            raise_exceptions=False,
        )
        connection.open()
        if self.starttls:
            connection.start_tls()
        return connection

    def _authenticate_sync(self, username: str, password: str) -> AuthenticatedUser | None:
        if "{username}" not in self.user_filter:
            raise LdapUnavailable(
                "LDAP_USER_FILTER must contain the {username} placeholder"
            )
        search_filter = self.user_filter.replace(
            "{username}", escape_filter_chars(username)
        )

        service = None
        try:
            service = self._connect(self.bind_dn or None, self.bind_password or None)
            if not service.bind():
                raise LdapUnavailable(
                    "LDAP service bind failed: "
                    f"{service.result.get('description', 'unknown error')}"
                )
            service.search(
                search_base=self.base_dn,
                search_filter=search_filter,
                search_scope=SUBTREE,
                attributes=[self.name_attr, "cn"],
                size_limit=2,
            )
            code = service.result.get("result")
            if code == _SIZE_LIMIT_EXCEEDED:
                logger.warning(
                    "LDAP search for %r matched more than one entry; refusing login",
                    username,
                )
                return None
            if code != 0:
                raise LdapUnavailable(
                    "LDAP search failed: "
                    f"{service.result.get('description', 'unknown error')}"
                )
            entries = list(service.entries)
            if len(entries) != 1:
                if len(entries) > 1:
                    logger.warning(
                        "LDAP search for %r matched multiple entries; refusing login",
                        username,
                    )
                return None
            entry = entries[0]
            dn = entry.entry_dn
            display_name = self._display_name(entry, username)
        finally:
            self._unbind(service)

        user_conn = None
        try:
            user_conn = self._connect(dn, password)
            if not user_conn.bind():
                code = user_conn.result.get("result")
                if code == _INVALID_CREDENTIALS:
                    return None
                raise LdapUnavailable(
                    "LDAP user bind failed: "
                    f"{user_conn.result.get('description', 'unknown error')}"
                )
        finally:
            self._unbind(user_conn)

        return AuthenticatedUser(username=username, display_name=display_name, dn=dn)

    def _display_name(self, entry, username: str) -> str:
        attributes = {
            key.lower(): value
            for key, value in (entry.entry_attributes_as_dict or {}).items()
        }
        for attr in (self.name_attr, "cn"):
            value = attributes.get(attr.lower())
            if isinstance(value, (list, tuple)):
                value = value[0] if value else None
            if isinstance(value, bytes):
                value = value.decode("utf-8", "replace")
            if value:
                return str(value)
        return username

    @staticmethod
    def _unbind(connection: Connection | None) -> None:
        if connection is None:
            return
        try:
            connection.unbind()
        except Exception:
            pass
