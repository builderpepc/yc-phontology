"""LiveKit agent worker for Phontology.

One agent process is dispatched per session room. It:
  - Subscribes to audio tracks from nodes and runs STT via LiveKit Inference.
  - Receives transcript chunks from nodes doing on-device STT (phontology.transcript topic).
  - Maintains a rolling per-node conversation summary, evolved incrementally each interval.
  - Ingests every segment into Moss and surfaces semantically-relevant past moments.
  - Publishes summaries (with a recent transcript window) back on phontology.summary.

Run with:
    uv run python -m backend.agent start
"""

import asyncio
import contextlib
import logging
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

from dotenv import load_dotenv
from livekit import agents, rtc
from livekit.agents import AgentServer, AutoSubscribe, JobContext, inference
from livekit.agents.stt import SpeechEventType
from moss import DocumentInfo, MossClient, QueryOptions

from .models import NodeSummary, RelevantMoment, TranscriptChunk, TranscriptLine
from .synthesizer import update_summary

load_dotenv()

logger = logging.getLogger(__name__)

TRANSCRIPT_TOPIC = "phontology.transcript"
SUMMARY_TOPIC = "phontology.summary"
SUMMARY_INTERVAL_SECS = 5.0
RECENT_WINDOW = 25  # verbatim transcript lines kept for the dashboard detail view
RELEVANT_TOP_K = 5  # Moss "relevant moments" surfaced per summary

# load_threshold=inf disables the worker's CPU-load availability gate. Phontology
# runs a single worker on one (often busy) demo machine, where the default prod
# threshold of 0.7 makes the worker flap to "unavailable" and refuse job dispatch,
# leaving connected nodes with no agent to transcribe them. We want it to always
# accept work; scale out with more workers rather than load-gating this one.
server = AgentServer(load_threshold=float("inf"))


@dataclass
class NodeState:
    """Per-node conversation state held by the agent for the life of one session."""

    node_id: str
    started_at: float
    recent: deque[TranscriptLine]
    pending: list[TranscriptLine] = field(default_factory=list)
    summary: NodeSummary | None = None
    moss_session: object | None = None
    session_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    loop_task: asyncio.Task | None = None

    def add_line(self, line: TranscriptLine) -> None:
        """Record a transcript line into both the bounded window and the pending batch."""
        self.recent.append(line)
        self.pending.append(line)

    def drain_pending(self) -> list[TranscriptLine]:
        """Atomically take and clear the lines accumulated since the last summary."""
        lines, self.pending = self.pending, []
        return lines


def _moss_client() -> MossClient:
    """Initialize the Moss client using project credentials from the environment."""
    return MossClient(
        os.environ["MOSS_PROJECT_ID"],
        os.environ["MOSS_PROJECT_KEY"],
    )


