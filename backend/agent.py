"""LiveKit agent worker for Phontology.

One agent process is dispatched per session room. It:
  - Subscribes to audio tracks from nodes and runs STT via LiveKit Inference.
  - Receives transcript chunks from nodes doing on-device STT (phontology.transcript topic).
  - Ingests all transcripts into Moss for per-node retrieval.
  - Periodically generates LLM summaries and publishes them back on phontology.summary.

Run with:
    uv run python -m backend.agent start
"""

import asyncio
import logging
import os
import time

from dotenv import load_dotenv
from livekit import agents, rtc
from livekit.agents import AgentServer, AutoSubscribe, JobContext, inference
from livekit.agents.stt import SpeechEventType
from moss import DocumentInfo, MossClient, QueryOptions

from .models import TranscriptChunk
from .synthesizer import summarize_node

load_dotenv()

logger = logging.getLogger(__name__)

TRANSCRIPT_TOPIC = "phontology.transcript"
SUMMARY_TOPIC = "phontology.summary"
SUMMARY_INTERVAL_SECS = 5.0
MOSS_QUERY_TOP_K = 30

server = AgentServer()


def _moss_client() -> MossClient:
    return MossClient(
        os.environ["MOSS_PROJECT_ID"],
        os.environ["MOSS_PROJECT_KEY"],
    )


@server.rtc_session(agent_name="phontology-agent")
async def phontology_session(ctx: JobContext) -> None:
    """Handle one Phontology session room."""
    room = ctx.room
    moss = _moss_client()

    # Mapping of node_id → Moss session (created lazily per node)
    moss_sessions: dict[str, object] = {}
    # Task handles kept alive until they finish
    background_tasks: set[asyncio.Task] = set()

    def _spawn(coro: object) -> asyncio.Task:
        t = asyncio.create_task(coro)  # type: ignore[arg-type]
        background_tasks.add(t)
        t.add_done_callback(background_tasks.discard)
        return t

    async def _get_moss_session(node_id: str) -> object:
        if node_id not in moss_sessions:
            # One Moss session per node, namespaced under the room
            index_name = f"{room.name}-{node_id}"
            moss_sessions[node_id] = await moss.session(index_name=index_name)
            logger.info("Created Moss session for node %s (index=%s)", node_id, index_name)
        return moss_sessions[node_id]

    async def _ingest_transcript(node_id: str, text: str) -> None:
        """Add a final transcript segment to the node's Moss index."""
        session = await _get_moss_session(node_id)
        doc_id = f"{node_id}:{time.time()}"
        await session.add_docs(  # type: ignore[attr-defined]
            [DocumentInfo(id=doc_id, text=text, metadata={"node_id": node_id})]
        )

    async def _summary_loop(node_id: str) -> None:
        """Periodically query Moss for context and publish an LLM summary."""
        await asyncio.sleep(SUMMARY_INTERVAL_SECS)  # give first window of audio time to arrive
        while True:
            session = await _get_moss_session(node_id)
            try:
                results = await session.query(  # type: ignore[attr-defined]
                    "recent conversation topics and speakers",
                    QueryOptions(top_k=MOSS_QUERY_TOP_K),
                )
                context = "\n".join(doc.text for doc in results.docs)
                summary = await summarize_node(node_id, context)
                await room.local_participant.send_text(
                    summary.model_dump_json(),
                    topic=SUMMARY_TOPIC,
                )
                logger.info("Published summary for node %s: %s", node_id, summary.one_line_summary)
            except Exception:
                logger.exception("Failed to summarize node %s", node_id)
            await asyncio.sleep(SUMMARY_INTERVAL_SECS)

    async def _process_audio_track(participant: rtc.RemoteParticipant, track: rtc.RemoteAudioTrack) -> None:
        """Run STT on a node's audio track and ingest speaker-labeled transcripts into Moss.

        Uses LiveKit Inference (Deepgram Nova-3) with diarization enabled so each
        transcript segment is tagged with a speaker_id, giving the LLM the speaker
        context it needs to produce accurate participant breakdowns.
        """
        node_id = participant.identity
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
                    if event.type == SpeechEventType.FINAL_TRANSCRIPT:
                        alt = event.alternatives[0]
                        text = alt.text.strip()
                        if not text:
                            continue
                        # Prefix with speaker label so the LLM sees who said what.
                        speaker = f"Speaker {alt.speaker_id}" if alt.speaker_id is not None else "Speaker ?"
                        labeled = f"[{speaker}] {text}"
                        logger.debug("STT [%s]: %s", node_id, labeled)
                        _spawn(_ingest_transcript(node_id, labeled))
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

    # Track which nodes already have a summary loop running. A participant only
    # counts as a node once it publishes audio or sends transcript chunks — this
    # excludes view-only subscribers such as the dashboard.
    summary_loops: dict[str, asyncio.Task] = {}

    def _ensure_summary_loop(node_id: str) -> None:
        if node_id not in summary_loops:
            logger.info("Tracking node: %s", node_id)
            summary_loops[node_id] = _spawn(_summary_loop(node_id))

    # Nodes doing on-device STT send TranscriptChunk JSON over this topic.
    _text_stream_tasks: set[asyncio.Task] = set()

    def _handle_transcript_stream(reader: object, participant_identity: str) -> None:
        async def _read() -> None:
            try:
                async for chunk_json in reader:  # type: ignore[attr-defined]
                    chunk = TranscriptChunk.model_validate_json(chunk_json)
                    if chunk.is_final and chunk.text.strip():
                        _ensure_summary_loop(participant_identity)
                        _spawn(_ingest_transcript(participant_identity, chunk.text.strip()))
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
            _ensure_summary_loop(participant.identity)
            _spawn(_process_audio_track(participant, track))  # type: ignore[arg-type]

    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)

    # Handle audio tracks already published when the agent connects.
    for participant in room.remote_participants.values():
        for pub in participant.track_publications.values():
            if pub.track and pub.track.kind == rtc.TrackKind.KIND_AUDIO:
                _ensure_summary_loop(participant.identity)
                _spawn(_process_audio_track(participant, pub.track))  # type: ignore[arg-type]

    logger.info("Agent ready in room: %s", room.name)
    await asyncio.sleep(float("inf"))


def main_agent() -> None:
    agents.cli.run_app(server)


if __name__ == "__main__":
    main_agent()
