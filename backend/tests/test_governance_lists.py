"""Tests for workspace-scoped governance list endpoints (OPS-013E/F)."""

from fastapi.testclient import TestClient


def test_governance_list_endpoints_authenticated(
    request_client: TestClient,
    unauthenticated_client: TestClient,
) -> None:
    for path in ("/api/workflows", "/api/approvals", "/api/executions", "/api/audit-logs"):
        res = request_client.get(path)
        assert res.status_code == 200, f"{path} failed: {res.text}"
        body = res.json()
        assert "items" in body
        assert "total" in body

        unauth = unauthenticated_client.get(path)
        assert unauth.status_code == 401
