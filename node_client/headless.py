"""Headless Linux/Raspberry-Pi node for Phontology.

Captures the default microphone with sounddevice and streams it to a LiveKit
room as an audio track (STT is deferred to the backend agent). Registers itself
with the Phontology API to obtain a node token — no LiveKit secrets live on the
device.

Usage:
    uv run python node_client/headless.py \
        --api-url http://localhost:8000 \
        --session-id <session-id> \
        --name "Raspberry Pi 1" \
        --x 0.5 --y 0.5
"""

import argparse
import asyncio
import json
import urllib.request
from dataclasses import dataclass

import sounddevice as sd
from livekit import rtc

SAMPLE_RATE = 48000
NUM_CHANNELS = 1
FRAME_SAMPLES = 480  # 10 ms @ 48 kHz (WebRTC-standard chunk)


@dataclass
class NodeRegistration:
    """Credentials returned by the Phontology API for a registered node."""

    node_id: str
    token: str
    livekit_url: str


def build_arg_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(description="Phontology headless audio node")
    parser.add_argument("--api-url", required=True, help="Base URL of the Phontology API")
    parser.add_argument("--session-id", required=True, help="Session id to join")
    parser.add_argument("--name", required=True, help="Display name for this node")
    parser.add_argument("--x", type=float, required=True, help="Floor-plan x (0..1)")
    parser.add_argument("--y", type=float, required=True, help="Floor-plan y (0..1)")
    return parser


def build_register_request(
    api_url: str, session_id: str, name: str, x: float, y: float
) -> tuple[str, dict]:
    """Return (url, json_body) for registering this node with the API."""
    url = f"{api_url.rstrip('/')}/sessions/{session_id}/nodes"
    body = {"name": name, "location_x": x, "location_y": y}
    return url, body


def _post_json(url: str, body: dict) -> dict:
    """POST a JSON body and return the parsed JSON response (stdlib only)."""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def register_node(api_url: str, session_id: str, name: str, x: float, y: float) -> NodeRegistration:
    """Register this node with the API and return its credentials.

    Exits fast with a clear message if the API is unreachable, so an unattended
    node fails visibly instead of hanging or dumping a traceback.
    """
    url, body = build_register_request(api_url, session_id, name, x, y)
    try:
        resp = _post_json(url, body)
    except OSError as exc:  # URLError/HTTPError/timeout are all OSError subclasses
        raise SystemExit(f"Failed to register with API at {url}: {exc}") from exc
    return NodeRegistration(
        node_id=resp["node_id"],
        token=resp["token"],
        livekit_url=resp["livekit_url"],
    )


async def run(reg: NodeRegistration) -> None:
    """Connect, publish the mic as an audio track, and stream until interrupted."""
    loop = asyncio.get_running_loop()
    room = rtc.Room(loop=loop)
    await room.connect(reg.livekit_url, reg.token)

    source = rtc.AudioSource(SAMPLE_RATE, NUM_CHANNELS)
    track = rtc.LocalAudioTrack.create_audio_track("mic", source)
    options = rtc.TrackPublishOptions()
    options.source = rtc.TrackSource.SOURCE_MICROPHONE
    await room.local_participant.publish_track(track, options)

    frame_q: asyncio.Queue = asyncio.Queue(maxsize=100)

    def on_audio(indata, frames, time_info, status) -> None:
        # Runs on a non-asyncio thread; hand frames to the loop, never block here.
        for start in range(0, frames - FRAME_SAMPLES + 1, FRAME_SAMPLES):
            chunk = indata[start : start + FRAME_SAMPLES]
            frame = rtc.AudioFrame(
                data=chunk.tobytes(),
                sample_rate=SAMPLE_RATE,
                num_channels=NUM_CHANNELS,
                samples_per_channel=FRAME_SAMPLES,
            )
            try:
                loop.call_soon_threadsafe(frame_q.put_nowait, frame)
            except (asyncio.QueueFull, RuntimeError):
                pass  # drop on overflow rather than stall the audio callback

    async def pump() -> None:
        while True:
            frame = await frame_q.get()
            await source.capture_frame(frame)

    pump_task = asyncio.create_task(pump())
    stream = sd.InputStream(
        callback=on_audio,
        dtype="int16",
        channels=NUM_CHANNELS,
        samplerate=SAMPLE_RATE,
        blocksize=FRAME_SAMPLES * 10,
    )
    stream.start()
    print(f"[headless] node {reg.node_id} streaming mic to {reg.livekit_url} (Ctrl+C to stop)")
    try:
        await asyncio.Event().wait()
    finally:
        stream.stop()
        stream.close()
        pump_task.cancel()
        await source.aclose()
        await room.disconnect()


def main() -> None:
    """Entry point: parse args, register, and stream."""
    args = build_arg_parser().parse_args()
    reg = register_node(args.api_url, args.session_id, args.name, args.x, args.y)
    asyncio.run(run(reg))


if __name__ == "__main__":
    main()
