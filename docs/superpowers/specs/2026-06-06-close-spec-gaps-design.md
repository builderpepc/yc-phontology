# Design: Close the 5 PROJECT.md spec gaps

- **Date:** 2026-06-06
- **Branch:** `worktree-feature+spec-gaps`
- **Status:** Approved (design), pending spec review

## Context

The Phontology backend pipeline works end-to-end today: a node streams audio →
the agent runs STT (LiveKit Inference, Deepgram nova-3 + diarization) → transcripts
are ingested into Moss per node → an LLM summary is published every ~5s on
`phontology.summary` → the dashboard renders a one-line bubble per node.

An assessment against `PROJECT.md` found five features described in the spec that
are not implemented. This design covers all five as independent, additive
milestones. Nothing here changes the existing working pipeline.

## Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Floor-plan input/storage | **Image URL** (`floorplan_url` on session) | Backend is storage-less (in-memory dict); a URL needs no upload endpoint, disk, or static serving. |
| On-device STT engine | **Web Speech API** | Zero deps, real-time, trivial code; exercises the transcript-chunk path for a demo. |
| Transcript delivery to dashboard | **Piggyback on the 5s `NodeSummary`** (per-node ring buffer) | No new topic/plumbing; bounded payload. Cadence: updates every ~5s with the summary (acceptable for "recent transcript entries"). |
| Headless node STT | **Streams audio, defers STT to backend** | Correct for low-power devices (Raspberry Pi); reuses the existing backend STT path. |
| New dependencies | **None** | `sounddevice`, `livekit` (rtc), and `requests` are already installed. |

## Non-goals (YAGNI)

- No image upload or persistence — URL only.
- No drag-to-place node UI — node coordinates continue to be set via the
  `POST /sessions/{id}/nodes` API (`location_x`, `location_y`).
- No database — the in-memory session store stays.
- No on-device STT on the headless node — audio streaming only.
- No authentication/authorization changes.

## Shared data-model changes (`backend/models.py`)

- `Session`: add `floorplan_url: str | None = None`.
- New model `TranscriptEntry`: `{ speaker: str | None, text: str, ts: float }`.
- `NodeSummary`: add `recent_transcripts: list[TranscriptEntry] = []`.

These are backward-compatible (new optional fields with defaults).

## Milestone 1 — Floor-plan config (URL)

**Backend (`backend/api.py`)**
- `CreateSessionRequest`: add optional `floorplan_url: str | None = None`.
- `CreateSessionResponse`: include `floorplan_url`.
- Store `floorplan_url` on the `Session`; it is already returned by `GET /sessions/{id}`.

**Frontend (`frontend/index.html`)**
- After fetching the session, if `floorplan_url` is set, render it as an `<img>`
  layer behind the node markers (markers keep their existing percentage-based
  overlay positioning). Fall back to the current dotted grid when absent.

**Tests**
- Model: `Session.floorplan_url` defaults to `None`.
- Endpoint: `POST /sessions` with and without `floorplan_url`; value persists and
  is returned by `GET /sessions/{id}`.

## Milestone 2 — Transcript entries in detail view

**Backend (`backend/agent.py`)**
- Maintain a per-node `collections.deque(maxlen=20)` of `TranscriptEntry`.
- Append an entry in `_ingest_transcript` so **both** input paths are covered:
  the audio-STT path (speaker label parsed from the `[Speaker N] text` prefix the
  agent already produces) and the on-device transcript-chunk path.
- When publishing in `_summary_loop`, set `NodeSummary.recent_transcripts` to the
  current deque contents (newest last).

**Backend (`backend/models.py`)** — `NodeSummary.recent_transcripts` (see shared changes).
`summarize_node` in `backend/synthesizer.py` is unchanged; the agent attaches
`recent_transcripts` to the `NodeSummary` it publishes.

**Frontend (`frontend/index.html`)**
- Add a "Recent transcript" section to the detail panel, rendering entries newest
  first with their speaker label.

