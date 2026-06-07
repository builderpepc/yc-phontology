"""Tests for the Phontology REST API."""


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


def test_register_node_returns_token(client):
    sid = client.post("/sessions", json={"name": "Demo"}).json()["session_id"]
    resp = client.post(
        f"/sessions/{sid}/nodes",
        json={"name": "Table A", "location_x": 0.3, "location_y": 0.4},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["node_id"].startswith("node-")
    assert body["token"]
    assert body["livekit_url"] == "wss://test.livekit.cloud"
