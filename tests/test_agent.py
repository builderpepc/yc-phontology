"""Tests for the agent's pure per-node state helpers (NodeState)."""

from collections import deque

from backend.agent import RECENT_WINDOW, NodeState
from backend.models import TranscriptLine


def _state() -> NodeState:
    return NodeState(node_id="node-1", started_at=0.0, recent=deque(maxlen=RECENT_WINDOW))


def _line(i: int) -> TranscriptLine:
    return TranscriptLine(line_id=f"l{i}", timestamp=float(i), speaker="0", text=f"line {i}")


def test_add_line_populates_recent_and_pending():
    state = _state()
    state.add_line(_line(1))
    state.add_line(_line(2))
    assert [ln.text for ln in state.recent] == ["line 1", "line 2"]
    assert [ln.text for ln in state.pending] == ["line 1", "line 2"]


def test_drain_pending_returns_and_clears():
    state = _state()
    state.add_line(_line(1))
    state.add_line(_line(2))
    drained = state.drain_pending()
    assert [ln.text for ln in drained] == ["line 1", "line 2"]
    assert state.pending == []
    # the recent window is unaffected by draining pending
    assert len(state.recent) == 2


def test_recent_window_is_bounded():
    state = _state()
    for i in range(RECENT_WINDOW + 5):
        state.add_line(_line(i))
    assert len(state.recent) == RECENT_WINDOW
    # oldest lines evicted; newest retained
    assert state.recent[-1].text == f"line {RECENT_WINDOW + 4}"
    # pending is independent of the bounded window — it kept everything until drained
    assert len(state.pending) == RECENT_WINDOW + 5


def test_pending_independent_of_window_eviction():
    state = _state()
    for i in range(RECENT_WINDOW + 3):
        state.add_line(_line(i))
    drained = state.drain_pending()
    assert len(drained) == RECENT_WINDOW + 3  # nothing lost from pending despite deque eviction
