"""LLM-based summarization of node transcripts using OpenAI structured outputs."""

import os
import time

from openai import AsyncOpenAI
from pydantic import BaseModel

from .models import NodeSummary, ParticipantBreakdown

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI()
    return _client


_SYSTEM_PROMPT = (
    "You are analyzing a real-time transcript from a microphone node at an event venue. "
    "Generate a concise, accurate summary of the conversation. "
    "Base your analysis only on the provided transcript text."
)


class _SummarySchema(BaseModel):
    """Internal schema for OpenAI structured output (node_id and updated_at are injected after)."""

    one_line_summary: str
    topics: list[str]
    participants: list[ParticipantBreakdown]


async def summarize_node(node_id: str, transcript_context: str) -> NodeSummary:
    """Generate a structured summary of a node's conversation from transcript context.

    Returns a NodeSummary with empty fields if the transcript is blank.
    """
    if not transcript_context.strip():
        return NodeSummary(
            node_id=node_id,
            one_line_summary="No conversation detected.",
            topics=[],
            participants=[],
            updated_at=time.time(),
        )

    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    response = await _get_client().beta.chat.completions.parse(
        model=model,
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
        topics=parsed.topics,
        participants=parsed.participants,
        updated_at=time.time(),
    )
