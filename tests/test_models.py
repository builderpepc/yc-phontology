"""Tests for Phontology data models."""

from backend.models import NodeLocation, NodeSummary, ParticipantBreakdown, TranscriptChunk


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


def test_session_floorplan_url_defaults_none():
    from backend.models import Session

    s = Session(session_id="s1", name="Demo", room_name="r1", nodes={}, created_at=1.0)
    assert s.floorplan_url is None


def test_session_accepts_floorplan_url():
    from backend.models import Session

    s = Session(
        session_id="s1",
        name="Demo",
        room_name="r1",
        nodes={},
        created_at=1.0,
        floorplan_url="https://example.com/plan.png",
    )
    assert s.floorplan_url == "https://example.com/plan.png"


def test_transcript_entry_roundtrip():
    from backend.models import TranscriptEntry

    e = TranscriptEntry(speaker="Speaker 0", text="hi", ts=1.0)
    recovered = TranscriptEntry.model_validate_json(e.model_dump_json())
    assert recovered.speaker == "Speaker 0"
    assert recovered.text == "hi"


def test_node_summary_recent_transcripts_default_empty():
    from backend.models import NodeSummary

    s = NodeSummary(node_id="n1", one_line_summary="x", topics=[], participants=[])
    assert s.recent_transcripts == []


def test_node_summary_with_recent_transcripts_roundtrip():
    from backend.models import NodeSummary, TranscriptEntry

    s = NodeSummary(
        node_id="n1",
        one_line_summary="x",
        topics=[],
        participants=[],
        recent_transcripts=[TranscriptEntry(speaker=None, text="hi", ts=1.0)],
    )
    recovered = NodeSummary.model_validate_json(s.model_dump_json())
    assert recovered.recent_transcripts[0].text == "hi"
    assert recovered.recent_transcripts[0].speaker is None
