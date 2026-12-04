import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.auth import Workspace
from app.models.request import (
    Request,
    RequestCategory,
    RequestPriority,
    RequestStatus,
)


def _create_sample_request(
    client: TestClient,
    *,
    title: str = "VPN access needed for onboarding",
    description: str = "Please grant VPN access for the new operations analyst.",
    category: str = "access_request",
    priority: str = "high",
) -> dict:
    response = client.post(
        "/api/requests",
        json={
            "title": title,
            "description": description,
            "category": category,
            "priority": priority,
        },
    )
    assert response.status_code == 201
    return response.json()


def test_create_request_success(request_client: TestClient) -> None:
    response = request_client.post(
        "/api/requests",
        json={
            "title": "  Provision Jira workspace access  ",
            "description": "  New team member requires project contributor permissions.  ",
            "category": "access_request",
            "priority": "high",
        },
    )
    assert response.status_code == 201
    data = response.json()
    uuid.UUID(data["id"])
    assert data["title"] == "Provision Jira workspace access"
    assert (
        data["description"]
        == "New team member requires project contributor permissions."
    )
    assert data["category"] == "access_request"
    assert data["priority"] == "high"
    assert data["status"] == "submitted"
    assert data["created_at"]
    assert data["updated_at"]


def test_create_request_missing_or_blank_required_fields(
    request_client: TestClient,
) -> None:
    missing_title = request_client.post(
        "/api/requests",
        json={
            "description": "Missing title",
            "category": "technical_issue",
            "priority": "medium",
        },
    )
    assert missing_title.status_code == 422

    blank_description = request_client.post(
        "/api/requests",
        json={
            "title": "Valid title",
            "description": "   ",
            "category": "technical_issue",
            "priority": "medium",
        },
    )
    assert blank_description.status_code == 422

    extra_field = request_client.post(
        "/api/requests",
        json={
            "title": "Valid title",
            "description": "Valid description",
            "category": "technical_issue",
            "priority": "medium",
            "status": "resolved",
        },
    )
    assert extra_field.status_code == 422


def test_create_request_invalid_category(request_client: TestClient) -> None:
    response = request_client.post(
        "/api/requests",
        json={
            "title": "Printer offline",
            "description": "Office printer on floor 3 is unreachable.",
            "category": "facilities",
            "priority": "low",
        },
    )
    assert response.status_code == 422


def test_create_request_invalid_priority(request_client: TestClient) -> None:
    response = request_client.post(
        "/api/requests",
        json={
            "title": "Printer offline",
            "description": "Office printer on floor 3 is unreachable.",
            "category": "technical_issue",
            "priority": "critical",
        },
    )
    assert response.status_code == 422


def test_list_requests_ordered_newest_first(
    request_client: TestClient,
    db_session: Session,
    default_workspace: Workspace,
) -> None:
    now = datetime.now(timezone.utc)
    older = Request(
        workspace_id=default_workspace.id,
        title="Older request",
        description="First created",
        category=RequestCategory.GENERAL_OPERATIONS,
        priority=RequestPriority.LOW,
        status=RequestStatus.SUBMITTED,
        created_at=now - timedelta(hours=2),
        updated_at=now - timedelta(hours=2),
    )
    newer = Request(
        workspace_id=default_workspace.id,
        title="Newer request",
        description="Second created",
        category=RequestCategory.TECHNICAL_ISSUE,
        priority=RequestPriority.URGENT,
        status=RequestStatus.SUBMITTED,
        created_at=now - timedelta(minutes=5),
        updated_at=now - timedelta(minutes=5),
    )
    db_session.add_all([older, newer])
    db_session.commit()

    response = request_client.get("/api/requests")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert [item["title"] for item in data["items"]] == [
        "Newer request",
        "Older request",
    ]


def test_list_requests_pagination(
    request_client: TestClient,
    db_session: Session,
    default_workspace: Workspace,
) -> None:
    base_time = datetime.now(timezone.utc)
    for idx in range(5):
        db_session.add(
            Request(
                workspace_id=default_workspace.id,
                title=f"Request {idx}",
                description=f"Description {idx}",
                category=RequestCategory.GENERAL_OPERATIONS,
                priority=RequestPriority.MEDIUM,
                status=RequestStatus.SUBMITTED,
                created_at=base_time + timedelta(minutes=idx),
                updated_at=base_time + timedelta(minutes=idx),
            )
        )
    db_session.commit()

    page1 = request_client.get("/api/requests?page=1&page_size=2")
    assert page1.status_code == 200
    p1 = page1.json()
    assert p1["total"] == 5
    assert p1["page"] == 1
    assert p1["page_size"] == 2
    assert p1["total_pages"] == 3
    assert [item["title"] for item in p1["items"]] == ["Request 4", "Request 3"]

    page3 = request_client.get("/api/requests?page=3&page_size=2")
    assert page3.status_code == 200
    assert [item["title"] for item in page3.json()["items"]] == ["Request 0"]

    invalid_page = request_client.get("/api/requests?page=0&page_size=200")
    assert invalid_page.status_code == 422


def test_list_requests_filter_by_status(request_client: TestClient) -> None:
    first = _create_sample_request(request_client, title="First")
    _create_sample_request(request_client, title="Second")

    patch_resp = request_client.patch(
        f"/api/requests/{first['id']}",
        json={"status": "under_review"},
    )
    assert patch_resp.status_code == 200

    response = request_client.get("/api/requests?status=under_review")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["id"] == first["id"]
    assert data["items"][0]["status"] == "under_review"


