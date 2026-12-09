import base64
import hashlib
import hmac
import time


def secrets_equal(left: str, right: str) -> bool:
    left_bytes = left.encode()
    right_bytes = right.encode()
    if len(left_bytes) != len(right_bytes):
        hmac.compare_digest(right_bytes, right_bytes)
        return False
    return hmac.compare_digest(left_bytes, right_bytes)


def issue_token(subject: str, secret: str, ttl_seconds: int = 14 * 24 * 3600) -> str:
    expires = int(time.time()) + ttl_seconds
    payload = f"{subject}|{expires}"
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    raw = f"{payload}|{signature}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def read_token(token: str, secret: str) -> str | None:
    try:
        padded = token + ("=" * (-len(token) % 4))
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
        subject, expires, signature = raw.rsplit("|", 2)
        expected = hmac.new(
            secret.encode(),
            f"{subject}|{expires}".encode(),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return None
        if int(expires) < time.time():
            return None
        return subject
    except Exception:
        return None
