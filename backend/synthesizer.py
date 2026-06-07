"""LLM-based summarization of node transcripts using OpenAI structured outputs."""

import os
import time

from openai import AsyncOpenAI
from pydantic import BaseModel

from .models import NodeSummary, ParticipantBreakdown, TranscriptLine

# Current small model recommended for structured outputs (see PROJECT.md / OpenAI docs).
DEFAULT_MODEL = "gpt-5.4-mini"

# Hard cap on topics per node. The prompt asks the model to consolidate, but we also
# enforce a ceiling so the dashboard topic list can never balloon (see _consolidate_topics).
MAX_TOPICS = 6

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    """Lazily construct the OpenAI client so import doesn't require credentials."""
    global _client
    if _client is None:
        _client = AsyncOpenAI()
    return _client


_SYSTEM_PROMPT = (
    "You are analyzing a real-time transcript from a microphone node at an event venue. "
    "Generate a concise, accurate summary of the conversation. "
    "The one_line_summary must be a very short dashboard label, usually 5-9 words. "
    "Examples: 'This table is talking about startup ideas'; "
    "'Discussing a speaker's experience at a previous event'; "
    "'Comparing demo feedback and next steps'. "
    "topics: a SHORT list of 3-6 high-level themes the conversation is about, each a brief "
    "noun phrase (about 2-4 words). Merge overlapping or near-duplicate topics into one and "
    "avoid granular play-by-play actions or individual utterances. "
    "Base your analysis only on the provided transcript text."
)

_UPDATE_SYSTEM_PROMPT = (
    "You maintain a CUMULATIVE summary of an ongoing conversation captured by a microphone "
    "node at an event venue. You are given your PREVIOUS summary and only the NEW transcript "
    "lines since then. Produce an updated summary reflecting the WHOLE conversation so far.\n"
    "- one_line_summary: describe the entire conversation so far, not just the latest lines. "
    "Make it a very short dashboard label, usually 5-9 words, with no long clauses. "
    "Examples: 'This table is talking about startup ideas'; "
    "'Discussing a speaker's experience at a previous event'; "
    "'Comparing demo feedback and next steps'.\n"
    "- topics: a SHORT list of 3-6 HIGH-LEVEL themes capturing what the conversation is "
    "about as a whole, each a brief noun phrase (about 2-4 words). MERGE overlapping or "
    "near-duplicate topics into one, and prefer broad themes over granular play-by-play "
    "actions or individual utterances. Revise the prior list by consolidating it rather than "
    "appending; never let it grow into a long list.\n"
    "- participants: update existing speaker descriptions as you learn more; do not invent "
    "speakers who do not appear in the transcript.\n"
    "Base everything only on the provided previous summary and new transcript lines."
)


class _SummarySchema(BaseModel):
    """Structured-output schema for the LLM (node_id/timestamps are injected by us)."""

    one_line_summary: str
    topics: list[str]
    participants: list[ParticipantBreakdown]


def _consolidate_topics(topics: list[str]) -> list[str]:
    """Trim, drop blanks, case-insensitively de-duplicate, and cap to MAX_TOPICS.

    A safety net on top of the prompt's consolidation instruction so the dashboard's
    topic list stays readable even if the model over-produces.
    """
    seen: set[str] = set()
    out: list[str] = []
    for topic in topics:
        cleaned = topic.strip()
        key = cleaned.lower()
        if not cleaned or key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) >= MAX_TOPICS:
            break
    return out


def _empty_summary(node_id: str) -> NodeSummary:
    """A placeholder summary for a node with no conversation yet."""
    now = time.time()
    return NodeSummary(
        node_id=node_id,
        one_line_summary="No conversation detected.",
        topics=[],
        participants=[],
        started_at=now,
        updated_at=now,
    )


def _format_lines(lines: list[TranscriptLine]) -> str:
    """Render transcript lines as `[hh:mm:ss] Speaker X: text` for the prompt."""
    rendered = []
    for ln in lines:
        ts = time.strftime("%H:%M:%S", time.localtime(ln.timestamp))
        speaker = ln.speaker if ln.speaker is not None else "?"
        rendered.append(f"[{ts}] Speaker {speaker}: {ln.text}")
    return "\n".join(rendered)


def _format_previous(previous: NodeSummary | None) -> str:
    """Render the previous structured summary as compact text for the prompt."""
    if previous is None:
        return "(none — this is the start of the conversation)"
    parts = [f"Summary: {previous.one_line_summary}"]
    if previous.topics:
        parts.append("Topics: " + ", ".join(previous.topics))
    if previous.participants:
        parts.append(
            "Participants:\n"
            + "\n".join(f"- {p.label}: {p.description}" for p in previous.participants)
        )
    return "\n".join(parts)


async def update_summary(
    node_id: str,
    previous: NodeSummary | None,
    new_lines: list[TranscriptLine],
) -> NodeSummary:
    """Evolve a node's cumulative summary by merging the previous summary with new lines.

    Skips the LLM call when there is nothing new (avoids drift-on-silence and wasted
    tokens). The caller is responsible for attaching `recent_transcript` and
    `relevant_moments`.
    """
    started_at = previous.started_at if previous is not None else time.time()

    if previous is None and not new_lines:
        return _empty_summary(node_id)

    if not new_lines and previous is not None:
        # No new speech this interval — keep the summary, just refresh its timestamp.
        return previous.model_copy(update={"updated_at": time.time()})

    user_content = (
        f"PREVIOUS SUMMARY:\n{_format_previous(previous)}\n\n"
        f"NEW TRANSCRIPT LINES:\n{_format_lines(new_lines)}"
    )

    response = await _get_client().chat.completions.parse(
        model=os.getenv("OPENAI_MODEL", DEFAULT_MODEL),
        messages=[
            {"role": "system", "content": _UPDATE_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        response_format=_SummarySchema,
    )

    parsed = response.choices[0].message.parsed
    return NodeSummary(
        node_id=node_id,
        one_line_summary=parsed.one_line_summary,
        topics=_consolidate_topics(parsed.topics),
        participants=parsed.participants,
        started_at=started_at,
        updated_at=time.time(),
    )


async def summarize_node(node_id: str, transcript_context: str) -> NodeSummary:
    """Generate a from-scratch summary of a node's conversation from transcript text.

    Retained as a stateless fallback / for tests; the agent uses `update_summary`.
    """
    if not transcript_context.strip():
        return _empty_summary(node_id)

    response = await _get_client().chat.completions.parse(
        model=os.getenv("OPENAI_MODEL", DEFAULT_MODEL),
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": f"Transcript:\n{transcript_context}"},
        ],
        response_format=_SummarySchema,
    )

    parsed = response.choices[0].message.parsed
    return NodeSummary(
        node_id=node_id,
        one_line_summary=parsed.one_line_summary,
        topics=_consolidate_topics(parsed.topics),
        participants=parsed.participants,
        updated_at=time.time(),
    )
