"""Phase 9: read-only showcase mode for the public deployment."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings


@pytest.fixture()
def demo_mode(monkeypatch):  # noqa: ANN001
    monkeypatch.setattr(get_settings(), "demo_mode", True)


def test_demo_login_is_hidden_outside_demo_mode(client: TestClient, monkeypatch) -> None:  # noqa: ANN001
    monkeypatch.setattr(get_settings(), "google_client_id", "")  # independent of a local .env
    assert client.get("/api/v1/config").json() == {
        "demo_mode": False,
        "registration_open": True,
        "google_client_id": "",
    }
    assert client.post("/api/v1/auth/demo").status_code == 404


def test_demo_visitors_get_a_read_only_session(client: TestClient, demo_mode) -> None:  # noqa: ANN001
    config = client.get("/api/v1/config").json()
    assert config["demo_mode"] is True and config["registration_open"] is False
    token = client.post("/api/v1/auth/demo").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/v1/auth/me", headers=headers).json()["email"] == "demo@devpilot.dev"
    assert client.get("/api/v1/tasks", headers=headers).status_code == 200
    assert client.get("/api/v1/evals", headers=headers).status_code == 200

    # Same demo user every time.
    again = client.post("/api/v1/auth/demo").json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {again}"}).json()
    assert me["email"] == "demo@devpilot.dev"


@pytest.mark.parametrize(
    "method,path",
    [
        ("post", "/api/v1/tasks"),
        ("post", "/api/v1/tasks/1/run"),
        ("post", "/api/v1/runs/1/approve"),
        ("post", "/api/v1/runs/1/resume"),
        ("post", "/api/v1/auth/register"),
        ("delete", "/api/v1/projects/1"),
        ("get", "/api/v1/github/repos"),
    ],
)
def test_showcase_refuses_writes_and_github(
    client: TestClient,
    demo_mode,
    method: str,
    path: str,  # noqa: ANN001
) -> None:
    resp = client.request(method.upper(), path, json={} if method == "post" else None)
    assert resp.status_code == 403 and "read-only showcase" in resp.json()["detail"]


def test_login_still_works_in_showcase(client: TestClient, demo_mode) -> None:  # noqa: ANN001
    resp = client.post("/api/v1/auth/login", json={"email": "x@y.dev", "password": "wrongpass"})
    assert resp.status_code == 401  # reached the handler, not blocked


@pytest.mark.parametrize(
    "given",
    ["postgres://u:p@host/db?sslmode=require", "postgresql://u:p@host/db?sslmode=require"],
)
def test_hosted_database_urls_use_the_psycopg_driver(given: str) -> None:
    from app.core.config import Settings

    assert Settings(database_url=given).database_url == (
        "postgresql+psycopg://u:p@host/db?sslmode=require"
    )


def test_outside_showcase_users_only_see_their_own_tasks(client: TestClient) -> None:
    """The showcase data-owner rule must not leak tasks between real accounts."""

    def token(email: str) -> dict[str, str]:
        client.post("/api/v1/auth/register", json={"email": email, "password": "password-1"})
        t = client.post("/api/v1/auth/login", json={"email": email, "password": "password-1"})
        return {"Authorization": f"Bearer {t.json()['access_token']}"}

    alice, bob = token("alice@example.com"), token("bob@example.com")
    body = {"repo_url": "https://github.com/o/r.git", "test_command": "pytest"}
    task = client.post("/api/v1/tasks", json=body, headers=alice).json()
    assert client.get("/api/v1/tasks", headers=bob).json() == []
    assert client.get(f"/api/v1/tasks/{task['id']}", headers=bob).status_code == 404
