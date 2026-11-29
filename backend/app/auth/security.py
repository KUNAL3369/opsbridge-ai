"""Cryptographic primitives and login rate-limiting helpers for OPS-009A."""

from collections import defaultdict, deque
import hashlib
import secrets
import threading
import time

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

# Precomputed dummy Argon2id hash so unknown/locked/inactive login attempts
# execute equivalent Argon2id verification work, mitigating timing enumeration.
_DUMMY_PASSWORD_HASH: str = _PASSWORD_HASHER.hash(
    "opsbridge-constant-time-dummy-password-verification"
)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a persisted Argon2id hash."""
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, plain_password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy_password(plain_password: str) -> None:
    """Run constant-cost dummy Argon2id verification for non-existent or locked accounts."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)


def needs_rehash(password_hash: str) -> bool:
    """Return True when persisted hash parameters should be upgraded transparently."""
    try:
        return bool(_PASSWORD_HASHER.check_needs_rehash(password_hash))
    except InvalidHashError:
        return False


def generate_opaque_token() -> str:
    """Generate a high-entropy URL-safe opaque token (256-bit random)."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of an opaque session or CSRF token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    """Compare two sensitive strings in constant time."""
    return secrets.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


class SlidingWindowRateLimiter:
    """Thread-safe in-process sliding-window rate limiter (per IP / key)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> bool:
        """Record an attempt and return True if within limit, False if rate-limited."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._events[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def reset(self) -> None:
        """Clear all recorded rate-limit state (intended for tests)."""
        with self._lock:
            self._events.clear()


login_ip_rate_limiter = SlidingWindowRateLimiter()
