# OpsBridge AI — Authentication & Security Architecture (OPS-009A, OPS-010A, OPS-010E)

## 1. Two-Phase Non-Blocking Login & Account Lockout

`app/auth/service.py::authenticate_user` separates CPU-bound Argon2id verification from row-level locking to eliminate concurrent stale-password races and DB lock contention:

1. **Pre-lock rate limits**: Both per-IP (`auth_ip_rate_limit_attempts`) and per-account login buckets are checked via `enforce_rate_limit` (`PostgresRateLimiter` in production).
2. **Short read**: Load target user state (`password_hash`, `is_active`, `locked_until`).
3. **Off-lock Argon2id check**: Perform constant-time/dummy-hash Argon2id verification outside any row lock.
4. **Short transactional write (`SELECT ... FOR UPDATE`)**: Re-read the user row inside a transaction, reject stale passwords if the user's `password_hash` rotated while Argon2id was running, verify active status and lockout window, increment `failed_login_attempts` atomically, or revoke active prior sessions and create a new opaque SHA-256-hashed session token.

## 2. Shared PostgreSQL Rate Limiting (`rate_limit_buckets`)

- Implemented in `app/auth/security.py::PostgresRateLimiter` and backed by `RateLimitBucket` (`alembic` revision `d1e4f8a2b710`).
- Bucket keys (`namespace:scope_value`) are SHA-256 digested before persistence so raw IP addresses and email addresses are never stored verbatim as primary keys.
- Uses atomic `INSERT ... ON CONFLICT (bucket_key) DO UPDATE` window resets/increments and periodic indexed purge of expired rows (`auth_rate_limit_cleanup_interval_seconds`).
- Fails closed (`RateLimitBackendError` -> HTTP `503`) when the database rate-limit store is unreachable.
- `AUTH_RATE_LIMIT_BACKEND=postgres` is mandatory when `APP_ENV=production`.
- Client IPs are resolved by `app/auth/dependencies.py::extract_client_ip` using right-to-left stripping against explicit `TRUSTED_PROXY_CIDRS`.

## 3. Password Recovery (`OPS-010E`)

Endpoints:
- `POST /api/auth/forgot-password`
- `POST /api/auth/reset-password`

Security controls:
- **No user enumeration**: `POST /api/auth/forgot-password` always returns a generic `202` message regardless of whether the email exists or whether email delivery succeeded.
- **Hashed single-use tokens**: `password_recovery_tokens` (`h5c8d2e6f150`) stores only SHA-256 hashes (`token_hash`), `expires_at` (`AUTH_RECOVERY_TOKEN_TTL_MINUTES=30`), `consumed_at`, and `revoked_at`. Raw tokens are never stored or returned in HTTP responses.
- **Prior-token invalidation & full session revocation**: Issuing a recovery token revokes unconsumed prior tokens for that user. Resetting the password updates `password_hash`, marks the token consumed under `FOR UPDATE`, resets `failed_login_attempts` / `locked_until`, and revokes **all** active `user_sessions` (no auto-login).
- **Frontend hygiene**: `ResetPasswordPage.tsx` parses `#token=...` or `?token=...` into React component state, immediately scrubs the URL with `window.history.replaceState`, and never writes tokens to `localStorage` or `sessionStorage`.

## 4. Optional Experimental WhatsApp Phone OTP (`OPS-010E`)

Endpoints (return `404` when `EXPERIMENTAL_WHATSAPP_OTP_ENABLED=false`, which is the default):
- `POST /api/auth/otp/phone/enroll`
- `POST /api/auth/otp/phone/verify`

Security controls:
- Requires an authenticated session, CSRF token, and current password reauthentication (`current_password`).
- Requires `OTP_HMAC_SECRET` (>= 32 chars enforced in production) and active `WHATSAPP_PROVIDER=gowa`.
- OTP codes are HMAC-SHA256 hashed (`app/auth/otp.py`) using `OTP_HMAC_SECRET`, never stored in plaintext, scoped by `(user_id, purpose, channel, target_masked)`, cooldown-protected (`OTP_COOLDOWN_SECONDS=60`), and verified under `SELECT ... FOR UPDATE` with a hard attempt cap (`OTP_MAX_ATTEMPTS=5`).
- Phone OTP enrollment is optional phone-ownership verification only; it does not grant passwordless login or bypass primary authentication, MFA, or approval RBAC.
