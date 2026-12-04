"""Tests for workspace-scoped, permission-aware dashboard summary (OPS-013C)."""

from fastapi.testclient import TestClient


def test_dashboard_summary_workspace_scoped_and_authenticated(
    request_client: TestClient,
    unauthenticated_client: TestClient,
) -> None:
    res = request_client.get("/api/dashboard/summary")
    assert res.status_code == 200
    body = res.json()
    assert "workspace_id" in body
    assert body["requests_total"] is not None
    assert body["pending_approvals_count"] is not None
    assert body["executions_by_status"] is not None
    assert body["knowledge_documents_total"] is not None

    # Unauthenticated rejected
    unauth = unauthenticated_client.get("/api/dashboard/summary")
    assert unauth.status_code == 401
