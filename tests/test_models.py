"""Tests for Phontology data models."""

from backend.models import (
    NodeLocation,
    NodeSummary,
    ParticipantBreakdown,
    RelevantMoment,
    TranscriptChunk,
    TranscriptLine,
)


def test_node_location_valid():
    loc = NodeLocation(x=0.5, y=0.75)
    assert loc.x == 0.5
    assert loc.y == 0.75


def test_node_summary_defaults():
    summary = NodeSummary(
        node_id="node-abc", one_line_summary="Testing", topics=[], participants=[]
    )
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
    assert recovered.speaker is None  # new optional field defaults to None


def test_transcript_line_roundtrip():
    line = TranscriptLine(line_id="stt-abc123", timestamp=10.0, speaker="0", text="hi")
    recovered = TranscriptLine.model_validate_json(line.model_dump_json())
    assert recovered.line_id == "stt-abc123"
    assert recovered.speaker == "0"
    assert recovered.text == "hi"
    # speaker optional
    assert TranscriptLine(line_id="l1", timestamp=1.0, text="x").speaker is None


def test_relevant_moment_roundtrip():
    m = RelevantMoment(text="canoe talk", speaker="1", timestamp=5.0, score=0.87)
    recovered = RelevantMoment.model_validate_json(m.model_dump_json())
    assert recovered.text == "canoe talk"
    assert recovered.score == 0.87
    # defaults
    bare = RelevantMoment(text="t")
    assert bare.speaker is None and bare.timestamp is None and bare.score == 0.0


def test_node_summary_with_detail_roundtrip():
    summary = NodeSummary(
        node_id="node-abc",
        one_line_summary="Cumulative discussion.",
        topics=["A"],
        participants=[ParticipantBreakdown(label="Speaker 0", description="host")],
        recent_transcript=[
            TranscriptLine(line_id="stt-1", timestamp=2.0, speaker="0", text="hello there")
        ],
        relevant_moments=[RelevantMoment(text="earlier point", timestamp=1.0, score=0.5)],
        started_at=100.0,
        updated_at=200.0,
    )
    recovered = NodeSummary.model_validate_json(summary.model_dump_json())
    assert recovered.recent_transcript[0].text == "hello there"
    assert recovered.relevant_moments[0].score == 0.5
    assert recovered.started_at == 100.0
    # additive fields default empty
    assert (
        NodeSummary(node_id="n", one_line_summary="s", topics=[], participants=[]).recent_transcript
        == []
    )
