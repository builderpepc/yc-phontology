# Close the 5 PROJECT.md Spec Gaps — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement the five PROJECT.md features that are specified but missing — floor-plan config, transcript entries in the detail view, an on-device-STT browser node, a Linux headless node, and a mobile-responsive dashboard — without breaking the existing audio→STT→Moss→summary→dashboard pipeline.

**Architecture:** Five additive, independent milestones. Backend data-model additions are backward-compatible (new optional fields). Transcript logic is extracted from the agent's session closure into a small testable module (`backend/transcripts.py`). The floor plan is a URL stored on the session (no upload/storage). The on-device node uses the Web Speech API and LiveKit text streams (`sendText`) on the existing `phontology.transcript` topic; the backend receiver is hardened to read the full stream. The headless node registers via the API to get a publish token, then streams the mic with `sounddevice` → `livekit.rtc`.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, `livekit`/`livekit-agents`/`livekit-api`, `moss`, `openai`, `sounddevice` (all already installed — **no new dependencies**); vanilla JS + `livekit-client@2` (ESM) on the front end; pytest (`asyncio_mode=auto`) + `fastapi.testclient`; ruff.

**Verified API facts (checked against live LiveKit docs + SDK source, 2026-06-07):**
- JS send: `await room.localParticipant.sendText(jsonString, { topic })` — awaitable, auto-chunks, returns `TextStreamInfo`.
- Python receive: `room.register_text_stream_handler(topic, handler)` is **sync**; handler signature is `(reader, participant_identity: str)`; read the full message with `await reader.read_all()`. The existing `async for chunk in reader: json.loads(chunk)` is buggy — chunks are partial 15 KB slices.
- Python audio publish: `rtc.AudioSource(48000, 1)` → `rtc.LocalAudioTrack.create_audio_track("mic", source)` → `await room.local_participant.publish_track(track, opts)` with `opts.source = rtc.TrackSource.SOURCE_MICROPHONE`; push int16 PCM via `rtc.AudioFrame(data, 48000, 1, 480)` + `await source.capture_frame(frame)`; bridge the sounddevice callback thread with `loop.call_soon_threadsafe(queue.put_nowait, frame)`.

---

## File Structure

| File | Status | Responsibility |
|------|--------|----------------|
| `backend/models.py` | modify | Add `TranscriptEntry`; add `floorplan_url` to `Session`; add `recent_transcripts` to `NodeSummary`. |
| `backend/transcripts.py` | **create** | Testable transcript helpers: `parse_speaker`, `NodeTranscripts` (bounded buffer), `decode_transcript_chunk`. |
| `backend/api.py` | modify | Accept/return/store `floorplan_url` on session create. |
| `backend/agent.py` | modify | Use `NodeTranscripts` per node; attach `recent_transcripts` to published summary; fix the text-stream receiver to use `read_all()`. |
| `frontend/index.html` | modify (×3) | Render floor-plan image; show recent-transcript section; add mobile breakpoint. |
| `node_client/index.html` | modify | Mode toggle: stream audio vs on-device STT (Web Speech API → `sendText`). |
| `node_client/__init__.py` | **create** | Make `node_client` importable so `headless.py` is testable. |
| `node_client/headless.py` | **create** | Linux/Pi headless node: API self-registration + mic capture/publish. |
| `tests/conftest.py` | **create** | `client` fixture (TestClient with LiveKit stubbed). |
| `tests/test_models.py` | modify | Tests for the new model fields. |
| `tests/test_transcripts.py` | **create** | Tests for the transcript helpers. |
| `tests/test_api.py` | **create** | Tests for the floor-plan + node endpoints. |
| `tests/test_headless.py` | **create** | Tests for headless registration + arg parsing. |
| `SETUP.md`, `PROJECT.md` | modify | Document the new demo flow + mark features implemented. |

---

## Task 1: Shared data-model additions

**Files:**
- Modify: `backend/models.py`
- Test: `tests/test_models.py`

- [ ] **Step 1: Write the failing tests** — append to `tests/test_models.py`:

