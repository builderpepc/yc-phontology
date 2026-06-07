"""FastAPI REST API for Phontology.

Manages sessions (LiveKit rooms), registers nodes, and issues tokens
for both nodes and the frontend dashboard.

Run with:
    uv run uvicorn backend.api:app --reload
"""

import os
import time
import uuid
from contextlib import asynccontextmanager, suppress

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from livekit import api
from pydantic import BaseModel

from .models import NodeConfig, NodeLocation, Session

load_dotenv()

# In-memory session store. Replace with a DB for production.
_sessions: dict[str, Session] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="Phontology API", version="0.1.0", lifespan=lifespan)

# The dashboard and node client are served from a different origin/port than the
# API, so allow cross-origin requests. Tighten allow_origins for production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _livekit_api() -> api.LiveKitAPI:
    """Initialize the LiveKit API client using environment credentials."""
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
    """Mints a JWT access token for a specific identity in a LiveKit room."""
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


class CreateSessionResponse(BaseModel):
    session_id: str
    room_name: str


class RegisterNodeRequest(BaseModel):
    name: str
    location_x: float
    location_y: float


class RegisterNodeResponse(BaseModel):
    node_id: str
    token: str
    livekit_url: str


class UpdateNodeLocationRequest(BaseModel):
    location_x: float
    location_y: float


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
    )
    return CreateSessionResponse(session_id=session_id, room_name=room_name)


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


@app.patch("/sessions/{session_id}/nodes/{node_id}", response_model=NodeConfig)
async def update_node_location(
    session_id: str, node_id: str, req: UpdateNodeLocationRequest
) -> NodeConfig:
    """Update a node's floor-plan location (used by dashboard drag-to-reposition)."""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    node = session.nodes.get(node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")

    node.location = NodeLocation(x=req.location_x, y=req.location_y)
    return node


@app.delete("/sessions/{session_id}/nodes/{node_id}", status_code=204)
async def deregister_node(session_id: str, node_id: str) -> Response:
    """Remove a node from the session and disconnect it from the room if present."""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if node_id not in session.nodes:
        raise HTTPException(status_code=404, detail="Node not found")

    del session.nodes[node_id]

    # Best-effort disconnect. If the node is already offline, deregistration still succeeds.
    async with _livekit_api() as lk:
        with suppress(Exception):
            await lk.room.remove_participant(
                api.RoomParticipantIdentity(room=session.room_name, identity=node_id)
            )

    return Response(status_code=204)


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
    """Entrypoint to run the FastAPI server via uvicorn."""
    import uvicorn

    uvicorn.run("backend.api:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main_api()