@server.rtc_session(agent_name="phontology-agent")
async def phontology_session(ctx: JobContext) -> None:
    """Handle one Phontology session room."""
    room = ctx.room
    moss = _moss_client()

    nodes: dict[str, NodeState] = {}
    tracked_tracks: set[str] = set()
    # node_id -> sid of the node's CURRENT audio track. On disconnect/reconnect a node
    # republishes with a new sid; this lets a stale STT stream stop recording so the same
    # utterance isn't transcribed twice into one node's transcript.
    current_track: dict[str, str] = {}
    background_tasks: set[asyncio.Task] = set()

    def _spawn(coro: object) -> asyncio.Task:
        t = asyncio.create_task(coro)  # type: ignore[arg-type]
        background_tasks.add(t)
        t.add_done_callback(background_tasks.discard)
        return t

    async def _get_moss_session(state: NodeState) -> object:
        """Lazily create the per-node Moss session, guarded against concurrent creation."""
        if state.moss_session is None:
            async with state.session_lock:
                if state.moss_session is None:
                    index_name = f"{room.name}-{state.node_id}"
                    state.moss_session = await moss.session(index_name=index_name)
                    logger.info(
                        "Created Moss session for node %s (index=%s)", state.node_id, index_name
                    )
        return state.moss_session

    async def _ingest_to_moss(state: NodeState, line: TranscriptLine) -> None:
        """Add a transcript line to the node's Moss index (full-history store)."""
        session = await _get_moss_session(state)
        await session.add_docs(  # type: ignore[attr-defined]
            [
                DocumentInfo(
                    id=f"{state.node_id}:{line.timestamp}",
                    text=line.text,
                    metadata={
                        "node_id": state.node_id,
                        "ts": str(line.timestamp),
                        "speaker": line.speaker or "",
                    },
                )
            ]
        )

    def _record_line(node_id: str, line: TranscriptLine) -> None:
        """Buffer a transcript line and kick off its Moss ingestion."""
        state = nodes.get(node_id)
        if state is None:
            return
        state.add_line(line)
        _spawn(_ingest_to_moss(state, line))

    async def _query_relevant_moments(
        state: NodeState, summary: NodeSummary
    ) -> list[RelevantMoment]:
        """Retrieve the most relevant past moments from Moss for the current topics."""
        if state.moss_session is None or not summary.topics:
            return []
        query = ", ".join(summary.topics) or summary.one_line_summary
        try:
            result = await state.moss_session.query(  # type: ignore[attr-defined]
                query, QueryOptions(top_k=RELEVANT_TOP_K)
            )
        except Exception:
            logger.exception("Moss query failed for node %s", state.node_id)
            return []

        moments: list[RelevantMoment] = []
        for doc in result.docs:
            meta = getattr(doc, "metadata", None) or {}
            ts: float | None = None
            with contextlib.suppress(TypeError, ValueError):
                ts = float(meta["ts"]) if meta.get("ts") else None
            moments.append(
                RelevantMoment(
                    text=doc.text,
                    speaker=meta.get("speaker") or None,
                    timestamp=ts,
                    score=getattr(doc, "score", 0.0),
                )
            )
        return moments

    async def _summary_loop(node_id: str) -> None:
        """Evolve and publish the node's rolling summary every interval."""
        state = nodes[node_id]
        await asyncio.sleep(SUMMARY_INTERVAL_SECS)  # let the first window of audio arrive
        while True:
            try:
                new_lines = state.drain_pending()  # synchronous swap — race-free
                summary = await update_summary(node_id, state.summary, new_lines)
                summary.relevant_moments = await _query_relevant_moments(state, summary)
                summary.recent_transcript = list(state.recent)
                summary.started_at = state.started_at
                state.summary = summary
                await room.local_participant.send_text(
                    summary.model_dump_json(), topic=SUMMARY_TOPIC
                )
                logger.info("Published summary for node %s: %s", node_id, summary.one_line_summary)
            except Exception:
                logger.exception("Failed to summarize node %s", node_id)
            await asyncio.sleep(SUMMARY_INTERVAL_SECS)

    def _ensure_node(node_id: str) -> NodeState:
        """Register a participant as a node (idempotent) and start its summary loop."""
        state = nodes.get(node_id)
        if state is None:
            logger.info("Tracking node: %s", node_id)
            state = NodeState(
                node_id=node_id,
                started_at=time.time(),
                recent=deque(maxlen=RECENT_WINDOW),
            )
            nodes[node_id] = state
            state.loop_task = _spawn(_summary_loop(node_id))
        return state

    async def _process_audio_track(
        participant: rtc.RemoteParticipant, track: rtc.RemoteAudioTrack
    ) -> None:
        """Run STT (LiveKit Inference, Deepgram Nova-3, diarization) and record lines."""
        if track.sid in tracked_tracks:
            return
        tracked_tracks.add(track.sid)

        node_id = participant.identity
        # Mark this as the node's active track; any earlier stream for this node is now stale.
        current_track[node_id] = track.sid
        logger.info("Starting STT for node %s", node_id)

        stt_instance = inference.STT(
            model="deepgram/nova-3-general",
            language="en",
            extra_kwargs={"diarize": True},
        )
        stt_stream = stt_instance.stream()

        async def _drain_stt() -> None:
            try:
                async for event in stt_stream:
                    # A newer track for this node has superseded us — stop recording so the
                    # same audio isn't double-transcribed (handles disconnect/reconnect).
                    if current_track.get(node_id) != track.sid:
                        continue
                    if event.type == SpeechEventType.FINAL_TRANSCRIPT:
                        alt = event.alternatives[0]
                        text = alt.text.strip()
                        if not text:
                            continue
                        speaker = str(alt.speaker_id) if alt.speaker_id is not None else None
                        _record_line(
                            node_id,
                            TranscriptLine(
                                line_id=f"stt-{uuid.uuid4().hex[:8]}",
                                timestamp=time.time(),
                                speaker=speaker,
                                text=text,
                            ),
                        )
            finally:
                await stt_stream.aclose()

        try:
            async with asyncio.TaskGroup() as tg:
                tg.create_task(_drain_stt())
                audio_stream = rtc.AudioStream(track)
                async for audio_event in audio_stream:
                    stt_stream.push_frame(audio_event.frame)
                stt_stream.end_input()
        except Exception:
            logger.exception("Audio processing error for node %s", node_id)

    # Nodes doing on-device STT send TranscriptChunk JSON over this topic.
    _text_stream_tasks: set[asyncio.Task] = set()

    def _handle_transcript_stream(reader: object, participant_identity: str) -> None:
        """Processes incoming TranscriptChunk JSON objects from a LiveKit text stream."""

        async def _read() -> None:
            try:
                async for chunk_json in reader:  # type: ignore[attr-defined]
                    chunk = TranscriptChunk.model_validate_json(chunk_json)
                    if chunk.is_final and chunk.text.strip():
                        _ensure_node(participant_identity)
                        _record_line(
                            participant_identity,
                            TranscriptLine(
                                line_id=f"chunk-{uuid.uuid4().hex[:8]}",
                                timestamp=chunk.timestamp,
                                speaker=chunk.speaker,
                                text=chunk.text.strip(),
                            ),
                        )
            except Exception:
                logger.exception("Error reading transcript stream from %s", participant_identity)

        t = asyncio.create_task(_read())
        _text_stream_tasks.add(t)
        t.add_done_callback(_text_stream_tasks.discard)

    room.register_text_stream_handler(TRANSCRIPT_TOPIC, _handle_transcript_stream)

    @room.on("track_subscribed")
    def on_track_subscribed(
        track: rtc.RemoteTrack,
        _publication: rtc.RemoteTrackPublication,
        participant: rtc.RemoteParticipant,
    ) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            _ensure_node(participant.identity)
            _spawn(_process_audio_track(participant, track))  # type: ignore[arg-type]

    async def _shutdown() -> None:
        """Cancel all per-node summary loops and clear state on session end."""
        tasks = [s.loop_task for s in nodes.values() if s.loop_task]
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t
        nodes.clear()
        logger.info("Agent shut down; cleared %d node loop(s)", len(tasks))

    ctx.add_shutdown_callback(_shutdown)

    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)

    # Handle audio tracks already published when the agent connects.
    for participant in room.remote_participants.values():
        for pub in participant.track_publications.values():
            if pub.track and pub.track.kind == rtc.TrackKind.KIND_AUDIO:
                _ensure_node(participant.identity)
                _spawn(_process_audio_track(participant, pub.track))  # type: ignore[arg-type]

    logger.info("Agent ready in room: %s", room.name)
    await asyncio.sleep(float("inf"))


def main_agent() -> None:
    """Entrypoint to run the LiveKit AgentServer CLI."""
    agents.cli.run_app(server)


if __name__ == "__main__":
    main_agent()