def test_list_requests_filter_by_category(request_client: TestClient) -> None:
    _create_sample_request(
        request_client,
        title="Invoice mismatch",
        category="billing_issue",
        priority="medium",
    )
    _create_sample_request(
        request_client,
        title="Laptop Wi-Fi issue",
        category="technical_issue",
        priority="high",
    )

    response = request_client.get("/api/requests?category=billing_issue")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["title"] == "Invoice mismatch"


def test_list_requests_filter_by_priority_and_search(
    request_client: TestClient,
) -> None:
    _create_sample_request(
        request_client,
        title="Production SSO outage",
        description="Users cannot authenticate to Okta.",
        category="technical_issue",
        priority="urgent",
    )
    _create_sample_request(
        request_client,
        title="Policy clarification",
        description="Question about travel reimbursement.",
        category="information_request",
        priority="low",
    )

    by_priority = request_client.get("/api/requests?priority=urgent")
    assert by_priority.status_code == 200
    assert by_priority.json()["total"] == 1
    assert by_priority.json()["items"][0]["title"] == "Production SSO outage"

    by_search = request_client.get("/api/requests?search=Okta")
    assert by_search.status_code == 200
    assert by_search.json()["total"] == 1
    assert by_search.json()["items"][0]["title"] == "Production SSO outage"


def test_get_request_detail_success(request_client: TestClient) -> None:
    created = _create_sample_request(request_client)
    response = request_client.get(f"/api/requests/{created['id']}")
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]
    assert response.json()["title"] == created["title"]


def test_get_request_not_found(request_client: TestClient) -> None:
    missing_id = uuid.uuid4()
    response = request_client.get(f"/api/requests/{missing_id}")
    assert response.status_code == 404


def test_update_request_valid_fields_and_lifecycle_transitions(
    request_client: TestClient,
) -> None:
    created = _create_sample_request(request_client)
    request_id = created["id"]

    r1 = request_client.patch(
        f"/api/requests/{request_id}",
        json={
            "title": "Updated VPN access title",
            "priority": "urgent",
            "status": "under_review",
        },
    )
    assert r1.status_code == 200
    assert r1.json()["title"] == "Updated VPN access title"
    assert r1.json()["priority"] == "urgent"
    assert r1.json()["status"] == "under_review"

    r2 = request_client.patch(
        f"/api/requests/{request_id}",
        json={"status": "awaiting_information"},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "awaiting_information"

    r3 = request_client.patch(
        f"/api/requests/{request_id}",
        json={"status": "resolved"},
    )
    assert r3.status_code == 200
    assert r3.json()["status"] == "resolved"


def test_update_request_invalid_status_transitions_and_payload_guards(
    request_client: TestClient,
) -> None:
    created = _create_sample_request(request_client)
    request_id = created["id"]

    # Move to under_review
    assert (
        request_client.patch(
            f"/api/requests/{request_id}", json={"status": "under_review"}
        ).status_code
        == 200
    )

    # Disallow backward transition under_review -> submitted
    backward = request_client.patch(
        f"/api/requests/{request_id}",
        json={"status": "submitted"},
    )
    assert backward.status_code == 409

    # Reject unexpected fields and empty PATCH payloads
    unexpected = request_client.patch(
        f"/api/requests/{request_id}",
        json={"id": str(uuid.uuid4())},
    )
    assert unexpected.status_code == 422

    empty_patch = request_client.patch(f"/api/requests/{request_id}", json={})
    assert empty_patch.status_code == 422

    # Transition to terminal status resolved, then block any further updates
    assert (
        request_client.patch(
            f"/api/requests/{request_id}", json={"status": "resolved"}
        ).status_code
        == 200
    )

    from_terminal_status = request_client.patch(
        f"/api/requests/{request_id}",
        json={"status": "under_review"},
    )
    assert from_terminal_status.status_code == 409

    from_terminal_field = request_client.patch(
        f"/api/requests/{request_id}",
        json={"title": "Attempt edit after resolve"},
    )
    assert from_terminal_field.status_code == 409


def test_invalid_uuid_path_parameters(request_client: TestClient) -> None:
    get_resp = request_client.get("/api/requests/not-a-valid-uuid")
    assert get_resp.status_code == 422

    patch_resp = request_client.patch(
        "/api/requests/not-a-valid-uuid",
        json={"title": "Anything"},
    )
    assert patch_resp.status_code == 422


def test_database_persistence_and_enum_check_constraints(
    request_client: TestClient,
    test_engine: Engine,
    default_workspace: Workspace,
) -> None:
    created = _create_sample_request(
        request_client,
        title="Persistence check request",
        description="Verify row is persisted in opsbridge_test PostgreSQL.",
    )
    created_uuid = uuid.UUID(created["id"])

    with Session(test_engine) as fresh_session:
        persisted = fresh_session.get(Request, created_uuid)
        assert persisted is not None
        assert persisted.title == "Persistence check request"
        assert persisted.status == RequestStatus.SUBMITTED

        with pytest.raises(IntegrityError):
            fresh_session.execute(
                text(
                    "INSERT INTO requests (id, workspace_id, title, description, category, priority, status) "
                    "VALUES (:id, :ws_id, 'Bad', 'Bad', 'not_a_category', 'low', 'submitted')"
                ),
                {"id": uuid.uuid4(), "ws_id": default_workspace.id},
            )
            fresh_session.commit()
        fresh_session.rollback()
