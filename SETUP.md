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

**Node client:** Serve it on its own port so it can be opened from any device:
```bash
uv run python -m http.server 3001 --directory node_client
# Open http://localhost:3001
```

## 8. Creating a Session (Demo Flow)

```bash
# 1. Create a session
curl -X POST http://localhost:8000/sessions \
  -H "Content-Type: application/json" \
  -d '{"name": "Demo Night"}' | jq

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

## 9. Node Lifecycle & Presence

- **Presence**: Nodes appear on the dashboard map as soon as they are registered, but remain **dimmed (Offline)** until the client actually connects. Once streaming, they flip to **Online (bright/pulsing)**. Disconnecting the client flips the node back to Offline.
- **Deregistration**: You can completely remove a node from a session by clicking it in the Dashboard and selecting **"Remove node"**. This calls the `DELETE /sessions/{id}/nodes/{node_id}` endpoint, which clears the config and forcefully disconnects the participant if still online.
- **Add node + QR join**: The dashboard's **"+ Add Node"** button registers a node and shows a **QR code**. The QR encodes a deep link (`<node-client-url>#url=<livekit>&token=<jwt>&name=<name>`); scanning it on a device opens the node client pre-filled — tap **Join** to start streaming. Set the **Node Client URL** field on the dashboard's connect screen to wherever the node client is reachable by the device (e.g. the ngrok URL below). Credentials ride in the URL hash, so they never hit a server log.
- **Drag to reposition**: Drag a node's circle on the floor plan to move it; a plain click still opens the detail panel. Positions persist via `PATCH /sessions/{id}/nodes/{node_id}`.
- **Word Cloud view**: The header's **Floor Plan / Word Cloud** toggle switches to a live word cloud built from the last ~90s of transcript across all online nodes (sliding window, refreshes on new speech and on a timer). Click a word to see which active nodes are discussing it; click a node there to jump to its detail panel. Aggregation logic lives in `frontend/wordcloud.js` (unit-tested); rendering uses `wordcloud2.js` via CDN.

## 10. Multi-device demos over HTTPS (ngrok)

`getUserMedia` (mic) requires a **secure context**: `http://localhost` works, but a phone hitting a LAN IP over plain HTTP does **not**. To run nodes on physically separate devices, expose the services over HTTPS. ngrok free allows 3 simultaneous endpoints via one agent:

```bash
# ngrok.yml (project-local, gitignored) defines tunnels for ports 8000/3000/3001
ngrok start --all --config "$env:USERPROFILE\AppData\Local\ngrok\ngrok.yml" --config .\ngrok.yml
# Public URLs are listed at http://localhost:4040
```

Set the dashboard's **Node Client URL** to the node tunnel's HTTPS URL. Free ngrok URLs rotate on restart, so update the field after restarting tunnels. The scanning device only needs the node client page + LiveKit Cloud (both HTTPS) — not the API.

## 11. Headless End-to-End Smoke Test

You can exercise the entire pipeline (audio → STT → Moss → OpenAI → dashboard) with no browser, using the headless tools in `tools/`. This is the fastest way to confirm all four integrations and your credentials are working.

```bash
# Prereqs: API server + agent worker running (steps 7), and a speech WAV.
# Download a public sample once:
curl -sSL -o fixtures/speech.wav \
  https://www.voiptroubleshooter.com/open_speech/american/OSR_us_000_0010_8k.wav

# 1. Create a session
SID=$(curl -s -X POST http://localhost:8000/sessions \
  -H "Content-Type: application/json" -d '{"name":"Smoke Test"}' \
  | python -c "import sys,json;print(json.load(sys.stdin)['session_id'])")

# 2. Observe summaries (dashboard stand-in) — listens 60s, exits non-zero if none arrive
uv run python -m tools.observe_summaries --api-url http://localhost:8000 --session-id "$SID" --duration 60 &

# 3. Start a headless node that publishes the speech file as live audio
uv run python -m tools.node_headless --api-url http://localhost:8000 --session-id "$SID" \
  --name "Table A" --x 0.3 --y 0.4 --audio fixtures/speech.wav
```

Within ~10s the observer prints evolving one-line summaries, topics, and per-speaker breakdowns. The `node_headless` tool is also the **Linux-compatible headless node** (e.g. for a Raspberry Pi) — point `--audio` at any 16-bit PCM WAV, or adapt it to read from a live microphone via `sounddevice`.

## 12. Running Tests

```bash
uv run pytest                       # Python: backend, API, agent, synthesizer
node --test tests/*.mjs             # JS: word-cloud aggregation helpers (Node 18+, no deps)
```

## 13. Linting

```bash
uv run ruff check .
uv run ruff format --check .
```
