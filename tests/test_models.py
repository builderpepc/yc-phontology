"""Tests for Phontology data models."""

from backend.models import NodeLocation, NodeSummary, ParticipantBreakdown, TranscriptChunk


def test_node_location_valid():
    loc = NodeLocation(x=0.5, y=0.75)
    assert loc.x == 0.5
    assert loc.y == 0.75


def test_node_summary_defaults():
    summary = NodeSummary(node_id="node-abc", one_line_summary="Testing", topics=[], participants=[])
    assert summary.updated_at == 0.0


def test_node_summary_serialization_roundtrip():
    summary = NodeSummary(
        node_id="node-abc",
        one_line_summary="Developers discussing AI tooling.",
        topics=["AI", "tooling"],
        participants=[ParticipantBreakdown(label="Speaker 1", description="Asking questions")],
        updated_at=1000.0,
    )
    json_str = summary.model_dump_json()
    recovered = NodeSummary.model_validate_json(json_str)
    assert recovered.node_id == "node-abc"
    assert recovered.topics == ["AI", "tooling"]
    assert recovered.participants[0].label == "Speaker 1"


def test_transcript_chunk_roundtrip():
    chunk = TranscriptChunk(node_id="node-1", text="Hello world", timestamp=123.0, is_final=True)
    recovered = TranscriptChunk.model_validate_json(chunk.model_dump_json())
    assert recovered.text == "Hello world"
    assert recovered.is_final is True