**Tests**
- Deque is bounded to 20 and preserves order.
- A published `NodeSummary` includes the expected `recent_transcripts`.
- `summarize_node` output is unaffected by the new field.

## Milestone 3 — On-device STT browser node

**Frontend (`node_client/index.html`)**
- Add a mode toggle: **Stream audio** (current behavior) vs **On-device STT**.
- In On-device STT mode: use the Web Speech API
  (`window.SpeechRecognition || window.webkitSpeechRecognition`). On each final
  result, send a `TranscriptChunk`-shaped JSON
  (`{ node_id, text, timestamp, is_final }`) over the LiveKit text stream on topic
  `phontology.transcript`. No audio track is published in this mode.

**Backend hardening (`backend/agent.py`) — targeted fix**
- `_handle_transcript_stream` currently parses *each incremental chunk* of the
  text stream as a complete JSON document, which is fragile. Change it to read the
  full text of the stream, then parse once into a `TranscriptChunk`. This path has
  never been exercised; this milestone is the first thing to send on it.

**Verification before coding**
- Confirm the exact livekit-client v2 text-stream send API (`sendText` with
  `{ topic }`) and the Python `register_text_stream_handler` reader semantics
  against current LiveKit docs.

**Tests**
- Backend unit test: feed a `TranscriptChunk` JSON through the parse/ingest logic
  and assert it lands in the node's deque/Moss-ingest call (Moss mocked).
- Browser STT itself: manual verification (a real browser + microphone).

## Milestone 4 — Linux headless node

**New file `node_client/headless.py`** — Python CLI.
- Arguments: `--api-url`, `--session-id`, `--name`, `--x`, `--y`.
- Self-register: `POST /sessions/{session_id}/nodes` via `requests` to obtain a
  node token and the LiveKit URL.
- Connect to the room with the `livekit` rtc SDK; capture the default microphone
  with `sounddevice`; publish the captured audio as an audio track (STT deferred
  to the backend agent).
- Run: `uv run python node_client/headless.py --api-url ... --session-id ... --name ... --x 0.5 --y 0.5`.

**Verification before coding**
- Confirm the livekit rtc Python pattern for publishing a mic track from raw
  frames (`rtc.AudioSource` → `LocalAudioTrack` → `publish_track`) against current docs.

**Tests**
- Argument parsing produces the expected config.
- Registration request is built/sent correctly (HTTP mocked); token + URL are
  threaded into the connect call.
- Live audio capture/publish: manual.

## Milestone 5 — Mobile-responsive dashboard

**Frontend (`frontend/index.html`)**
- Add a `@media (max-width: 768px)` breakpoint:
  - Floor plan takes full width.
  - The fixed 320px detail panel becomes a full-width bottom sheet / overlay.
  - Header compacts (smaller title, status pill wraps if needed).
- The setup overlay is already centered and responsive.

**Tests**
- Visual/manual verification at desktop and mobile widths (optional Playwright snapshot).

## Testing & verification strategy

- Unit tests per milestone with `pytest`; keep overall coverage ≥80%.
- `uv run ruff check .` and `uv run ruff format --check .` clean.
- Final end-to-end manual demo: create a session with a `floorplan_url`, register
  nodes, connect a browser audio node, a browser on-device-STT node, and the
  headless node; confirm bubbles, the floor-plan background, recent-transcript
  entries in the detail view, and the mobile layout.

## Implementation note (for the plan phase)

- Milestones **1, 2, and 5 all edit `frontend/index.html`** → single writer, done
  in sequence to avoid conflicts.
- Milestone **3 (`node_client/index.html`)**, milestone **4 (new file)**, and the
  backend portions of **1–2** (`api.py`, `models.py`, `agent.py`) are largely
  independent and can be parallelized with file-ownership isolation when the build
  is workflow-driven.
- `frontend/index.html` is ~285 lines today; after milestones 1, 2, 5 it should
  stay under ~450. If it crosses the project's 500-line operational cap, extract
  the inline `<script>` into a separate JS file as part of the work.
