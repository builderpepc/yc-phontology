"""Tests for the Phontology REST API."""

import jwt

# Must match the secret set by the `client` fixture in tests/conftest.py.
_TEST_SECRET = "test-secret-0123456789abcdef"


def _video_grants(token: str) -> dict:
    """Decode a LiveKit JWT and return its video grant claim."""
    return jwt.decode(token, _TEST_SECRET, algorithms=["HS256"])["video"]


def test_create_session_without_floorplan_url(client):
    resp = client.post("/sessions", json={"name": "Demo Night"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"]
    assert body["room_name"].startswith("phontology-")
    assert body["floorplan_url"] is None


def test_create_session_with_floorplan_url(client):
    url = "https://example.com/plan.png"
    resp = client.post("/sessions", json={"name": "Demo", "floorplan_url": url})
    assert resp.status_code == 200
    assert resp.json()["floorplan_url"] == url


def test_get_session_includes_floorplan_url(client):
    url = "https://example.com/plan.png"
    created = client.post("/sessions", json={"name": "Demo", "floorplan_url": url}).json()
    resp = client.get(f"/sessions/{created['session_id']}")
    assert resp.status_code == 200
    assert resp.json()["floorplan_url"] == url


def test_create_session_rejects_dangerous_floorplan_url(client):
    resp = client.post("/sessions", json={"name": "Demo", "floorplan_url": "javascript:alert(1)"})
    assert resp.status_code == 422


def test_create_session_rejects_overlong_floorplan_url(client):
    resp = client.post(
        "/sessions", json={"name": "Demo", "floorplan_url": "https://x/" + "a" * 3000}
    )
    assert resp.status_code == 422


def test_register_node_returns_publish_only_token(client):
    created = client.post("/sessions", json={"name": "Demo"}).json()
    sid, room = created["session_id"], created["room_name"]
    resp = client.post(
        f"/sessions/{sid}/nodes",
        json={"name": "Table A", "location_x": 0.3, "location_y": 0.4},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["node_id"].startswith("node-")
    assert body["livekit_url"] == "wss://test.livekit.cloud"
    grants = _video_grants(body["token"])
    assert grants.get("canPublish", False) is True
    assert grants.get("canSubscribe", False) is False
    assert grants["room"] == room


def test_get_frontend_token_returns_subscribe_only_token(client):
    created = client.post("/sessions", json={"name": "Demo"}).json()
    sid, room = created["session_id"], created["room_name"]
    resp = client.get(f"/sessions/{sid}/frontend-token")
    assert resp.status_code == 200
    body = resp.json()
    assert body["room_name"] == room
    assert body["livekit_url"] == "wss://test.livekit.cloud"
    grants = _video_grants(body["token"])
    assert grants.get("canSubscribe", False) is True
    assert grants.get("canPublish", False) is False
    assert grants["room"] == room


def test_get_session_unknown_returns_404(client):
    resp = client.get("/sessions/does-not-exist")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Session not found"


def test_register_node_unknown_session_returns_404(client):
    resp = client.post(
        "/sessions/does-not-exist/nodes",
        json={"name": "Table A", "location_x": 0.1, "location_y": 0.2},
    )
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Session not found"


def test_frontend_token_unknown_session_returns_404(client):
    resp = client.get("/sessions/does-not-exist/frontend-token")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Session not found"
