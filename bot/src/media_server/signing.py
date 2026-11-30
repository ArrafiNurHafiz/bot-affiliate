"""HMAC-SHA256 signing and verification for temporary media access tokens."""

import base64
import binascii
import hashlib
import hmac
import time


class InvalidMediaTokenError(Exception):
    """Raised when a media token is malformed, tampered with, or expired."""


def _compute_signature(post_id: int, expires_ts: int, secret: str) -> str:
    """Compute hex HMAC-SHA256 signature over ``post_id:expires_ts``."""
    payload = f"{post_id}:{expires_ts}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def sign_media_token(post_id: int, secret: str, expires_ts: int) -> str:
    """Create a URL-safe base64 token encoding ``post_id:expires_ts:sig``."""
    sig = _compute_signature(post_id=post_id, expires_ts=expires_ts, secret=secret)
    raw_token = f"{post_id}:{expires_ts}:{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw_token).decode("ascii")


def verify_media_token(token: str, secret: str, now_ts: int | None = None) -> int:
    """Verify a signed media token and return its ``post_id``."""
    if not token:
        raise InvalidMediaTokenError("Empty media token")

    try:
        raw_bytes = base64.urlsafe_b64decode(token.encode("ascii"))
        decoded = raw_bytes.decode("utf-8")
    except (binascii.Error, UnicodeEncodeError, UnicodeDecodeError, ValueError) as exc:
        raise InvalidMediaTokenError("Malformed media token encoding") from exc

    parts = decoded.split(":")
    if len(parts) != 3:
        raise InvalidMediaTokenError("Malformed media token structure")

    post_id_str, expires_str, sig = parts
    try:
        post_id = int(post_id_str)
        expires_ts = int(expires_str)
    except ValueError as exc:
        raise InvalidMediaTokenError("Malformed media token fields") from exc

    expected_sig = _compute_signature(
        post_id=post_id,
        expires_ts=expires_ts,
        secret=secret,
    )
    if not hmac.compare_digest(sig, expected_sig):
        raise InvalidMediaTokenError("Invalid media token signature")

    current_ts = int(time.time()) if now_ts is None else now_ts
    if expires_ts < current_ts:
        raise InvalidMediaTokenError("Media token expired")

    return post_id
