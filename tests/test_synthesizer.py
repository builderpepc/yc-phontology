"""Tests for the synthesizer module."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.models import NodeSummary, ParticipantBreakdown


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
    mock_client.beta = MagicMock()
    mock_client.beta.chat = MagicMock()
    mock_client.beta.chat.completions = MagicMock()
    mock_client.beta.chat.completions.parse = AsyncMock(return_value=mock_response)

    with patch.object(synthesizer, "_get_client", return_value=mock_client):
        result = await synthesizer.summarize_node("node-3", "So how much does AWS cost?")

    assert result.node_id == "node-3"
    assert result.one_line_summary == "Developers discussing cloud pricing."
    assert "cloud" in result.topics
    assert result.updated_at > 0
    mock_client.beta.chat.completions.parse.assert_awaited_once()
