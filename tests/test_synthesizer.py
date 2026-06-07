"""Tests for the synthesizer module."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.models import NodeSummary, ParticipantBreakdown, TranscriptLine


def _mock_client(one_liner="Cumulative summary.", topics=None, participants=None):
    """Build a MagicMock OpenAI client whose parse() returns the given fields."""
    parsed = MagicMock()
    parsed.one_line_summary = one_liner
    parsed.topics = topics if topics is not None else ["topic"]
    parsed.participants = participants if participants is not None else []
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(parsed=parsed))]
    client = MagicMock()
    client.chat.completions.parse = AsyncMock(return_value=response)
    return client


@pytest.mark.asyncio
async def test_summarize_node_empty_transcript():
    """Returns a 'no conversation' summary when transcript is blank."""
    from backend.synthesizer import summarize_node

    result = await summarize_node("node-1", "")
    assert isinstance(result, NodeSummary)
    assert result.node_id == "node-1"
    assert "no conversation" in result.one_line_summary.lower()
    assert result.topics == []
    assert result.participants == []


@pytest.mark.asyncio
async def test_summarize_node_whitespace_transcript():
    """Whitespace-only transcripts are treated as empty."""
    from backend.synthesizer import summarize_node

    result = await summarize_node("node-2", "   \n\t  ")
    assert "no conversation" in result.one_line_summary.lower()


@pytest.mark.asyncio
async def test_summarize_node_calls_openai():
    """With real transcript text, the synthesizer calls the OpenAI API."""
    from backend import synthesizer

    mock_parsed = MagicMock()
    mock_parsed.one_line_summary = "Developers discussing cloud pricing."
    mock_parsed.topics = ["cloud", "pricing"]
    mock_parsed.participants = [
        ParticipantBreakdown(label="Speaker 1", description="Asking about AWS costs")
    ]

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(parsed=mock_parsed))]

    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.completions = MagicMock()
    mock_client.chat.completions.parse = AsyncMock(return_value=mock_response)

    with patch.object(synthesizer, "_get_client", return_value=mock_client):
        result = await synthesizer.summarize_node("node-3", "So how much does AWS cost?")

    assert result.node_id == "node-3"
    assert result.one_line_summary == "Developers discussing cloud pricing."
    assert "cloud" in result.topics
    assert result.updated_at > 0
    mock_client.chat.completions.parse.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_summary_empty_no_llm_call():
    """No previous summary and no new lines → empty summary, no OpenAI call."""
    from backend import synthesizer

    client = _mock_client()
    with patch.object(synthesizer, "_get_client", return_value=client):
        result = await synthesizer.update_summary("node-1", None, [])

    assert "no conversation" in result.one_line_summary.lower()
    client.chat.completions.parse.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_summary_no_new_lines_keeps_previous():
    """Previous summary + no new lines → keep it (refresh timestamp), no OpenAI call."""
    from backend import synthesizer

    previous = NodeSummary(
        node_id="node-1",
        one_line_summary="Two people discussing canoes.",
        topics=["canoes"],
        participants=[ParticipantBreakdown(label="Speaker 0", description="Asks questions")],
        started_at=100.0,
        updated_at=100.0,
    )
    client = _mock_client()
    with patch.object(synthesizer, "_get_client", return_value=client):
        result = await synthesizer.update_summary("node-1", previous, [])

    assert result.one_line_summary == previous.one_line_summary
    assert result.topics == previous.topics
    assert result.started_at == 100.0
    assert result.updated_at >= previous.updated_at
    client.chat.completions.parse.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_summary_merges_previous_and_new():
    """With new lines, the prompt carries the previous summary AND the new text."""
    from backend import synthesizer

    previous = NodeSummary(
        node_id="node-1",
        one_line_summary="Talking about canoes.",
        topics=["canoes"],
        participants=[],
        started_at=100.0,
        updated_at=100.0,
    )
    new_lines = [
        TranscriptLine(
            line_id="stt-h1", timestamp=200.0, speaker="0", text="Now about the harvest."
        )
    ]
    client = _mock_client(one_liner="Canoes, then the harvest.", topics=["canoes", "harvest"])

    with patch.object(synthesizer, "_get_client", return_value=client):
        result = await synthesizer.update_summary("node-1", previous, new_lines)

    assert result.started_at == 100.0  # preserved from previous
    assert result.updated_at > 0
    assert "harvest" in result.topics
    # Inspect the user message sent to the LLM: must contain prior context + new line.
    user_msg = client.chat.completions.parse.call_args.kwargs["messages"][1]["content"]
    system_msg = client.chat.completions.parse.call_args.kwargs["messages"][0]["content"]
    assert "Talking about canoes." in user_msg
    assert "canoes" in user_msg
    assert "Now about the harvest." in user_msg
    assert "This table is talking about startup ideas" in system_msg
    assert "Discussing a speaker's experience at a previous event" in system_msg


@pytest.mark.asyncio
async def test_update_summary_dedupes_and_caps_topics():
    """Topics are case-insensitively de-duplicated and capped at MAX_TOPICS."""
    from backend import synthesizer

    noisy = ["Demo", "demo", "  Demo  ", "Setup", "Audio", "Topics", "Power", "Ports", "Recording"]
    client = _mock_client(topics=noisy)
    previous = NodeSummary(
        node_id="node-1",
        one_line_summary="x",
        topics=[],
        participants=[],
        started_at=1.0,
        updated_at=1.0,
    )
    new_lines = [TranscriptLine(line_id="l1", timestamp=2.0, text="hi")]

    with patch.object(synthesizer, "_get_client", return_value=client):
        result = await synthesizer.update_summary("node-1", previous, new_lines)

    assert len(result.topics) == synthesizer.MAX_TOPICS  # capped
    assert result.topics[0] == "Demo"  # first kept, trimmed
    assert sum(1 for t in result.topics if t.lower() == "demo") == 1  # variants collapsed
