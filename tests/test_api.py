"""Tests for API session/node lifecycle endpoints."""

from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient

from backend import api as api_module
from backend.models import NodeConfig, NodeLocation, Session


def _session() -> Session:
    return Session(
        session_id="session-1",
        name="Test",
        room_name="room-1",
        nodes={
            "node-1": NodeConfig(
                node_id="node-1",
                name="Table A",
                location=NodeLocation(x=0.5, y=0.5),
            )
        },
        created_at=1.0,
    )


class _FakeLiveKitAPI:
    """Async context manager with a mocked LiveKit room service."""

    def __init__(self) -> None:
        self.room = MagicMock()
        self.room.remove_participant = AsyncMock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


def test_deregister_node_removes_config_and_disconnects(monkeypatch):
    api_module._sessions.clear()
    api_module._sessions["session-1"] = _session()
    fake_lk = _FakeLiveKitAPI()
    monkeypatch.setattr(api_module, "_livekit_api", lambda: fake_lk)

    client = TestClient(api_module.app)
    res = client.delete("/sessions/session-1/nodes/node-1")

    assert res.status_code == 204
    assert "node-1" not in api_module._sessions["session-1"].nodes
    fake_lk.room.remove_participant.assert_awaited_once()


def test_deregister_node_not_found():
    api_module._sessions.clear()
    api_module._sessions["session-1"] = _session()

    client = TestClient(api_module.app)
    res = client.delete("/sessions/session-1/nodes/missing")

    assert res.status_code == 404
    assert res.json()["detail"] == "Node not found"


def test_update_node_location_updates_config():
    api_module._sessions.clear()
    api_module._sessions["session-1"] = _session()

    client = TestClient(api_module.app)
    res = client.patch(
        "/sessions/session-1/nodes/node-1",
        json={"location_x": 0.1, "location_y": 0.9},
    )

    assert res.status_code == 200
    body = res.json()
    assert body["location"] == {"x": 0.1, "y": 0.9}
    loc = api_module._sessions["session-1"].nodes["node-1"].location
    assert (loc.x, loc.y) == (0.1, 0.9)


def test_update_node_location_not_found():
    api_module._sessions.clear()
    api_module._sessions["session-1"] = _session()

    client = TestClient(api_module.app)
    assert (
        client.patch(
            "/sessions/session-1/nodes/missing", json={"location_x": 0.1, "location_y": 0.2}
        ).status_code
        == 404
    )
    assert (
        client.patch(
            "/sessions/missing/nodes/node-1", json={"location_x": 0.1, "location_y": 0.2}
        ).status_code
        == 404
    )