```python
def test_session_floorplan_url_defaults_none():
    from backend.models import Session

    s = Session(session_id="s1", name="Demo", room_name="r1", nodes={}, created_at=1.0)
    assert s.floorplan_url is None


def test_session_accepts_floorplan_url():
    from backend.models import Session

    s = Session(
        session_id="s1", name="Demo", room_name="r1", nodes={}, created_at=1.0,
        floorplan_url="https://example.com/plan.png",
    )
    assert s.floorplan_url == "https://example.com/plan.png"


def test_transcript_entry_roundtrip():
    from backend.models import TranscriptEntry

    e = TranscriptEntry(speaker="Speaker 0", text="hi", ts=1.0)
    recovered = TranscriptEntry.model_validate_json(e.model_dump_json())
    assert recovered.speaker == "Speaker 0"
    assert recovered.text == "hi"


def test_node_summary_recent_transcripts_default_empty():
    from backend.models import NodeSummary

    s = NodeSummary(node_id="n1", one_line_summary="x", topics=[], participants=[])
    assert s.recent_transcripts == []


def test_node_summary_with_recent_transcripts_roundtrip():
    from backend.models import NodeSummary, TranscriptEntry

    s = NodeSummary(
        node_id="n1", one_line_summary="x", topics=[], participants=[],
        recent_transcripts=[TranscriptEntry(speaker=None, text="hi", ts=1.0)],
    )
    recovered = NodeSummary.model_validate_json(s.model_dump_json())
    assert recovered.recent_transcripts[0].text == "hi"
    assert recovered.recent_transcripts[0].speaker is None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_models.py -q`
Expected: FAIL — `TypeError`/`ValidationError` for unknown `floorplan_url`, and `ImportError: cannot import name 'TranscriptEntry'`.

- [ ] **Step 3: Implement the model changes** in `backend/models.py`.

Add `floorplan_url` to `Session` (after `created_at`):

```python
class Session(BaseModel):
    """An event session, backed by a LiveKit room and a Moss index."""

    session_id: str
    name: str
    room_name: str
    nodes: dict[str, NodeConfig]
    created_at: float
    floorplan_url: str | None = None
```

Add the new `TranscriptEntry` model immediately before `NodeSummary`:

```python
class TranscriptEntry(BaseModel):
    """One recent transcript line shown in the dashboard detail view."""

    speaker: str | None
    text: str
    ts: float
```

Add `recent_transcripts` to `NodeSummary`:

```python
class NodeSummary(BaseModel):
    """LLM-generated summary of a node's current conversation."""

    node_id: str
    one_line_summary: str
    topics: list[str]
    participants: list[ParticipantBreakdown]
    recent_transcripts: list[TranscriptEntry] = []
    updated_at: float = 0.0
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_models.py -q`
Expected: PASS (all model tests, including the 4 pre-existing ones).

- [ ] **Step 5: Commit**

```bash
git add backend/models.py tests/test_models.py
git commit -m "feat: add floorplan_url, TranscriptEntry, recent_transcripts to models"
```

---

## Task 2: Floor-plan config — backend (Milestone 1)

**Files:**
- Create: `tests/conftest.py`
- Create: `tests/test_api.py`
- Modify: `backend/api.py`

- [ ] **Step 1: Create the test fixture** — `tests/conftest.py`:

```python
"""Shared pytest fixtures for API tests."""

import pytest


class _FakeLiveKitCM:
    """Async context manager standing in for backend.api._livekit_api()."""

    def __init__(self, lk):
        self._lk = lk

    async def __aenter__(self):
        return self._lk

    async def __aexit__(self, *exc):
        return False


@pytest.fixture
def client(monkeypatch):
    """A FastAPI TestClient with LiveKit env set and network calls stubbed out."""
    from unittest.mock import AsyncMock, MagicMock

    monkeypatch.setenv("LIVEKIT_URL", "wss://test.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "test-key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "test-secret-0123456789abcdef")

    lk = MagicMock()
    lk.room.create_room = AsyncMock()
    lk.agent_dispatch.create_dispatch = AsyncMock()
    monkeypatch.setattr("backend.api._livekit_api", lambda: _FakeLiveKitCM(lk))

    from fastapi.testclient import TestClient

    from backend.api import _sessions, app

    _sessions.clear()
    return TestClient(app)
```

- [ ] **Step 2: Write the failing tests** — `tests/test_api.py`:

```python
"""Tests for the Phontology REST API."""


def test_create_session_without_floorplan_url(client):
    resp = client.post("/sessions", json={"name": "Demo Night"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"]
    assert body["room_name"].startswith("phontology-")
    assert body["floorplan_url"] is None


def test_create_session_with_floorplan_url(client):
    url = "https://example.com/plan.png"
    resp = client.post("/sessions", json={"name": "Demo", "floorplan_url": url})
    assert resp.status_code == 200
    assert resp.json()["floorplan_url"] == url


def test_get_session_includes_floorplan_url(client):
    url = "https://example.com/plan.png"
    created = client.post("/sessions", json={"name": "Demo", "floorplan_url": url}).json()
    resp = client.get(f"/sessions/{created['session_id']}")
    assert resp.status_code == 200
    assert resp.json()["floorplan_url"] == url


def test_register_node_returns_token(client):
    sid = client.post("/sessions", json={"name": "Demo"}).json()["session_id"]
    resp = client.post(
        f"/sessions/{sid}/nodes",
        json={"name": "Table A", "location_x": 0.3, "location_y": 0.4},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["node_id"].startswith("node-")
    assert body["token"]
    assert body["livekit_url"] == "wss://test.livekit.cloud"
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest tests/test_api.py -q`
Expected: FAIL — `test_create_session_*` get `floorplan_url is None`/key errors because the response model has no `floorplan_url` field yet. (`test_register_node_returns_token` may already pass.)

