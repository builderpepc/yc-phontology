"""Tests for the headless node and summary observer tools."""

import wave
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tools import node_headless, observe_summaries


def _write_wav(path: str, *, frames: int, rate: int = 8000, channels: int = 1) -> None:
    """Write a silent 16-bit PCM WAV with the given number of frames."""
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * frames * channels)


@pytest.mark.asyncio
async def test_stream_wav_chunks_all_frames(tmp_path):
    """_stream_wav pushes every frame of the file exactly once, correctly sized."""
    wav_path = str(tmp_path / "tone.wav")
    total_frames = 250  # at 8 kHz, CHUNK_MS=10 -> 80-frame chunks: 80+80+80+10
    _write_wav(wav_path, frames=total_frames)

    captured = []
    source = MagicMock()
    source.capture_frame = AsyncMock(side_effect=lambda frame: captured.append(frame))

    # Skip real-time pacing.
    with patch.object(node_headless.asyncio, "sleep", new=AsyncMock()):
        await node_headless._stream_wav(source, wav_path, loop=False)

    assert len(captured) == 4
    assert sum(f.samples_per_channel for f in captured) == total_frames
    assert all(f.sample_rate == 8000 and f.num_channels == 1 for f in captured)


def test_register_node_parses_response():
    """_register_node returns (livekit_url, token) from the API response."""
    fake = MagicMock()
    fake.json.return_value = {
        "node_id": "node-abc",
        "token": "jwt-token",
        "livekit_url": "wss://x.livekit.cloud",
    }
    fake.raise_for_status = MagicMock()

    with patch.object(node_headless.httpx, "post", return_value=fake) as post:
        url, token = node_headless._register_node("http://api", "sid", "Table A", 0.3, 0.4)

    assert url == "wss://x.livekit.cloud"
    assert token == "jwt-token"
    # location forwarded correctly
    assert post.call_args.kwargs["json"] == {
        "name": "Table A",
        "location_x": 0.3,
        "location_y": 0.4,
    }


def test_frontend_token_parses_response():
    """_frontend_token returns (livekit_url, token) from the API response."""
    fake = MagicMock()
    fake.json.return_value = {"token": "ft", "livekit_url": "wss://y.livekit.cloud"}
    fake.raise_for_status = MagicMock()

    with patch.object(observe_summaries.httpx, "get", return_value=fake):
        url, token = observe_summaries._frontend_token("http://api", "sid")

    assert url == "wss://y.livekit.cloud"
    assert token == "ft"
