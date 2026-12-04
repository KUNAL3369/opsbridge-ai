# OpsBridge AI — Optional GoWA WhatsApp Integration (OPS-010D, OPS-010E)

## 1. Posture & Kill Switches

WhatsApp integration via **GoWA (`go-whatsapp-web-multidevice`)** is **optional, disabled by default, and unverified against a live WhatsApp Web device session** (validated only with isolated HTTP mocks and schema/policy tests).

Multiple independent gates prevent accidental activation:
1. `WHATSAPP_PROVIDER=disabled` by default.
2. `TOOLS_EXTERNAL_WHATSAPP_ENABLED=false` by default.
3. `NOTIFICATIONS_OPERATIONAL_WHATSAPP_ENABLED=false` by default.
4. `EXPERIMENTAL_WHATSAPP_OTP_ENABLED=false` by default.
5. Workspace policy `external_whatsapp_enabled=false` + explicit E.164 `allowed_whatsapp_phones` allowlist managed exclusively by `Owner`s.

## 2. Secure Container Topology ([docker-compose.whatsapp.yml](file:///d:/opsbridge-ai/docker-compose.whatsapp.yml))

Optional GoWA infrastructure is isolated in [docker-compose.whatsapp.yml](file:///d:/opsbridge-ai/docker-compose.whatsapp.yml) (separate from core [docker-compose.prod.yml](file:///d:/opsbridge-ai/docker-compose.prod.yml)):
- Standard production deployments (`docker compose -f docker-compose.prod.yml`) neither build, require credentials for, nor start `gowa`.
- When explicitly opted in (`docker compose -f docker-compose.prod.yml -f docker-compose.whatsapp.yml`), Compose and `Settings` (`WHATSAPP_PROVIDER=gowa`) fail closed unless `GOWA_BASIC_AUTH`, `GOWA_USERNAME`, and `GOWA_PASSWORD` are set.
- Image is pinned to `ghcr.io/aldinokemal/go-whatsapp-web-multidevice:v9.5.0`.
- `APP_UI_ENABLED="false"` and `MCP_ENABLED="false"` disable GoWA's web pairing UI and MCP endpoints in container mode.
- **No host ports are mapped** (`ports:` omitted); only `backend` can reach `gowa:3000` over the internal Compose network using `GOWA_BASE_URL=http://gowa:3000` and Basic Auth (`GOWA_USERNAME` + `GOWA_PASSWORD`).

## 3. Phone Validation & Secret Isolation

- `app/notifications/whatsapp_providers.py::normalize_phone` enforces strict E.164 formatting (`+[1-9][0-9]{6,14}`) and `mask_phone` masks middle digits in responses, logs, and `notification_deliveries`.
- OpsBridge AI exposes **zero** QR pairing, WhatsApp Web device session-management, or inbound webhook endpoints (`/api/gowa/*`).
- Device connectivity checks (`check_whatsapp_device_health`) run server-side for `Member`+ within active workspaces and return sanitized connectivity state only (never QR payloads or credentials).
- None of the files under `Authentication/` are imported, mounted, or copied into `backend/` or `frontend/`.
