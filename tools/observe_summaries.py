"""Headless dashboard stand-in — prints node summaries from a session in real time.

Connects to a session's LiveKit room with a subscribe-only frontend token and
listens on the `phontology.summary` text stream topic, exactly as the browser
dashboard does. Used to verify the end-to-end pipeline without a browser.

  uv run python -m tools.observe_summaries \\
      --api-url http://localhost:8000 --session-id <id> --duration 60
"""

import argparse
import asyncio
import json
import logging

import httpx
from dotenv import load_dotenv
from livekit import rtc

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("observe")

SUMMARY_TOPIC = "phontology.summary"


def _frontend_token(api_url: str, session_id: str) -> tuple[str, str]:
    """Fetch (livekit_url, token) for the dashboard from the API."""
    resp = httpx.get(f"{api_url.rstrip('/')}/sessions/{session_id}/frontend-token", timeout=15.0)
    resp.raise_for_status()
    data = resp.json()
    return data["livekit_url"], data["token"]


async def run(url: str, token: str, duration: float) -> int:
    """Connect and print summaries for `duration` seconds. Returns count received."""
    room = rtc.Room()
    received = 0
    tasks: set[asyncio.Task] = set()

    def on_summary(reader: rtc.TextStreamReader, participant_identity: str) -> None:
        async def _read() -> None:
            nonlocal received
            raw = await reader.read_all()
            try:
                summary = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning("Non-JSON summary: %s", raw)
                return
            received += 1
            transcript = summary.get("recent_transcript", [])
            moments = summary.get("relevant_moments", [])
            logger.info("SUMMARY from %s", summary.get("node_id"))
            logger.info("  one-liner : %s", summary.get("one_line_summary"))
            logger.info("  topics    : %s", summary.get("topics"))
            for p in summary.get("participants", []):
                logger.info("  participant: %s — %s", p.get("label"), p.get("description"))
            logger.info(
                "  transcript: %d line(s), relevant moments: %d", len(transcript), len(moments)
            )
            for line in transcript[-2:]:
                logger.info("    > [Speaker %s] %s", line.get("speaker"), line.get("text"))

        t = asyncio.create_task(_read())
        tasks.add(t)
        t.add_done_callback(tasks.discard)

    room.register_text_stream_handler(SUMMARY_TOPIC, on_summary)
    await room.connect(url, token)
    logger.info("Connected to room %s — listening %.0fs for summaries...", room.name, duration)

    await asyncio.sleep(duration)
    await room.disconnect()
    logger.info("Done. Received %d summary message(s).", received)
    return received


def main() -> None:
    parser = argparse.ArgumentParser(description="Observe Phontology node summaries")
    parser.add_argument("--api-url", help="Phontology API base URL")
    parser.add_argument("--session-id", help="Session ID to observe")
    parser.add_argument("--url", help="LiveKit URL (token mode)")
    parser.add_argument("--token", help="Frontend access token (token mode)")
    parser.add_argument("--duration", type=float, default=60.0, help="Seconds to listen")
    args = parser.parse_args()

    if args.api_url and args.session_id:
        url, token = _frontend_token(args.api_url, args.session_id)
    elif args.url and args.token:
        url, token = args.url, args.token
    else:
        parser.error("Provide either --api-url and --session-id, or --url and --token")

    count = asyncio.run(run(url, token, args.duration))
    raise SystemExit(0 if count > 0 else 1)


if __name__ == "__main__":
    main()
