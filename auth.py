"""Staff session gate and form tokens.

This is a single shared password for a class demonstration. It is not
production authentication: there is no account table, lockout, or password
reset. Credentials and the session secret come from the environment.
"""

import hashlib
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from flask import request, session, url_for


def load_local_env():
    """Read a local .env file without overriding variables already set.

    The file is optional. It is listed in .gitignore and is not a dependency.
    """
    path = Path(__file__).resolve().parent / ".env"
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def secret_key():
    """Return the configured session secret, or a process-only key."""
    configured = os.environ.get("FLASK_SECRET_KEY", "").strip()
    if configured:
        return configured, False
    return secrets.token_hex(32), True


def credentials_configured():
    username = os.environ.get("STAFF_USERNAME", "").strip()
    password = os.environ.get("STAFF_PASSWORD", "")
    return bool(username and password)


def password_matches(username, password):
    """Compare the submitted staff login with the environment values."""
    expected_user = os.environ.get("STAFF_USERNAME", "").strip()
    expected_password = os.environ.get("STAFF_PASSWORD", "")
    if not expected_user or not expected_password:
        return False
    return _same(username or "", expected_user) and _same(password or "", expected_password)


def _same(left, right):
    left_hash = hashlib.sha256(left.encode("utf-8")).hexdigest()
    right_hash = hashlib.sha256(right.encode("utf-8")).hexdigest()
    return secrets.compare_digest(left_hash, right_hash)


def csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_hex(24)
        session["csrf_token"] = token
    return token


def csrf_ok():
    expected = session.get("csrf_token", "")
    sent = request.form.get("csrf_token", "")
    if not expected or not sent or len(expected) != len(sent):
        return False
    return secrets.compare_digest(expected, sent)


def staff_logged_in():
    return bool(session.get("staff_user"))


def safe_staff_target(value):
    """Allow a return path only when it stays inside the staff portal."""
    if not value:
        return url_for("staff_overview")
    candidate = value.strip().rstrip("?")
    parts = urlsplit(candidate)
    if parts.scheme or parts.netloc:
        return url_for("staff_overview")
    path = parts.path or ""
    if not path.startswith("/staff") or path.startswith("//"):
        return url_for("staff_overview")
    if path == "/staff/login" or path.startswith("/staff/login/"):
        return url_for("staff_overview")
    return candidate


def safe_return(default):
    """Use the previous page on this site, otherwise the given fallback."""
    referrer = request.referrer or ""
    if referrer.startswith(request.host_url):
        return referrer
    return default
