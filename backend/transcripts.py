"""Transcript parsing and per-node recent-transcript buffers.

Keeps the testable transcript logic out of the agent's session closure:
  - parse_speaker: split a "[Speaker N] text" prefix produced by diarized STT.
  - NodeTranscripts: a bounded ring buffer of recent TranscriptEntry per node.
  - decode_transcript_chunk: validate an on-device TranscriptChunk JSON payload.
"""

import re
from collections import deque

from pydantic import ValidationError

from .models import TranscriptChunk, TranscriptEntry

_SPEAKER_RE = re.compile(r"^\[(?P<speaker>[^\]]+)\]\s*(?P<text>.*)$", re.DOTALL)


def parse_speaker(text: str) -> tuple[str | None, str]:
    """Split '[Speaker N] words' into (speaker_label, words).

    Returns (None, text) when there is no speaker prefix.
    """
    match = _SPEAKER_RE.match(text)
    if match:
        return match.group("speaker"), match.group("text")
    return None, text


class NodeTranscripts:
    """A bounded, oldest-first buffer of recent transcript entries for one node."""

    def __init__(self, maxlen: int = 20) -> None:
        self._entries: deque[TranscriptEntry] = deque(maxlen=maxlen)

    def add(self, text: str, ts: float) -> TranscriptEntry:
        """Parse a transcript line and append it; returns the stored entry."""
        speaker, clean = parse_speaker(text)
        entry = TranscriptEntry(speaker=speaker, text=clean, ts=ts)
        self._entries.append(entry)
        return entry

    def entries(self) -> list[TranscriptEntry]:
        """Return a copy of the current entries (oldest first)."""
        return list(self._entries)


def decode_transcript_chunk(raw: str) -> TranscriptChunk | None:
    """Validate a TranscriptChunk JSON string from an on-device node.

    Returns the chunk only when it is final and has non-empty text; returns
    None for invalid JSON, schema mismatch, non-final, or empty chunks.
    """
    try:
        chunk = TranscriptChunk.model_validate_json(raw)
    except ValidationError:
        return None
    if chunk.is_final and chunk.text.strip():
        return chunk
    return None
