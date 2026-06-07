# Phontology — Setup Guide

## Prerequisites

| Tool | Install |
|------|---------|
| Python 3.12+ | https://python.org |
| uv | https://docs.astral.sh/uv/getting-started/installation/ |
| Node.js 18+ | https://nodejs.org (needed for Moss MCP server) |
| LiveKit CLI | `winget install LiveKit.LiveKitCLI` (Windows) / `curl -sSL https://get.livekit.io/cli \| bash` (Linux/Mac) |

## 1. Clone & Install

```bash
git clone <repo-url>
cd yc-phontology
uv sync --all-groups
```

## 2. Environment Variables

```bash
cp .env.example .env
```

Edit `.env` and fill in all values (see sections below for where to get each).

## 3. LiveKit Cloud

1. Sign up at https://cloud.livekit.io and create a project.
2. Go to **Settings → Keys** and copy `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`.
3. Authenticate the CLI:
   ```bash
   lk cloud auth
   ```

**Agent dispatch:** The agent is dispatched automatically when a participant joins a room (default ROOM server type). No manual dispatch needed for development.

## 4. Moss

1. Sign up at https://moss.dev and create a project.
2. Copy your `MOSS_PROJECT_ID` and `MOSS_PROJECT_KEY` from the project settings.
3. Update `.mcp.json` with your credentials so the Moss MCP server works in Claude Code:
   ```json
   "env": {
     "MOSS_PROJECT_ID": "your-actual-id",
     "MOSS_PROJECT_KEY": "your-actual-key"
   }
   ```

## 5. OpenAI

1. Get an API key from https://platform.openai.com/api-keys.
2. Set `OPENAI_API_KEY` in `.env.local`.
3. Check https://platform.openai.com/docs/models for current available models and set `OPENAI_MODEL` if you want to override the default.

## 6. STT — LiveKit Inference

STT is handled entirely through **LiveKit Inference** using Deepgram Nova-3 with speaker diarization. No separate Deepgram account or API key is required — usage is billed through your LiveKit Cloud account.

Diarization labels every transcript segment with a `speaker_id` (e.g. `[Speaker 0]`, `[Speaker 1]`), which the summarizer uses to produce accurate per-participant breakdowns in the dashboard detail view.

To check current model availability and pricing, see the [LiveKit Inference STT docs](https://docs.livekit.io/agents/models/stt/) and [pricing page](https://livekit.com/pricing/inference#stt).

## 7. Running the Services

Open three terminals from the project root:

**Terminal 1 — API server:**
```bash
uv run uvicorn backend.api:app --reload
# Runs on http://localhost:8000
```

**Terminal 2 — Agent worker:**
```bash
uv run python -m backend.agent start
```

**Terminal 3 — Frontend (simple file server):**
```bash
# Python built-in server works fine for demo
uv run python -m http.server 3000 --directory frontend
# Open http://localhost:3000
```

**Node options:**
- **Browser node** — open `node_client/index.html` in a browser (or serve it on another port). Pick a **Mode**: *Stream audio* (backend STT) or *On-device STT* (sends transcript chunks via the Web Speech API; Chrome/Edge).
- **Headless node (Linux / Raspberry Pi / Mac)** — streams the mic and defers STT to the backend; self-registers via the API:
  ```bash
  uv run python node_client/headless.py --api-url http://localhost:8000 \
    --session-id <session-id> --name "Pi 1" --x 0.5 --y 0.5
  ```
  On Debian / Raspberry Pi OS, install PortAudio first: `sudo apt-get install -y libportaudio2`.

## 8. Creating a Session (Demo Flow)

```bash
# 1. Create a session (floorplan_url is optional; must be an http(s) URL)
curl -X POST http://localhost:8000/sessions \
  -H "Content-Type: application/json" \
  -d '{"name": "Demo Night", "floorplan_url": "https://example.com/floor.png"}' | jq

# 2. Register a node (copy session_id from step 1)
curl -X POST http://localhost:8000/sessions/<session_id>/nodes \
  -H "Content-Type: application/json" \
  -d '{"name": "Table A", "location_x": 0.3, "location_y": 0.4}' | jq
# Copy the token and livekit_url

# 3. Get a frontend token
curl http://localhost:8000/sessions/<session_id>/frontend-token | jq
```

- Paste the node token + LiveKit URL into the **Node Client** browser tab.
- Paste the frontend token + room_name + LiveKit URL into the **Dashboard** browser tab.

## 9. Running Tests

```bash
uv run pytest
```

**Browser E2E (Playwright)** — opt-in, no credentials needed (see `tests/e2e/README.md`):

```bash
uv run playwright install chromium   # one-time
RUN_E2E=1 uv run pytest tests/e2e
```

## 10. Linting

```bash
uv run ruff check .
uv run ruff format --check .
```
