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


class ParticipantBreakdown(BaseModel):
    """Brief description of one speaker's role in a conversation."""

    label: str
    description: str


class TranscriptLine(BaseModel):
    """One verbatim, speaker-labeled transcript segment from a node."""

    line_id: str
    timestamp: float
    speaker: str | None = None
    text: str


class RelevantMoment(BaseModel):
    """A semantically-relevant past transcript moment retrieved from Moss."""

    text: str
    speaker: str | None = None
    timestamp: float | None = None
    score: float = 0.0


class NodeSummary(BaseModel):
    """Cumulative summary of a node's conversation, plus supporting detail.

    `one_line_summary`, `topics`, and `participants` describe the whole
    conversation so far (maintained incrementally). `recent_transcript` is a
    bounded verbatim window and `relevant_moments` are Moss search hits, both
    for the dashboard detail view.
    """

    node_id: str
    one_line_summary: str
    topics: list[str]
    participants: list[ParticipantBreakdown]
    recent_transcript: list[TranscriptLine] = []
    relevant_moments: list[RelevantMoment] = []
    started_at: float = 0.0
    updated_at: float = 0.0


class TranscriptChunk(BaseModel):
    """A transcript segment sent by a node performing on-device STT."""

    node_id: str
    text: str
    timestamp: float
    is_final: bool
    speaker: str | None = None