- [ ] **Step 4: Implement the API changes** in `backend/api.py`.

Update `CreateSessionRequest`:

```python
class CreateSessionRequest(BaseModel):
    name: str
    floorplan_url: str | None = None
```

Update `CreateSessionResponse`:

```python
class CreateSessionResponse(BaseModel):
    session_id: str
    room_name: str
    floorplan_url: str | None = None
```

In `create_session`, store the URL on the `Session` and return it. The `Session(...)` construction becomes:

```python
    _sessions[session_id] = Session(
        session_id=session_id,
        name=req.name,
        room_name=room_name,
        nodes={},
        created_at=time.time(),
        floorplan_url=req.floorplan_url,
    )
    return CreateSessionResponse(
        session_id=session_id,
        room_name=room_name,
        floorplan_url=req.floorplan_url,
    )
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/test_api.py -q`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/api.py tests/conftest.py tests/test_api.py
git commit -m "feat: accept and return floorplan_url on session create"
```

---

## Task 3: Floor-plan config — frontend (Milestone 1)

**Files:**
- Modify: `frontend/index.html`

This is a DOM/CSS change verified visually (no unit test).

- [ ] **Step 1: Add the floor-plan image CSS.** In the `<style>` block, immediately after the `.floorplan-grid { ... }` rule, add:

```css
    .floorplan-img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; pointer-events: none; }
