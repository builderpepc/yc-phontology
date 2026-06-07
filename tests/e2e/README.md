# E2E tests (Playwright)

Browser end-to-end tests for the dashboard and node client. They drive real
Chromium against the static `frontend/` and `node_client/` pages and stub only
what a headless CI box cannot provide — the `livekit-client` CDN import and the
browser Web Speech API — so they are deterministic and need **no LiveKit/OpenAI
credentials or microphone**.

## Run

```bash
uv run playwright install chromium   # one-time
RUN_E2E=1 uv run pytest tests/e2e
```

They are **skipped by default** (`uv run pytest` collects 0 e2e tests) so the
unit suite stays fast. The gate is `RUN_E2E=1` (see `conftest.py`).

## Coverage

`test_dashboard_e2e.py`:
- **`test_browser_on_device_stt`** — selects On-device STT mode, fires a final
  speech result, asserts the node sends a `TranscriptChunk` (`{node_id, text,
  timestamp, is_final}`) on the `phontology.transcript` topic.
- **`test_dashboard_visual_and_transcript`** — injects a `NodeSummary` through
  the real summary handler and asserts: floor-plan `<img>` renders, summary
  bubble updates, detail panel shows summary + 3 topics + 2 participants + 3
  newest-first transcript lines, and the mobile (`≤768px`) detail panel becomes a
  fixed bottom sheet. Zero console errors.

Screenshots are written to the test's `tmp_path` (not committed).

## Not covered here (needs real hardware/credentials)

The **headless node's PortAudio mic capture** can't run on a box with no audio
input device. To verify the headless audio pipeline against a live room
(register → connect → publish track → agent subscribes → STT), run the manual
check with real LiveKit credentials in `.env`:

```bash
# terminal 1
uv run uvicorn backend.api:app --port 8000
# terminal 2
uv run python -m backend.agent start
# terminal 3 — create a session, then run the node with a real mic
SID=$(curl -s -X POST localhost:8000/sessions -H 'content-type: application/json' \
  -d '{"name":"e2e"}' | jq -r .session_id)
uv run python node_client/headless.py --api-url http://localhost:8000 \
  --session-id "$SID" --name "Mic Node" --x 0.5 --y 0.5
# expect the agent log to show: "Node joined" then "Starting STT for node ..."
```
