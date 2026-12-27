"""Validation and privacy helpers for authentication-related options."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ytdl_studio.core.exceptions import ValidationError

_KNOWN_BROWSERS = {"brave", "chrome", "chromium", "edge", "firefox", "opera", "safari", "vivaldi", "whale"}
_CREDENTIAL_KEYS = ("cookies", "password", "video_password", "twofactor", "netrc_cmd", "client_certificate_password", "ap_password")


@dataclass(frozen=True)
class AuthSummary:
    """Non-sensitive description of the active authentication configuration."""

    uses_cookies: bool
    cookies_from_browser: str
    cookie_file_configured: bool
    uses_netrc: bool
    uses_account_login: bool
    uses_client_certificate: bool

    @property
    def label(self) -> str:
        parts: list[str] = []
        if self.cookies_from_browser:
            parts.append(f"Browser cookies ({self.cookies_from_browser.split(':', 1)[0]})")
        if self.cookie_file_configured:
            parts.append("Cookie file")
        if self.uses_account_login:
            parts.append("Account login")
        if self.uses_netrc:
            parts.append(".netrc")
        if self.uses_client_certificate:
            parts.append("Client certificate")
        return " + ".join(parts) if parts else "None"


class CookieService:
    """Keeps cookie/auth paths valid without ever logging their contents."""

    def validate_auth(self, advanced_values: dict[str, Any]) -> list[str]:
        """Validate authentication-related advanced values; return problems.

        Raises nothing; the caller decides whether to surface warnings or block.
        """

        problems: list[str] = []
        cookie_path = str(advanced_values.get("cookies") or "").strip()
        if cookie_path:
            path = Path(cookie_path).expanduser()
            if not path.exists() or not path.is_file():
                problems.append(f"Cookie file does not exist: {path}")
            elif not os.access(path, os.R_OK):
                problems.append(f"Cookie file is not readable: {path}")
            else:
                try:
                    with path.open("rb") as handle:
                        head = handle.read(256)
                    if b"# Netscape HTTP Cookie File" not in head and b"# HTTP Cookie File" not in head and b"\t" not in head:
                        problems.append("Cookie file does not look like a Netscape-format cookie file.")
                except OSError as exc:
                    problems.append(f"Could not read cookie file: {exc}")

        browser = str(advanced_values.get("cookies_from_browser") or "").strip()
        if browser:
            name = browser.split(":", 1)[0].split("+", 1)[0].strip().lower()
            if not name or name.startswith("-"):
                problems.append("Cookies-from-browser needs a browser name such as chrome or firefox.")
            elif name not in _KNOWN_BROWSERS:
                problems.append(
                    f"Unknown browser “{name}”. Common values: " + ", ".join(sorted(_KNOWN_BROWSERS)) + "."
                )
            if cookie_path:
                # yt-dlp allows both; it loads both sources. Not a problem.
                pass

        netrc_location = str(advanced_values.get("netrc_location") or "").strip()
        if netrc_location:
            path = Path(netrc_location).expanduser()
            if not path.is_file():
                problems.append(f".netrc file does not exist: {path}")

        cert_path = str(advanced_values.get("client_certificate") or "").strip()
        if cert_path and not Path(cert_path).expanduser().is_file():
            problems.append(f"Client certificate file does not exist: {Path(cert_path).expanduser()}")
        cert_key = str(advanced_values.get("client_certificate_key") or "").strip()
        if cert_key and not Path(cert_key).expanduser().is_file():
            problems.append(f"Client certificate key file does not exist: {Path(cert_key).expanduser()}")
        if cert_key and not cert_path:
            problems.append("A client certificate key was set without a client certificate.")
        return problems

    def validate_or_raise(self, advanced_values: dict[str, Any]) -> None:
        problems = self.validate_auth(advanced_values)
        if problems:
            raise ValidationError("Authentication configuration problem: " + " ".join(problems))

    def summarize(self, advanced_values: dict[str, Any]) -> AuthSummary:
        return AuthSummary(
            uses_cookies=bool(advanced_values.get("cookies") or advanced_values.get("cookies_from_browser")),
            cookies_from_browser=str(advanced_values.get("cookies_from_browser") or "").strip(),
            cookie_file_configured=bool(str(advanced_values.get("cookies") or "").strip()),
            uses_netrc=bool(advanced_values.get("netrc")),
            uses_account_login=bool(advanced_values.get("username") or advanced_values.get("password") or advanced_values.get("ap_username")),
            uses_client_certificate=bool(advanced_values.get("client_certificate")),
        )

    def contains_secret_values(self, advanced_values: dict[str, Any]) -> bool:
        return any(bool(advanced_values.get(key)) for key in _CREDENTIAL_KEYS)
