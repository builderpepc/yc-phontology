"""Headless Phontology node — publishes audio from a WAV file into a session room.

This is the Linux-compatible headless counterpart to the browser node client. It
joins a LiveKit room as a node participant and streams a WAV file as a live audio
track, which the backend agent transcribes. It's used both for real headless
deployments (e.g. a Raspberry Pi) and as the audio source for end-to-end tests.

Two ways to connect:

  # 1. Self-register via the API (convenient for demos/tests)
  uv run python -m tools.node_headless \\
      --api-url http://localhost:8000 --session-id <id> \\
      --name "Table A" --x 0.3 --y 0.4 --audio fixtures/speech.wav --loop

  # 2. Use a pre-issued token
  uv run python -m tools.node_headless \\
      --url wss://...livekit.cloud --token <jwt> --audio fixtures/speech.wav
"""

import argparse
import asyncio
import contextlib
import logging
import wave

import httpx
from dotenv import load_dotenv
from livekit import rtc

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("node_headless")

# Push audio in 10 ms chunks to approximate a live microphone stream.
CHUNK_MS = 10


def _register_node(api_url: str, session_id: str, name: str, x: float, y: float) -> tuple[str, str]:
    """Register this node with the API and return (livekit_url, token)."""
    resp = httpx.post(
        f"{api_url.rstrip('/')}/sessions/{session_id}/nodes",
        json={"name": name, "location_x": x, "location_y": y},
        timeout=15.0,
    )
    resp.raise_for_status()
    data = resp.json()
    logger.info("Registered node %s at (%.2f, %.2f)", data["node_id"], x, y)
    return data["livekit_url"], data["token"]


async def _stream_wav(source: rtc.AudioSource, audio_path: str, *, loop: bool) -> None:
    """Read a WAV file and push it to the audio source in real time."""
    while True:
        with wave.open(audio_path, "rb") as wav:
            sample_rate = wav.getframerate()
            num_channels = wav.getnchannels()
            chunk_frames = int(sample_rate * CHUNK_MS / 1000)

            while True:
                raw = wav.readframes(chunk_frames)
                if not raw:
                    break
                samples = len(raw) // (2 * num_channels)  # 16-bit PCM
                frame = rtc.AudioFrame(
                    data=raw,
                    sample_rate=sample_rate,
                    num_channels=num_channels,
                    samples_per_channel=samples,
                )
                await source.capture_frame(frame)
                await asyncio.sleep(CHUNK_MS / 1000)

        logger.info("Finished playing %s", audio_path)
        if not loop:
            return
        logger.info("Looping audio...")


async def run(url: str, token: str, audio_path: str, *, loop: bool) -> None:
    """Connect to the room, publish the WAV as an audio track, and stream until done."""
    # Probe the WAV header to size the audio source correctly.
    with wave.open(audio_path, "rb") as wav:
        sample_rate = wav.getframerate()
        num_channels = wav.getnchannels()

    room = rtc.Room()
    await room.connect(url, token)
    logger.info("Connected to room %s as %s", room.name, room.local_participant.identity)

    source = rtc.AudioSource(sample_rate, num_channels)
    track = rtc.LocalAudioTrack.create_audio_track("node-mic", source)
    options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
    await room.local_participant.publish_track(track, options)
    logger.info("Publishing audio track (%d Hz, %d ch)", sample_rate, num_channels)

    try:
        await _stream_wav(source, audio_path, loop=loop)
    finally:
        with contextlib.suppress(Exception):
            await room.disconnect()
        logger.info("Disconnected")


def main() -> None:
    parser = argparse.ArgumentParser(description="Headless Phontology audio node")
    parser.add_argument("--audio", required=True, help="Path to a 16-bit PCM WAV file")
    parser.add_argument("--loop", action="store_true", help="Replay the audio in a loop")

    # Mode 1: self-register via API
    parser.add_argument("--api-url", help="Phontology API base URL (self-register mode)")
    parser.add_argument("--session-id", help="Session ID to join (self-register mode)")
    parser.add_argument("--name", default="Headless Node", help="Node display name")
    parser.add_argument("--x", type=float, default=0.5, help="Floor plan x (0-1)")
    parser.add_argument("--y", type=float, default=0.5, help="Floor plan y (0-1)")

    # Mode 2: explicit credentials
    parser.add_argument("--url", help="LiveKit URL (token mode)")
    parser.add_argument("--token", help="LiveKit access token (token mode)")

    args = parser.parse_args()

    if args.api_url and args.session_id:
        url, token = _register_node(args.api_url, args.session_id, args.name, args.x, args.y)
    elif args.url and args.token:
        url, token = args.url, args.token
    else:
        parser.error("Provide either --api-url and --session-id, or --url and --token")

    asyncio.run(run(url, token, args.audio, loop=args.loop))


if __name__ == "__main__":
    main()
