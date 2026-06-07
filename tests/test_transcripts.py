"""Tests for transcript parsing and buffering helpers."""

from backend.models import TranscriptChunk, TranscriptEntry
from backend.transcripts import NodeTranscripts, decode_transcript_chunk, parse_speaker


def test_parse_speaker_with_prefix():
    speaker, text = parse_speaker("[Speaker 0] hello there")
    assert speaker == "Speaker 0"
    assert text == "hello there"


def test_parse_speaker_without_prefix():
    speaker, text = parse_speaker("no label here")
    assert speaker is None
    assert text == "no label here"


def test_node_transcripts_appends_and_parses():
    nt = NodeTranscripts(maxlen=20)
    entry = nt.add("[Speaker 1] hi", 123.0)
    assert isinstance(entry, TranscriptEntry)
    assert entry.speaker == "Speaker 1"
    assert entry.text == "hi"
    assert entry.ts == 123.0
    assert nt.entries() == [entry]


def test_node_transcripts_is_bounded():
    nt = NodeTranscripts(maxlen=3)
    for i in range(5):
        nt.add(f"line {i}", float(i))
    assert [e.text for e in nt.entries()] == ["line 2", "line 3", "line 4"]


def test_node_transcripts_entries_returns_copy():
    nt = NodeTranscripts()
    nt.add("a", 1.0)
    snapshot = nt.entries()
    nt.add("b", 2.0)
    assert len(snapshot) == 1


def test_decode_transcript_chunk_valid_final():
    raw = TranscriptChunk(
        node_id="n1", text="hello", timestamp=1.0, is_final=True
    ).model_dump_json()
    chunk = decode_transcript_chunk(raw)
    assert chunk is not None
    assert chunk.text == "hello"


def test_decode_transcript_chunk_non_final_returns_none():
    raw = TranscriptChunk(
        node_id="n1", text="partial", timestamp=1.0, is_final=False
    ).model_dump_json()
    assert decode_transcript_chunk(raw) is None


def test_decode_transcript_chunk_empty_text_returns_none():
    raw = TranscriptChunk(node_id="n1", text="   ", timestamp=1.0, is_final=True).model_dump_json()
    assert decode_transcript_chunk(raw) is None


def test_decode_transcript_chunk_invalid_returns_none():
    assert decode_transcript_chunk("not json at all") is None
    assert decode_transcript_chunk('{"missing":"fields"}') is None
