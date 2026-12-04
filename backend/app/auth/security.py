"""Cryptographic primitives and rate-limiting helpers for OPS-009A / OPS-010A."""

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import logging
import math
import secrets
import threading
import time

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger("opsbridge.auth.security")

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


@dataclass(frozen=True)
class RateLimitDecision:
    """Result of an atomic rate-limit check-and-record operation."""

    allowed: bool
    retry_after_seconds: int
    current_hits: int


class RateLimitBackendError(Exception):
    """Raised when the shared PostgreSQL rate-limit backend fails (fail-closed)."""


def derive_bucket_key(scope: str, raw_key: str) -> str:
    """Derive a bounded, non-PII storage key for rate_limit_buckets."""
    clean_scope = "".join(ch for ch in scope.strip().lower() if ch.isalnum() or ch in {"_", "-"})[:32] or "default"
    normalized = raw_key.strip().lower() or "unknown"
    digest = hashlib.sha256(f"{clean_scope}:{normalized}".encode("utf-8")).hexdigest()[:48]
    return f"{clean_scope}:{digest}"


class SlidingWindowRateLimiter:
    """Thread-safe in-process sliding-window rate limiter (memory mode / unit tests only)."""

    def __init__(self, *, max_keys: int = 10_000) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._max_keys = max_keys

    def check_and_record(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> bool:
        """Record an attempt and return True if within limit, False if rate-limited."""
        return self.check_and_record_decision(
            key,
            limit=limit,
            window_seconds=window_seconds,
        ).allowed

    def check_and_record_decision(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> RateLimitDecision:
        """Record an attempt with stale-key pruning and Retry-After computation."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            # Prune expired entries when cardinality grows
            if len(self._events) >= self._max_keys:
                stale_keys = [
                    existing_key
                    for existing_key, entries in self._events.items()
                    if not entries or entries[-1] <= cutoff
                ]
                for stale_key in stale_keys:
                    del self._events[stale_key]
                while len(self._events) >= self._max_keys:
                    oldest_key = next(iter(self._events))
                    del self._events[oldest_key]

            bucket = self._events.get(key)
            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if not bucket:
                    del self._events[key]
                    bucket = None

            if bucket is not None and len(bucket) >= limit:
                retry_after = max(1, math.ceil(bucket[0] + window_seconds - now))
                return RateLimitDecision(
                    allowed=False,
                    retry_after_seconds=retry_after,
                    current_hits=len(bucket),
                )

            if bucket is None:
                bucket = deque()
                self._events[key] = bucket
            bucket.append(now)
            return RateLimitDecision(
                allowed=True,
                retry_after_seconds=0,
                current_hits=len(bucket),
            )

    def reset(self) -> None:
        """Clear all recorded rate-limit state (intended for tests)."""
        with self._lock:
            self._events.clear()


class PostgresRateLimiter:
    """Shared multi-worker PostgreSQL fixed-window rate limiter with bounded storage."""

    _UPSERT_SQL = text(
        """
        INSERT INTO rate_limit_buckets (
            bucket_key, scope, window_started_at, hit_count, expires_at
        )
        VALUES (:bucket_key, :scope, :now_ts, 1, :new_expires)
        ON CONFLICT (bucket_key) DO UPDATE SET
            window_started_at = CASE
                WHEN rate_limit_buckets.expires_at <= :now_ts THEN :now_ts
                ELSE rate_limit_buckets.window_started_at
            END,
            hit_count = CASE
                WHEN rate_limit_buckets.expires_at <= :now_ts THEN 1
                ELSE rate_limit_buckets.hit_count + 1
            END,
            expires_at = CASE
                WHEN rate_limit_buckets.expires_at <= :now_ts THEN :new_expires
                ELSE rate_limit_buckets.expires_at
            END
        RETURNING hit_count, expires_at
        """
    )
    _PURGE_SQL = text(
        "DELETE FROM rate_limit_buckets WHERE expires_at <= :now_ts"
    )

    def __init__(self) -> None:
        self._cleanup_lock = threading.Lock()
        self._last_cleanup_monotonic: float = 0.0

    def _should_cleanup(self, cleanup_interval_seconds: int) -> bool:
        now_mono = time.monotonic()
        with self._cleanup_lock:
            if (now_mono - self._last_cleanup_monotonic) >= cleanup_interval_seconds:
                self._last_cleanup_monotonic = now_mono
                return True
            return False

    def check_and_record(
        self,
        bind: Engine | Connection,
        *,
        scope: str,
        raw_key: str,
        limit: int,
        window_seconds: int,
        now: datetime | None = None,
        cleanup_interval_seconds: int = 60,
    ) -> RateLimitDecision:
        """Atomically record a hit in PostgreSQL using an independent short transaction."""
        ts = now or datetime.now(UTC)
        new_expires = ts + timedelta(seconds=window_seconds)
        bucket_key = derive_bucket_key(scope, raw_key)
        clean_scope = scope.strip().lower()[:40] or "default"

        try:
            engine = bind.engine if isinstance(bind, Connection) else bind
            with engine.begin() as conn:
                row = conn.execute(
                    self._UPSERT_SQL,
                    {
                        "bucket_key": bucket_key,
                        "scope": clean_scope,
                        "now_ts": ts,
                        "new_expires": new_expires,
                    },
                ).one()
                if self._should_cleanup(cleanup_interval_seconds):
                    conn.execute(self._PURGE_SQL, {"now_ts": ts})
        except SQLAlchemyError as exc:
            logger.error(
                "PostgreSQL rate limiter backend error for scope '%s': %s",
                clean_scope,
                exc.__class__.__name__,
            )
            raise RateLimitBackendError("Shared rate-limit backend unavailable.") from exc

        hit_count = int(row[0])
        expires_at = row[1]
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if hit_count > limit:
            retry_after = max(1, math.ceil((expires_at - ts).total_seconds()))
            return RateLimitDecision(
                allowed=False,
                retry_after_seconds=retry_after,
                current_hits=hit_count,
            )
        return RateLimitDecision(
            allowed=True,
            retry_after_seconds=0,
            current_hits=hit_count,
        )

    def purge_expired(
        self,
        bind: Engine | Connection,
        *,
        now: datetime | None = None,
    ) -> int:
        """Delete expired buckets and return the deleted row count."""
        ts = now or datetime.now(UTC)
        engine = bind.engine if isinstance(bind, Connection) else bind
        with engine.begin() as conn:
            result = conn.execute(self._PURGE_SQL, {"now_ts": ts})
            return int(result.rowcount or 0)

    def reset(self, bind: Engine | Connection | None = None) -> None:
        """Clear persisted rate-limit buckets (intended for isolated test cleanup)."""
        with self._cleanup_lock:
            self._last_cleanup_monotonic = 0.0
        if bind is None:
            return
        engine = bind.engine if isinstance(bind, Connection) else bind
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM rate_limit_buckets"))


login_ip_rate_limiter = SlidingWindowRateLimiter()
postgres_rate_limiter = PostgresRateLimiter()
