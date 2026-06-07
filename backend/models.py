"""Shared data models for Phontology."""

from pydantic import BaseModel


class NodeLocation(BaseModel):
    """Relative position on the floor plan (0.0–1.0 on each axis)."""

    x: float
    y: float


class NodeConfig(BaseModel):
    """Static configuration for a venue node, registered at session start."""

    node_id: str
    name: str
    location: NodeLocation


class Session(BaseModel):
    """An event session, backed by a LiveKit room and a Moss index."""

    session_id: str
    name: str
    room_name: str
    nodes: dict[str, NodeConfig]
    created_at: float
    floorplan_url: str | None = None


class ParticipantBreakdown(BaseModel):
    """Brief description of one speaker's role in a conversation."""

    label: str
    description: str


class TranscriptEntry(BaseModel):
    """One recent transcript line shown in the dashboard detail view."""

    speaker: str | None
    text: str
    ts: float


class NodeSummary(BaseModel):
    """LLM-generated summary of a node's current conversation."""

    node_id: str
    one_line_summary: str
    topics: list[str]
    participants: list[ParticipantBreakdown]
    recent_transcripts: list[TranscriptEntry] = []
    updated_at: float = 0.0


class TranscriptChunk(BaseModel):
    """A transcript segment sent by a node performing on-device STT."""

    node_id: str
    text: str
    timestamp: float
    is_final: bool
