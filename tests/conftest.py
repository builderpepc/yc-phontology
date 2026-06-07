"""Shared pytest fixtures for API tests."""

import pytest


class _FakeLiveKitCM:
    """Async context manager standing in for backend.api._livekit_api()."""

    def __init__(self, lk):
        self._lk = lk

    async def __aenter__(self):
        return self._lk

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def client(monkeypatch):
    """A FastAPI TestClient with LiveKit env set and network calls stubbed out."""
    from unittest.mock import AsyncMock, MagicMock

    monkeypatch.setenv("LIVEKIT_URL", "wss://test.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "test-key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "test-secret-0123456789abcdef")

    lk = MagicMock()
    lk.room.create_room = AsyncMock()
    lk.agent_dispatch.create_dispatch = AsyncMock()
    monkeypatch.setattr("backend.api._livekit_api", lambda: _FakeLiveKitCM(lk))

    from fastapi.testclient import TestClient

    from backend.api import _sessions, app

    _sessions.clear()
    return TestClient(app)