```

- [ ] **Step 2: Add a `setFloorplan` function.** In the `<script type="module">`, add this function just above `function renderNodes() {`:

```javascript
  function setFloorplan(url) {
    const fp = $('floorplan');
    let img = document.getElementById('floorplanImg');
    if (!img) {
      img = document.createElement('img');
      img.id = 'floorplanImg';
      img.className = 'floorplan-img';
      fp.prepend(img);
    }
    img.src = url;
    const grid = fp.querySelector('.floorplan-grid');
    if (grid) grid.style.opacity = '0.15';
  }
```

- [ ] **Step 3: Call it on connect.** In the `connectBtn` click handler, immediately after the line `renderNodes();`, add:

```javascript
      if (session.floorplan_url) setFloorplan(session.floorplan_url);
```

- [ ] **Step 4: Verify visually.**

Run (three terminals or background):
```bash
uv run uvicorn backend.api:app --port 8000 &
uv run python -m http.server 3000 --directory frontend &
SID=$(curl -s -X POST http://localhost:8000/sessions -H 'Content-Type: application/json' \
  -d '{"name":"FP Test","floorplan_url":"https://upload.wikimedia.org/wikipedia/commons/8/8a/Floor_plan_example.png"}' | jq -r .session_id)
curl -s -X POST http://localhost:8000/sessions/$SID/nodes -H 'Content-Type: application/json' \
  -d '{"name":"Table A","location_x":0.4,"location_y":0.5}' > /dev/null
echo "Open http://localhost:3000 , connect with session id: $SID"
```
Expected: after connecting, the floor-plan image renders behind the node marker; the dotted grid fades. (Use the Playwright MCP `browser_navigate` + `browser_take_screenshot` to capture evidence, or check manually.) Stop the background servers when done.

- [ ] **Step 5: Commit**

```bash
git add frontend/index.html
git commit -m "feat: render floor-plan image on the dashboard"
```

---

## Task 4: Transcript helpers (Milestone 2 core)

**Files:**
- Create: `backend/transcripts.py`
- Test: `tests/test_transcripts.py`

- [ ] **Step 1: Write the failing tests** — `tests/test_transcripts.py`:

```python
"""Tests for transcript parsing and buffering helpers."""

from backend.models import TranscriptChunk, TranscriptEntry
from backend.transcripts import NodeTranscripts, decode_transcript_chunk, parse_speaker


def test_parse_speaker_with_prefix():
    speaker, text = parse_speaker("[Speaker 0] hello there")
    assert speaker == "Speaker 0"
    assert text == "hello there"


def test_parse_speaker_without_prefix():
    speaker, text = parse_speaker("no label here")
    assert speaker is None
    assert text == "no label here"


def test_node_transcripts_appends_and_parses():
    nt = NodeTranscripts(maxlen=20)
    entry = nt.add("[Speaker 1] hi", 123.0)
    assert isinstance(entry, TranscriptEntry)
    assert entry.speaker == "Speaker 1"
    assert entry.text == "hi"
    assert entry.ts == 123.0
    assert nt.entries() == [entry]


def test_node_transcripts_is_bounded():
    nt = NodeTranscripts(maxlen=3)
    for i in range(5):
        nt.add(f"line {i}", float(i))
    assert [e.text for e in nt.entries()] == ["line 2", "line 3", "line 4"]


def test_node_transcripts_entries_returns_copy():
    nt = NodeTranscripts()
    nt.add("a", 1.0)
    snapshot = nt.entries()
    nt.add("b", 2.0)
    assert len(snapshot) == 1


def test_decode_transcript_chunk_valid_final():
    raw = TranscriptChunk(node_id="n1", text="hello", timestamp=1.0, is_final=True).model_dump_json()
    chunk = decode_transcript_chunk(raw)
    assert chunk is not None
    assert chunk.text == "hello"


def test_decode_transcript_chunk_non_final_returns_none():
    raw = TranscriptChunk(node_id="n1", text="partial", timestamp=1.0, is_final=False).model_dump_json()
    assert decode_transcript_chunk(raw) is None


def test_decode_transcript_chunk_empty_text_returns_none():
    raw = TranscriptChunk(node_id="n1", text="   ", timestamp=1.0, is_final=True).model_dump_json()
    assert decode_transcript_chunk(raw) is None


def test_decode_transcript_chunk_invalid_returns_none():
    assert decode_transcript_chunk("not json at all") is None
    assert decode_transcript_chunk('{"missing":"fields"}') is None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_transcripts.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'backend.transcripts'`.

- [ ] **Step 3: Implement** — create `backend/transcripts.py`:

```python
"""Transcript parsing and per-node recent-transcript buffers.

Keeps the testable transcript logic out of the agent's session closure:
  - parse_speaker: split a "[Speaker N] text" prefix produced by diarized STT.
  - NodeTranscripts: a bounded ring buffer of recent TranscriptEntry per node.
  - decode_transcript_chunk: validate an on-device TranscriptChunk JSON payload.
"""

import re
from collections import deque

from pydantic import ValidationError

from .models import TranscriptChunk, TranscriptEntry

_SPEAKER_RE = re.compile(r"^\[(?P<speaker>[^\]]+)\]\s*(?P<text>.*)$", re.DOTALL)


def parse_speaker(text: str) -> tuple[str | None, str]:
    """Split '[Speaker N] words' into (speaker_label, words).

    Returns (None, text) when there is no speaker prefix.
    """
    match = _SPEAKER_RE.match(text)
    if match:
        return match.group("speaker"), match.group("text")
    return None, text


class NodeTranscripts:
    """A bounded, oldest-first buffer of recent transcript entries for one node."""

    def __init__(self, maxlen: int = 20) -> None:
        self._entries: deque[TranscriptEntry] = deque(maxlen=maxlen)

    def add(self, text: str, ts: float) -> TranscriptEntry:
        """Parse a transcript line and append it; returns the stored entry."""
        speaker, clean = parse_speaker(text)
        entry = TranscriptEntry(speaker=speaker, text=clean, ts=ts)
        self._entries.append(entry)
        return entry

    def entries(self) -> list[TranscriptEntry]:
        """Return a copy of the current entries (oldest first)."""
        return list(self._entries)


def decode_transcript_chunk(raw: str) -> TranscriptChunk | None:
    """Validate a TranscriptChunk JSON string from an on-device node.

    Returns the chunk only when it is final and has non-empty text; returns
    None for invalid JSON, schema mismatch, non-final, or empty chunks.
    """
    try:
        chunk = TranscriptChunk.model_validate_json(raw)
    except ValidationError:
        return None
    if chunk.is_final and chunk.text.strip():
        return chunk
    return None
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_transcripts.py -q`
Expected: PASS (9 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/transcripts.py tests/test_transcripts.py
git commit -m "feat: add testable transcript parsing and buffer helpers"
```

---

## Task 5: Wire transcripts into the agent + harden the receiver (Milestones 2 & 3 backend)

**Files:**
- Modify: `backend/agent.py`

Verified by import check + full suite + manual run (the changed code lives in the session closure, which is integration-level). The pure logic it calls is already covered by Task 4.

- [ ] **Step 1: Update imports.** In `backend/agent.py`, replace the line:

```python
from .models import TranscriptChunk
```

with:

```python
from .transcripts import NodeTranscripts, decode_transcript_chunk
```

(`TranscriptChunk` is no longer referenced directly in this file.)

- [ ] **Step 2: Add a buffer-size constant.** Below the existing `MOSS_QUERY_TOP_K = 30` line, add:

```python
RECENT_TRANSCRIPTS_MAXLEN = 20
```

- [ ] **Step 3: Add a per-node transcript buffer.** Inside `phontology_session`, right after the line `moss_sessions: dict[str, object] = {}`, add:

```python
    # Recent transcript lines per node, for the dashboard detail view.
    node_transcripts: dict[str, NodeTranscripts] = {}
```

- [ ] **Step 4: Append to the buffer on ingest.** In `_ingest_transcript`, make the body:

```python
    async def _ingest_transcript(node_id: str, text: str) -> None:
        """Add a final transcript segment to the node's Moss index and recent buffer."""
        node_transcripts.setdefault(
            node_id, NodeTranscripts(RECENT_TRANSCRIPTS_MAXLEN)
        ).add(text, time.time())
        session = await _get_moss_session(node_id)
        doc_id = f"{node_id}:{time.time()}"
        await session.add_docs(  # type: ignore[attr-defined]
            [DocumentInfo(id=doc_id, text=text, metadata={"node_id": node_id})]
        )
```

- [ ] **Step 5: Attach recent transcripts to the published summary.** In `_summary_loop`, replace the line `summary = await summarize_node(node_id, context)` with:

```python
                summary = await summarize_node(node_id, context)
                recent = node_transcripts.get(node_id)
                if recent is not None:
                    summary = summary.model_copy(
                        update={"recent_transcripts": recent.entries()}
                    )
```

(Uses `model_copy` rather than mutating — the project requires immutable updates.)

- [ ] **Step 6: Harden the text-stream receiver.** Replace the inner `_read` coroutine in `_handle_transcript_stream` with:

```python
        async def _read() -> None:
            try:
                raw = await reader.read_all()  # type: ignore[attr-defined]
                chunk = decode_transcript_chunk(raw)
                if chunk is not None:
                    _spawn(_ingest_transcript(participant_identity, chunk.text.strip()))
            except Exception:
                logger.exception("Error reading transcript stream from %s", participant_identity)
```

- [ ] **Step 7: Verify imports + full suite + lint**

Run: `uv run python -c "import backend.agent" && uv run pytest -q && uv run ruff check .`
Expected: import OK; all tests PASS; ruff `All checks passed!` (confirms no unused `TranscriptChunk` import remains).

- [ ] **Step 8: Commit**

```bash
git add backend/agent.py
git commit -m "feat: buffer recent transcripts per node and fix text-stream receiver"
```

---

## Task 6: Transcript entries in the detail view (Milestone 2 frontend)

**Files:**
- Modify: `frontend/index.html`

DOM change verified visually.

- [ ] **Step 1: Add transcript CSS.** After the `.updated { ... }` rule in `<style>`, add:

```css
    .transcript-line { font-size: 0.8rem; color: #cbd5e1; padding: 0.25rem 0; border-bottom: 1px solid #1e293b; line-height: 1.4; }
    .transcript-speaker { color: #818cf8; font-weight: 600; margin-right: 0.35rem; }
```

- [ ] **Step 2: Add the panel section.** In the detail panel `.panel-body`, after the Participants `<div class="section">…</div>` block, add:

```html
      <div class="section">
        <h3>Recent transcript</h3>
        <div id="panelTranscript"></div>
      </div>
```

- [ ] **Step 3: Render entries.** At the end of `renderDetailPanel(nodeId)` (just before its closing `}`), add:

```javascript
    const transcriptEl = $('panelTranscript');
    transcriptEl.innerHTML = '';
    if (summary && summary.recent_transcripts && summary.recent_transcripts.length) {
      [...summary.recent_transcripts].reverse().forEach(entry => {
        const line = document.createElement('div');
        line.className = 'transcript-line';
        if (entry.speaker) {
          const sp = document.createElement('span');
          sp.className = 'transcript-speaker';
          sp.textContent = entry.speaker + ':';
          line.appendChild(sp);
        }
        line.appendChild(document.createTextNode(entry.text));
        transcriptEl.appendChild(line);
      });
    } else {
      transcriptEl.textContent = '—';
    }
```

(Builds DOM nodes with `textContent` — no `innerHTML` interpolation of STT text, so no XSS.)

- [ ] **Step 4: Verify visually.** With a live session that has audio flowing (see Task 11 demo), open the dashboard, click a node, and confirm the "Recent transcript" section lists recent speaker-labeled lines, newest first. Capture a screenshot via the Playwright MCP if available.

- [ ] **Step 5: Commit**

```bash
git add frontend/index.html
git commit -m "feat: show recent transcript entries in the node detail view"
```

---

## Task 7: On-device STT browser node (Milestone 3)

**Files:**
- Modify: `node_client/index.html`

Browser + microphone feature; verified manually in Chrome/Edge.

- [ ] **Step 1: Add a mode selector.** In the `#setup` block, immediately after the closing `</textarea>` for the token field and before the `<button id="connectBtn">`, add:

```html
    <label>Mode</label>
    <select id="mode" style="width:100%;background:#0f172a;border:1px solid #334155;border-radius:0.5rem;padding:0.625rem 0.75rem;color:#e2e8f0;font-size:0.9rem;margin-bottom:1rem;">
      <option value="audio">Stream audio (backend STT)</option>
      <option value="stt">On-device STT (send transcripts)</option>
    </select>
```

- [ ] **Step 2: Add module-level STT state.** In the `<script type="module">`, just after `let room = null;`, add:

```javascript
  let recognition = null;
  let sttActive = false;
```

- [ ] **Step 3: Add the on-device STT function.** Add this function above the `connectBtn` click listener:

```javascript
  function startOnDeviceSTT() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { log('Web Speech API not supported in this browser.', 'err'); return; }
    recognition = new SR();
    recognition.continuous = true;
    recognition.interimResults = false;
    recognition.lang = 'en-US';
    recognition.onresult = async (ev) => {
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const res = ev.results[i];
        if (!res.isFinal) continue;
        const text = res[0].transcript.trim();
        if (!text) continue;
        const chunk = {
          node_id: room.localParticipant.identity,
          text,
          timestamp: Date.now() / 1000,
          is_final: true,
        };
        try {
          await room.localParticipant.sendText(JSON.stringify(chunk), { topic: 'phontology.transcript' });
          log('Transcript sent: ' + text, 'ok');
        } catch (e) { log('sendText error: ' + e.message, 'err'); }
      }
    };
    recognition.onerror = (e) => log('STT error: ' + e.error, 'err');
    recognition.onend = () => { if (sttActive) recognition.start(); };
    sttActive = true;
    recognition.start();
    log('On-device STT started.', 'ok');
  }
```

- [ ] **Step 4: Branch on mode in the Connected handler.** In the `RoomEvent.Connected` handler, replace the existing microphone-publishing `try { ... } catch { ... }` block with:

```javascript
        const mode = $('mode').value;
        if (mode === 'stt') {
          setStatus('Connected — on-device STT', 'connected');
          startOnDeviceSTT();
        } else {
          try {
            const track = await createLocalAudioTrack({ echoCancellation: true, noiseSuppression: true });
            await room.localParticipant.publishTrack(track);
            log('Microphone published.', 'ok');
          } catch (e) {
            log('Mic error: ' + e.message, 'err');
          }
        }
```

- [ ] **Step 5: Stop STT on disconnect.** In the `RoomEvent.Disconnected` handler, add at the top of the callback body:

```javascript
        sttActive = false;
        if (recognition) { recognition.stop(); recognition = null; }
```

- [ ] **Step 6: Verify manually.** Start the API + agent (Task 11). Create a session, register a node, copy its token. Open `node_client/index.html` in Chrome, paste the LiveKit URL + token, choose **On-device STT**, connect, and speak. Expected: the log shows "Transcript sent: …"; the agent log shows the ingest; the dashboard detail view shows the lines (speaker shows as `—`/none for on-device). 

- [ ] **Step 7: Commit**

```bash
git add node_client/index.html
git commit -m "feat: add on-device STT mode to the browser node"
```

---

## Task 8: Headless node — registration & args (Milestone 4, part 1)

**Files:**
- Create: `node_client/__init__.py`
- Create: `node_client/headless.py` (registration/arg portion)
- Test: `tests/test_headless.py`

- [ ] **Step 1: Make `node_client` importable** — create `node_client/__init__.py` (empty):

```python
```

- [ ] **Step 2: Write the failing tests** — `tests/test_headless.py`:

```python
"""Tests for the headless node's registration logic."""

from unittest.mock import patch

from node_client.headless import (
    NodeRegistration,
    build_arg_parser,
    build_register_request,
    register_node,
)


def test_build_register_request():
    url, body = build_register_request("http://localhost:8000", "sess-1", "Pi 1", 0.25, 0.75)
    assert url == "http://localhost:8000/sessions/sess-1/nodes"
    assert body == {"name": "Pi 1", "location_x": 0.25, "location_y": 0.75}


def test_build_register_request_strips_trailing_slash():
    url, _ = build_register_request("http://localhost:8000/", "s", "n", 0.0, 0.0)
    assert url == "http://localhost:8000/sessions/s/nodes"


def test_register_node_parses_response():
    fake = {"node_id": "node-abcd1234", "token": "jwt-token", "livekit_url": "wss://x.livekit.cloud"}
    with patch("node_client.headless._post_json", return_value=fake):
        reg = register_node("http://localhost:8000", "sess-1", "Pi 1", 0.5, 0.5)
    assert isinstance(reg, NodeRegistration)
    assert reg.node_id == "node-abcd1234"
    assert reg.token == "jwt-token"
    assert reg.livekit_url == "wss://x.livekit.cloud"


def test_arg_parser_parses_required_args():
    args = build_arg_parser().parse_args([
        "--api-url", "http://localhost:8000",
        "--session-id", "sess-1",
        "--name", "Pi 1",
        "--x", "0.3", "--y", "0.4",
    ])
    assert args.api_url == "http://localhost:8000"
    assert args.session_id == "sess-1"
    assert args.name == "Pi 1"
    assert args.x == 0.3
    assert args.y == 0.4
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `uv run pytest tests/test_headless.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'node_client.headless'`.

- [ ] **Step 4: Implement the registration portion** — create `node_client/headless.py`:

```python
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
import json
import urllib.request
from dataclasses import dataclass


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
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def register_node(
    api_url: str, session_id: str, name: str, x: float, y: float
) -> NodeRegistration:
    """Register this node with the API and return its credentials."""
    url, body = build_register_request(api_url, session_id, name, x, y)
    resp = _post_json(url, body)
    return NodeRegistration(
        node_id=resp["node_id"],
        token=resp["token"],
        livekit_url=resp["livekit_url"],
    )
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/test_headless.py -q`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add node_client/__init__.py node_client/headless.py tests/test_headless.py
git commit -m "feat: headless node API registration and CLI parsing"
```

---

## Task 9: Headless node — mic capture & publish (Milestone 4, part 2)

**Files:**
- Modify: `node_client/headless.py`

The asyncio + sounddevice + rtc loop is verified by a live run (needs a microphone), not a unit test.

- [ ] **Step 1: Add the audio imports and constants.** At the top of `node_client/headless.py`, add after the existing imports:

```python
import asyncio

import sounddevice as sd
from livekit import rtc

SAMPLE_RATE = 48000
NUM_CHANNELS = 1
FRAME_SAMPLES = 480  # 10 ms @ 48 kHz (WebRTC-standard chunk)
```

- [ ] **Step 2: Add the `run` coroutine and `main`.** Append to `node_client/headless.py`:

```python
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
            chunk = indata[start:start + FRAME_SAMPLES]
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
```

- [ ] **Step 3: Verify it still imports and lints, and existing tests still pass**

Run: `uv run python -c "import node_client.headless" && uv run pytest tests/test_headless.py -q && uv run ruff check node_client/headless.py`
Expected: import OK; 4 tests PASS; ruff clean.

- [ ] **Step 4: Live verification (manual, needs a mic).** With the API + agent running and a session created:
```bash
uv run python node_client/headless.py --api-url http://localhost:8000 \
  --session-id <SID> --name "Headless Mac" --x 0.6 --y 0.6
```
Expected: prints "streaming mic…"; the agent log shows "Node joined" + STT for that node; the dashboard shows a bubble/transcript for it. (`note:` `pi_zero`/Linux needs `sudo apt-get install libportaudio2` for sounddevice.)

- [ ] **Step 5: Commit**

```bash
git add node_client/headless.py
git commit -m "feat: headless node mic capture and LiveKit audio publish"
```

---

## Task 10: Mobile-responsive dashboard (Milestone 5)

**Files:**
- Modify: `frontend/index.html`

CSS change verified at a mobile viewport width.

- [ ] **Step 1: Add the breakpoint.** At the end of the `<style>` block (just before `</style>`), add:

```css
    @media (max-width: 768px) {
      header { padding: 0.6rem 1rem; }
      header h1 { font-size: 1.05rem; }
      .main { flex-direction: column; }
      .detail-panel { width: 100%; border-left: none; border-top: 1px solid #334155;
        position: fixed; left: 0; right: 0; bottom: 0; max-height: 65vh;
        border-radius: 1rem 1rem 0 0; box-shadow: 0 -8px 24px rgba(0,0,0,0.5); }
    }
```

- [ ] **Step 2: Verify at mobile width.** Using the Playwright MCP: `browser_resize` to 390×844, `browser_navigate` to the dashboard, connect, open a node, `browser_take_screenshot`. Expected: floor plan spans full width; the detail panel appears as a bottom sheet, not a clipped side panel. (Or check manually with browser devtools device emulation.)

- [ ] **Step 3: Commit**

```bash
git add frontend/index.html
git commit -m "feat: make the dashboard responsive on mobile"
```

---

## Task 11: Final verification & docs

**Files:**
- Modify: `SETUP.md`, `PROJECT.md`

- [ ] **Step 1: Full test suite + lint**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check .`
Expected: all tests PASS (Task 1: 9 model tests; Task 2: 4 API tests; Task 4: 9 transcript tests; Task 8: 4 headless tests; + the 3 pre-existing synthesizer tests). `ruff check` clean. For `ruff format --check`, only the two pre-existing files (`backend/agent.py`, `tests/test_models.py`) may report — run `uv run ruff format backend/agent.py tests/test_models.py` to normalize the files this plan touched, then re-check.

- [ ] **Step 2: End-to-end demo smoke test.** Start API + agent + frontend server. Create a session with a `floorplan_url`; register two nodes. Connect: (a) a browser audio node, (b) a browser on-device-STT node, (c) the headless node. Confirm on the dashboard: floor-plan image renders; bubbles update; detail view shows topics, participants, and recent transcript; layout works at mobile width. Capture screenshots via the Playwright MCP as evidence.

- [ ] **Step 3: Update `SETUP.md`.** In the "Creating a Session (Demo Flow)" section, change the create-session example to include a floor plan and document the node options. Replace the step-1 curl block with:

```bash
# 1. Create a session (floorplan_url is optional)
curl -X POST http://localhost:8000/sessions \
  -H "Content-Type: application/json" \
  -d '{"name": "Demo Night", "floorplan_url": "https://example.com/floor.png"}' | jq
```

And add, after the "Node client" line near the top of the running-services section:

```markdown
**Node options:**
- **Browser node** — open `node_client/index.html`; choose *Stream audio* (backend STT) or *On-device STT* (sends transcripts via the Web Speech API).
- **Headless node (Linux/Raspberry Pi / Mac)** — streams the mic, defers STT to the backend:
  ```bash
  uv run python node_client/headless.py --api-url http://localhost:8000 \
    --session-id <session-id> --name "Pi 1" --x 0.5 --y 0.5
  ```
  On Debian/Raspberry Pi OS, install PortAudio first: `sudo apt-get install -y libportaudio2`.
```

- [ ] **Step 4: Update `PROJECT.md`.** Under the Components section, mark the previously-missing capabilities as implemented: floor-plan image on session creation, recent transcript entries in the detail view, on-device-STT browser node, and the Linux-compatible headless node. Add one line noting the floor plan is supplied as a URL at session creation.

- [ ] **Step 5: Commit**

```bash
git add SETUP.md PROJECT.md
git commit -m "docs: document floor-plan, on-device STT, and headless node"
```

- [ ] **Step 6: Finish the branch.** Use the superpowers:finishing-a-development-branch skill to decide merge/PR/cleanup. Do not push or open a PR without the user's go-ahead (project rule).

---

## Self-Review

**Spec coverage** (against `docs/superpowers/specs/2026-06-06-close-spec-gaps-design.md`):
- Shared model changes → Task 1. ✓
- M1 floor-plan (backend + frontend) → Tasks 2, 3. ✓
- M2 transcript entries (helpers + agent wiring + frontend) → Tasks 4, 5, 6. ✓
- M3 on-device STT (browser node + backend hardening) → Tasks 7, 5 (step 6). ✓
- M4 headless node (registration + audio) → Tasks 8, 9. ✓
- M5 mobile responsive → Task 10. ✓
- Testing ≥80%, ruff clean, docs, end-to-end → Task 11. ✓

**Placeholder scan:** No TBD/TODO; every code step contains complete code; every command has an expected result. Manual-verification steps (frontend/audio) are explicitly labelled as such with concrete check criteria.

**Type/name consistency:** `floorplan_url` (model/request/response/frontend), `recent_transcripts: list[TranscriptEntry]` (model/agent/frontend `summary.recent_transcripts`), `TranscriptEntry{speaker,text,ts}` (model/helpers/frontend), `NodeTranscripts.add/entries`, `decode_transcript_chunk`, `NodeRegistration{node_id,token,livekit_url}` (matches the API's `RegisterNodeResponse`), `build_register_request/register_node/_post_json/build_arg_parser` — all consistent across the tasks that define and use them. The `phontology.transcript` topic matches between the browser sender (Task 7) and the agent receiver (existing `TRANSCRIPT_TOPIC`). The agent's removed `TranscriptChunk` import (Task 5 step 1) is verified unused by the ruff check in Task 5 step 7.
