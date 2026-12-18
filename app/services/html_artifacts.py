from __future__ import annotations

import hashlib
import re
import zlib

from app.services.diagnostics import Issue

_AUTOLOAD_PATTERNS = (
    (re.compile(r"<script\b[^>]*\bsrc\s*=", re.I), "external script"),
    (re.compile(r"<link\b[^>]*\bhref\s*=", re.I), "external link resource"),
    (re.compile(r"@import\b", re.I), "CSS @import"),
    (re.compile(r"url\(\s*['\"]?(?!data:|#)", re.I), "external stylesheet resource"),
    (
        re.compile(
            r"<(?:img|iframe|source|video|audio|embed|object)\b[^>]*\bsrc\s*=\s*['\"]?(?!data:)",
            re.I,
        ),
        "external media resource",
    ),
    (re.compile(r"\bsrcset\s*=", re.I), "responsive image resource"),
    (re.compile(r"<base\b", re.I), "base tag"),
    (re.compile(r"<meta\b[^>]*http-equiv\s*=\s*['\"]?refresh", re.I), "meta refresh"),
)


def validate_html(html: str, *, max_bytes: int) -> list[Issue]:
    errors: list[Issue] = []
    if not isinstance(html, str) or not html.strip():
        return [Issue("html", "HTML cannot be empty")]
    try:
        raw = html.encode("utf-8")
    except UnicodeEncodeError:
        return [Issue("html", "HTML contains characters that cannot be encoded")]
    if len(raw) > max_bytes:
        errors.append(Issue("html", f"HTML exceeds the {max_bytes}-byte limit"))
    if "\x00" in html:
        errors.append(Issue("html", "HTML contains a NUL character"))
    if not re.search(r"<html(?:\s|>)", html, re.I):
        errors.append(Issue("html", "Not a complete HTML document: missing <html>"))
    if not re.search(r"</html>\s*$", html, re.I):
        errors.append(Issue("html", "Not a complete HTML document: must end with </html>"))
    for pattern, label in _AUTOLOAD_PATTERNS:
        if pattern.search(html):
            errors.append(Issue("html", f"HTML is not self-contained: found {label}"))
    return errors


def sha256_hex(data: bytes | str) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def compress_html(html: str) -> tuple[bytes, str]:
    return zlib.compress(html.encode("utf-8"), level=6), "zlib"


def decompress_html(blob: bytes, codec: str) -> str:
    if codec != "zlib":
        raise ValueError(f"Unsupported HTML codec: {codec}")
    return zlib.decompress(blob).decode("utf-8")
