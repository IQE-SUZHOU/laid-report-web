"""Direct delivery to public mail exchangers without relay credentials."""

import ipaddress
import smtplib
import socket
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import dns.exception
import dns.resolver


def _exchangers(domain: str) -> list[str]:
    try:
        records = dns.resolver.resolve(domain, "MX", search=False, lifetime=5)
    except dns.resolver.NoAnswer:
        return [domain]  # Implicit MX when the domain has no MX records.
    hosts = [
        r.exchange.to_text(omit_final_dot=True)
        for r in sorted(records, key=lambda r: r.preference)
        if r.exchange.labels != (b"",)
    ]
    if not hosts:
        raise ValueError(f"{domain} does not accept email (null MX)")
    return hosts


class _PublicSMTP(smtplib.SMTP):
    def _get_socket(self, host, port, timeout):
        # Pin the checked address while keeping the MX hostname for TLS.
        answers = dns.resolver.resolve_name(host, search=False, lifetime=5)
        error = OSError(f"No usable public address for {host}")
        for address in answers.addresses():
            ip = ipaddress.ip_address(address)
            if not ip.is_global or ip.is_multicast or ip.is_reserved:
                continue
            try:
                return socket.create_connection((str(ip), port), timeout)
            except OSError as exc:
                error = exc
        raise error


def deliver_mx(message: EmailMessage, recipient: str, context: ssl.SSLContext) -> None:
    domain = recipient.rsplit("@", 1)[1].encode("idna").decode("ascii")
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=message["From"].addresses[0].domain)
    for host in _exchangers(domain):
        client = _PublicSMTP(timeout=10)
        try:
            try:
                client._host = host  # TLS server name on Python versions where connect does not set it.
                code, reply = client.connect(host, 25)
                if code != 220:
                    raise smtplib.SMTPConnectError(code, reply)
                client.starttls(context=context)
            except (OSError, dns.exception.DNSException) as exc:
                failure = exc
                continue
            # Never retry after submission starts. Acceptance may be ambiguous.
            client.send_message(message, to_addrs=[recipient])
            return
        finally:
            client.close()
    raise OSError(
        f"Cannot establish secure MX delivery to {domain}: {failure}"
    ) from failure
