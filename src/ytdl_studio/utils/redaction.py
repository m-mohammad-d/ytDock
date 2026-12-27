"""Remove credentials and secrets from anything that can be logged or shown."""

from __future__ import annotations

import re
from collections.abc import Sequence

MASK = "••••••"
REDACTED_ARG = "<redacted>"

# Options whose following value is always secret. Both yt-dlp flags and common
# spelling variants are covered.
SENSITIVE_FLAGS: frozenset[str] = frozenset({
    "--password",
    "-p",
    "--video-password",
    "--http-header",
    "--add-header",
    "--add-headers",
    "--headers",
    "--authorization",
    "--proxy",
    "--cookies",
    "--cookie",
    "--netrc-location",
    "--netrc-cmd",
    "--client-certificate",
    "--client-certificate-key",
    "--twofactor",
    "--username",
    "-u",
    "--user",
    "--api-key",
    "--access-token",
    "--token",
    "--secret",
    "--extractor-args",
})

_SECRET_FLAG_PATTERNS = (
    "password",
    "passwd",
    "pass",
    "token",
    "secret",
    "cookie",
    "authorization",
    "api-key",
    "apikey",
    "client-certificate-key",
    "proxy",
)
# Flags that mention a sensitive word but whose value is not itself a secret.
# ``--cookies-from-browser chrome`` should stay readable in previews.
_SAFE_NON_SECRET_FLAGS: frozenset[str] = frozenset({
    "--cookies-from-browser",
    "--no-cookies-from-browser",
})
_SAFE_NON_SECRET_SUFFIXES = ("-file", "-location", "-directory")

_URL_USERINFO_RE = re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)(?P<userinfo>[^/@\s]+)@")
_AUTH_HEADER_RE = re.compile(
    r"(?i)\b(authorization|proxy-authorization|cookie|set-cookie|x-api-key|x-auth-token)\s*:\s*[^\r\n]+"
)
_KEY_VALUE_RE = re.compile(
    r"(?i)\b(password|passwd|(?:access_|refresh_|auth_)?token|signature|sig|x-amz-signature|secret|api[_-]?key|cookie|authorization)\b(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)"
)


def _is_sensitive_flag(flag: str) -> bool:
    if flag.strip() in {"-P", "-U"}:
        return False
    name = flag.lower().strip()
    if name in _SAFE_NON_SECRET_FLAGS:
        return False
    if name in SENSITIVE_FLAGS:
        return True
    if flag.startswith(("-p", "-u")) and len(flag) > 2:
        return True
    if not name.startswith("-"):
        return False
    if name.endswith(_SAFE_NON_SECRET_SUFFIXES):
        return False
    return any(part in name for part in _SECRET_FLAG_PATTERNS)


def is_sensitive_flag(flag: str) -> bool:
    """Public helper used by the CLI Console to reject secret-bearing presets."""

    return _is_sensitive_flag(flag)


def is_sensitive_argument_token(token: str) -> bool:
    """True when an argv token is (or carries) a credential-bearing flag."""

    candidate = (token or "").strip()
    if not candidate.startswith("-") or candidate == "-":
        return False
    flag = candidate.split("=", 1)[0]
    return is_sensitive_flag(flag)


def contains_credentials(tokens: Sequence[str]) -> bool:
    """Check user-provided arguments before saving a persistent job."""
    return any(is_sensitive_argument_token(t) or redact_text(t) != t for t in tokens)


def sensitive_value_flags() -> frozenset[str]:
    """Flags (long/short forms) whose *next* token is a credential value."""

    return SENSITIVE_FLAGS


def mask_secret_values(text: str, secrets: Sequence[str]) -> str:
    """Replace literal secret values (e.g. user-typed passwords) in output."""

    result = text or ""
    for value in sorted({s for s in secrets if s and len(s) >= 2}, key=len, reverse=True):
        if value in result:
            result = result.replace(value, REDACTED_ARG)
    return result


def redact_text(text: str) -> str:
    """Redact URLs with user-info, auth headers, and key/value secrets."""

    if not text:
        return text
    result = _URL_USERINFO_RE.sub(lambda m: f"{m.group('scheme')}{MASK}@", text)
    result = _AUTH_HEADER_RE.sub(lambda m: m.group(0).split(":", 1)[0] + ": " + REDACTED_ARG, result)
    result = _KEY_VALUE_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED_ARG}", result)
    return result


def redact_args(args: Sequence[str], *, flags_to_mask: frozenset[str] | None = None) -> list[str]:
    """Return a display-safe copy of an argv list.

    ``flags_to_mask`` lets callers add their own sensitive flags (for example
    password-style advanced option definitions).
    """

    extra = flags_to_mask or frozenset()
    masked: list[str] = []
    hide_next = False
    for token in args:
        if hide_next:
            masked.append(REDACTED_ARG)
            hide_next = False
            continue
        if token.startswith("-"):
            if token.startswith(("-p", "-u")) and len(token) > 2:
                masked.append(token[:2] + REDACTED_ARG)
                continue
            # Handle --flag=value form.
            if "=" in token:
                flag, value = token.split("=", 1)
                if _is_sensitive_flag(flag) or flag in extra:
                    masked.append(f"{flag}={REDACTED_ARG}")
                else:
                    masked.append(f"{flag}={redact_text(value)}")
                continue
            masked.append(token)
            if _is_sensitive_flag(token) or token in extra:
                hide_next = True
            continue
        masked.append(redact_text(token))
    return masked


def format_command(args: Sequence[str], *, executable: str = "yt-dlp", flags_to_mask: frozenset[str] | None = None) -> str:
    """Build a human-readable, redacted command preview (never executed)."""

    import shlex

    parts = [executable, *redact_args(args, flags_to_mask=flags_to_mask)]
    return " ".join(shlex.quote(p) if p and any(c.isspace() or c in "\"'\\$`" for c in p) else p for p in parts)
