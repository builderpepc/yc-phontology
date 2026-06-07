"""FastAPI REST API for Phontology.

Manages sessions (LiveKit rooms), registers nodes, and issues tokens
for both nodes and the frontend dashboard.

Run with:
    uv run uvicorn backend.api:app --reload
"""

import os
import time
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from livekit import api
from pydantic import BaseModel, field_validator

from .models import NodeConfig, NodeLocation, Session

load_dotenv()

# In-memory session store. Replace with a DB for production.
_sessions: dict[str, Session] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="Phontology API", version="0.1.0", lifespan=lifespan)


def _livekit_api() -> api.LiveKitAPI:
    return api.LiveKitAPI(
        url=os.environ["LIVEKIT_URL"],
        api_key=os.environ["LIVEKIT_API_KEY"],
        api_secret=os.environ["LIVEKIT_API_SECRET"],
    )


def _make_token(
    identity: str,
    room_name: str,
    *,
    can_publish: bool,
    can_subscribe: bool,
) -> str:
    token = (
        api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
        .with_identity(identity)
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=can_publish,
                can_subscribe=can_subscribe,
            )
        )
    )
    return token.to_jwt()


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------


class CreateSessionRequest(BaseModel):
    name: str
    floorplan_url: str | None = None

    @field_validator("floorplan_url")
    @classmethod
    def _validate_floorplan_url(cls, v: str | None) -> str | None:
        """Reject non-http(s) or oversized URLs before they reach any client."""
        if v is None:
            return v
        if len(v) > 2048:
            raise ValueError("floorplan_url too long")
        if not (v.startswith("http://") or v.startswith("https://")):
            raise ValueError("floorplan_url must be an http(s) URL")
        return v


class CreateSessionResponse(BaseModel):
    session_id: str
    room_name: str
    floorplan_url: str | None = None


class RegisterNodeRequest(BaseModel):
    name: str
    location_x: float
    location_y: float


class RegisterNodeResponse(BaseModel):
    node_id: str
    token: str
    livekit_url: str


class FrontendTokenResponse(BaseModel):
    token: str
    room_name: str
    livekit_url: str


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


AGENT_NAME = "phontology-agent"


@app.post("/sessions", response_model=CreateSessionResponse)
async def create_session(req: CreateSessionRequest) -> CreateSessionResponse:
    """Create a new session: provisions a LiveKit room and dispatches the agent to it."""
    session_id = str(uuid.uuid4())
    room_name = f"phontology-{session_id}"

    async with _livekit_api() as lk:
        await lk.room.create_room(api.CreateRoomRequest(name=room_name))
        await lk.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(agent_name=AGENT_NAME, room=room_name)
        )

    _sessions[session_id] = Session(
        session_id=session_id,
        name=req.name,
        room_name=room_name,
        nodes={},
        created_at=time.time(),
        floorplan_url=req.floorplan_url,
    )
    return CreateSessionResponse(
        session_id=session_id,
        room_name=room_name,
        floorplan_url=req.floorplan_url,
    )


@app.get("/sessions/{session_id}", response_model=Session)
async def get_session(session_id: str) -> Session:
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@app.post("/sessions/{session_id}/nodes", response_model=RegisterNodeResponse)
async def register_node(session_id: str, req: RegisterNodeRequest) -> RegisterNodeResponse:
    """Register a venue node and return a LiveKit token for it to publish audio."""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    node_id = f"node-{uuid.uuid4().hex[:8]}"
    session.nodes[node_id] = NodeConfig(
        node_id=node_id,
        name=req.name,
        location=NodeLocation(x=req.location_x, y=req.location_y),
    )
    token = _make_token(node_id, session.room_name, can_publish=True, can_subscribe=False)
    return RegisterNodeResponse(
        node_id=node_id,
        token=token,
        livekit_url=os.environ["LIVEKIT_URL"],
    )


@app.get("/sessions/{session_id}/frontend-token", response_model=FrontendTokenResponse)
async def get_frontend_token(session_id: str) -> FrontendTokenResponse:
    """Issue a subscribe-only token for the dashboard frontend."""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    identity = f"dashboard-{uuid.uuid4().hex[:8]}"
    token = _make_token(identity, session.room_name, can_publish=False, can_subscribe=True)
    return FrontendTokenResponse(
        token=token,
        room_name=session.room_name,
        livekit_url=os.environ["LIVEKIT_URL"],
    )


def main_api() -> None:
    import uvicorn

    uvicorn.run("backend.api:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main_api()
