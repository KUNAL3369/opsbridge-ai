"""Server-HMAC-protected numeric OTP challenges with atomic row locking and cooldowns."""

from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import desc, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth.service import AuthServiceError, enforce_rate_limit
from app.core.config import Settings
from app.models.auth import OtpChallenge, User
from app.notifications.whatsapp_providers import (
    is_valid_phone,
    mask_phone,
    normalize_phone,
)


class OtpFeatureDisabledError(AuthServiceError):
    """Raised when experimental WhatsApp/OTP verification is disabled."""

    def __init__(self, detail: str = "OTP verification is disabled in this deployment.") -> None:
        super().__init__(
            status_code=409,
            error_code="otp_feature_disabled",
            detail=detail,
        )


class OtpChallengeError(AuthServiceError):
    """Raised on OTP cooldown, expiration, attempt exhaustion, or verification failure."""

    def __init__(
        self,
        detail: str,
        *,
        status_code: int = 400,
        error_code: str = "invalid_otp_challenge",
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(
            status_code=status_code,
            error_code=error_code,
            detail=detail,
        )
        if retry_after_seconds is not None:
            self.retry_after_seconds = retry_after_seconds


def generate_numeric_otp(length: int = 6) -> str:
    """Generate a CSPRNG numeric OTP string (zero-padded via secrets.choice)."""
    if length < 6 or length > 8:
        raise ValueError("OTP length must be 6..8 digits.")
    return "".join(secrets.choice("0123456789") for _ in range(length))


def _resolve_hmac_secret(settings: Settings) -> bytes:
    if settings.otp_hmac_secret is not None:
        raw = settings.otp_hmac_secret.get_secret_value().strip()
        if raw:
            return raw.encode("utf-8")
    if settings.app_env.strip().lower() == "production":
        raise OtpFeatureDisabledError("OTP secret is not configured for production.")
    # Ephemeral non-prod test/dev fallback only when otp_hmac_secret is unset in non-production
    return b"opsbridge-nonprod-otp-hmac-key"


def compute_otp_verifier_hmac(
    *,
    otp_code: str,
    challenge_id: uuid.UUID,
    user_id: uuid.UUID,
    purpose: str,
    channel: str,
    secret_bytes: bytes,
) -> str:
    """Compute keyed HMAC-SHA256 verifier binding numeric OTP to challenge, user, purpose, and channel."""
    msg = f"{challenge_id}:{user_id}:{purpose}:{channel}:{otp_code.strip()}".encode("utf-8")
    return hmac.new(secret_bytes, msg, hashlib.sha256).hexdigest()


def verify_otp_verifier_hmac(
    *,
    otp_code: str,
    challenge: OtpChallenge,
    secret_bytes: bytes,
) -> bool:
    """Verify submitted OTP in constant time against challenge HMAC verifier."""
    expected = compute_otp_verifier_hmac(
        otp_code=otp_code,
        challenge_id=challenge.id,
        user_id=challenge.user_id,
        purpose=challenge.purpose,
        channel=challenge.channel,
        secret_bytes=secret_bytes,
    )
    return hmac.compare_digest(expected, challenge.otp_verifier_hmac)


def issue_otp_challenge(
    db: Session,
    *,
    user: User,
    purpose: str,
    channel: str,
    destination_raw: str,
    settings: Settings,
    client_ip: str | None,
) -> tuple[OtpChallenge, str]:
    """Create a fresh HMAC-bound OTP challenge with cooldown, rate limit, and prior invalidation."""
    ip_key = (client_ip or "unknown").strip() or "unknown"
    enforce_rate_limit(
        db,
        settings=settings,
        scope="otp_issue_ip",
        raw_key=ip_key,
        limit=settings.auth_ip_rate_limit_attempts,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        detail="Too many verification code requests. Please try again later.",
    )
    enforce_rate_limit(
        db,
        settings=settings,
        scope="otp_issue_user",
        raw_key=f"{user.id}:{purpose}",
        limit=settings.auth_recovery_rate_limit_attempts,
        window_seconds=settings.auth_recovery_rate_limit_window_seconds,
        detail="Too many verification code requests for this account. Please try again later.",
    )

    clean_dest = normalize_phone(destination_raw) if channel == "whatsapp" else destination_raw.strip()
    if channel == "whatsapp" and not is_valid_phone(clean_dest):
        raise OtpChallengeError(
            "Invalid phone number format for OTP challenge.",
            status_code=422,
            error_code="invalid_phone_number",
        )
    dest_masked = mask_phone(clean_dest) if channel == "whatsapp" else "***"

    secret_bytes = _resolve_hmac_secret(settings)
    now = datetime.now(UTC)

    # Lock User row first so concurrent issuance for same user serializes cooldown + revocation.
    locked_user = db.scalars(
        select(User).where(User.id == user.id).with_for_update()
    ).first()
    if locked_user is None or not locked_user.is_active:
        db.rollback()
        raise OtpChallengeError("Active user account required.", status_code=403)

    latest = db.scalars(
        select(OtpChallenge)
        .where(
            OtpChallenge.user_id == locked_user.id,
            OtpChallenge.purpose == purpose,
            OtpChallenge.consumed_at.is_(None),
            OtpChallenge.revoked_at.is_(None),
        )
        .order_by(desc(OtpChallenge.created_at), desc(OtpChallenge.id))
        .with_for_update()
    ).first()
    if latest is not None:
        elapsed = (now - latest.created_at).total_seconds()
        if elapsed < settings.otp_cooldown_seconds:
            remaining = max(1, int(settings.otp_cooldown_seconds - elapsed))
            db.rollback()
            raise OtpChallengeError(
                f"Please wait {remaining} seconds before requesting another verification code.",
                status_code=429,
                error_code="otp_cooldown_active",
                retry_after_seconds=remaining,
            )

    # Revoke any older unconsumed challenges for same user & purpose
    db.execute(
        update(OtpChallenge)
        .where(
            OtpChallenge.user_id == locked_user.id,
            OtpChallenge.purpose == purpose,
            OtpChallenge.consumed_at.is_(None),
            OtpChallenge.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )

    challenge_id = uuid.uuid4()
    raw_otp = generate_numeric_otp(settings.otp_length)
    verifier_hmac = compute_otp_verifier_hmac(
        otp_code=raw_otp,
        challenge_id=challenge_id,
        user_id=locked_user.id,
        purpose=purpose,
        channel=channel,
        secret_bytes=secret_bytes,
    )
    challenge = OtpChallenge(
        id=challenge_id,
        user_id=locked_user.id,
        purpose=purpose,
        channel=channel,
        destination_masked=dest_masked,
        otp_verifier_hmac=verifier_hmac,
        expires_at=now + timedelta(seconds=settings.otp_ttl_seconds),
        attempt_count=0,
        max_attempts=settings.otp_max_attempts,
    )
    try:
        db.add(challenge)
        db.commit()
        db.refresh(challenge)
    except SQLAlchemyError:
        db.rollback()
        raise

    return challenge, raw_otp


def verify_otp_challenge(
    db: Session,
    *,
    challenge_id: uuid.UUID,
    expected_user_id: uuid.UUID,
    expected_purpose: str,
    otp_code: str,
    settings: Settings,
    client_ip: str | None,
) -> OtpChallenge:
    """Atomically verify, count attempts, and consume a single-use HMAC OTP challenge."""
    ip_key = (client_ip or "unknown").strip() or "unknown"
    enforce_rate_limit(
        db,
        settings=settings,
        scope="otp_verify_ip",
        raw_key=ip_key,
        limit=settings.auth_ip_rate_limit_attempts,
        window_seconds=settings.auth_ip_rate_limit_window_seconds,
        detail="Too many OTP verification attempts. Please try again later.",
    )

    secret_bytes = _resolve_hmac_secret(settings)
    now = datetime.now(UTC)

    challenge = db.scalars(
        select(OtpChallenge)
        .where(OtpChallenge.id == challenge_id)
        .with_for_update()
    ).first()
    if (
        challenge is None
        or challenge.user_id != expected_user_id
        or challenge.purpose != expected_purpose
    ):
        db.rollback()
        raise OtpChallengeError("Invalid or expired verification code.")

    if challenge.revoked_at is not None or challenge.consumed_at is not None:
        db.rollback()
        raise OtpChallengeError("Invalid or expired verification code.")

    if challenge.expires_at <= now:
        db.rollback()
        raise OtpChallengeError("Invalid or expired verification code.")

    if challenge.attempt_count >= challenge.max_attempts:
        db.rollback()
        raise OtpChallengeError(
            "Maximum verification attempts exceeded. Request a new code.",
            status_code=429,
            error_code="otp_attempts_exhausted",
        )

    challenge.attempt_count += 1
    matched = verify_otp_verifier_hmac(
        otp_code=otp_code,
        challenge=challenge,
        secret_bytes=secret_bytes,
    )
    if not matched:
        if challenge.attempt_count >= challenge.max_attempts:
            challenge.revoked_at = now
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            raise
        raise OtpChallengeError("Invalid or expired verification code.")

    challenge.consumed_at = now
    try:
        db.commit()
        db.refresh(challenge)
    except SQLAlchemyError:
        db.rollback()
        raise
    return challenge
