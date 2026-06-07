# Phontology

We are building Phontology, a platform enabling companies who host in-person events to have a real-time understanding of conversations that are happening around the venue. 

### Example business use cases

* An AI infrastructure startup that is sponsoring a hackathon gets live feedback about their product as developers are discovering or onboarding to them  
* A VC firm hosting a networking night knows exactly what conversations are happening at which tables, enabling them to source interesting founders and ventures  
* The security team at a big event knows if a concerning conversation is happening somewhere within the venue

## Components

* There can be a variable number of **nodes** per **session** \- devices with microphones that capture conversations, stationed around the venue/building.  
  * Location will have to be configured manually per node, as GPS or other systems will be unavailable or unreliable for pose estimation within a single building.  
  * Nodes which support it (computers, mobile phones) can do **on-device STT**, while other nodes can be configured to defer STT to the backend/cloud.  
  * As such, some nodes will stream **live audio**, while other nodes will stream **transcript chunks**.  
  * The nodes ideally should use a simple web app to handle the audio streaming, as it will work cross platform. We should also make a Linux-compatible headless version.  
    * For demo purposes, possible nodes will include Windows laptops, MacBooks, Android/iOS cell phones, Chromebooks, and Raspberry Pi’s.  
* The backend will **synthesize** all of the data being streamed from the nodes in real time for each session, and serves the data needed for the frontend.  
  * **Moss** will be used for **real-time search and retrieval** which the LLM summarization processes will use. Moss can ingest context and perform retrieval operations with extremely low latency.  
* The **frontend** will provide a **live dashboard** for event organizers.  
  * Included in the frontend will be a **floor plan heatmap**. The floor plan will have to be configured on session creation. It will display a UI showing where the conversations happen in real time. Circles on the map will represent each node, and a speech bubble will appear at each circle showing a **one-line summary** of the current conversation happening there as of the latest data.  
  * If the user clicks on a node/speech bubble, they can see a **detailed view** of that node, including recent transcript entries, and a structured overview of the context. This will include a list of specific topics, and a breakdown of the participants in the conversation.  
  * The frontend will be **mobile-responsive**, supporting both desktop and mobile. 

## Implementation Status

Verified end-to-end (audio → STT → Moss → OpenAI → dashboard) on 2026-06-06. See `SETUP.md` for how to run and smoke-test.

* **Built & verified:** FastAPI backend (`backend/api.py`) with session/node/token management and automatic agent dispatch; LiveKit agent worker (`backend/agent.py`) doing STT via **LiveKit Inference (Deepgram Nova-3) with speaker diarization**, Moss ingestion, and OpenAI summarization; browser node client and dashboard; headless audio node (`tools/node_headless.py`, also the Linux/Pi node) and a headless summary observer (`tools/observe_summaries.py`).
* **Conversation tracking over time (hybrid):** the agent keeps per-node `NodeState` (`backend/agent.py`) and evolves a **rolling cumulative summary** incrementally each interval (`synthesizer.update_summary`) from the previous summary + only the new lines — so the one-liner reflects the whole conversation, not an arbitrary recent window. The detail view also shows a **recent verbatim transcript window** and **Moss-powered "relevant moments"** (the agent queries its per-node Moss index by current topics, since the index is process-local to the agent). Summaries carry `recent_transcript` and `relevant_moments` in the existing `phontology.summary` payload.
* **Node onboarding & layout (QR + drag):** the dashboard can **add a node** and show a **QR code** that encodes a node-client deep link (`#url&token&name` in the hash) so a device can scan and join with one tap; the node client (`node_client/index.html`) parses that hash and auto-fills. Nodes can be **dragged to reposition** them on the floor plan, persisted via `PATCH /sessions/{id}/nodes/{node_id}`. Multi-device demos run over **HTTPS via ngrok** (mic needs a secure context — see `SETUP.md` §10).
* **Word cloud view:** the dashboard has a second view (header toggle) showing a **live word cloud** built from the last ~90s of transcript across all online nodes; clicking a word reveals which active nodes are discussing it (and links to their detail). Aggregation is a pure, unit-tested module (`frontend/wordcloud.js`); rendering uses `wordcloud2.js` (CDN). See `SETUP.md` §9.
* **Topic quality:** the summarizer consolidates topics into 3–6 high-level themes (prompt) with a hard de-dupe + `MAX_TOPICS` cap (`synthesizer.py`) so the per-node list can't balloon.
* **Agent availability:** the worker runs with `load_threshold=inf` so a single worker on a busy demo box always accepts dispatch instead of flapping to "unavailable".
* **Not yet built:** on-device STT path *sender* (the agent already receives transcript chunks on `phontology.transcript`, but no node emits them yet); configurable/uploadable floor plan (currently a fixed grid with manually-placed node coordinates); dashboard mobile-responsiveness; session persistence (in-memory only); LiveKit room deletion / `_sessions` pruning on session end.
* **Known scaling lever:** the per-node Moss session index grows one doc per segment for the session lifetime (fine for event duration; never `push_index`'d so it's process-local and leaves no cloud state). For very long sessions, add a TTL/eviction via `delete_docs`.

## Documentation

* LiveKit  
  * [Documentation](https://docs.livekit.io)  
  * [CLI Documentation](https://docs.livekit.io/intro/basics/cli/)  
  * LiveKit open source repo: [https://github.com/livekit/livekit](https://github.com/livekit/livekit)  
  * [Resources for this hackathon](https://www.livekit.info/conversational-ai-hackathon)  
  * A skill should already be setup in this project for coding agents (e.g. Claude Code) to use  
  * Use case (AI-generated summary from docs)  
    * Each node can join a room as a participant and publish live microphone audio as an audio track, including from backend processes if needed, as described in [Camera & microphone](https://docs.livekit.io/transport/media/publish/). Nodes that perform on-device STT can stream transcript chunks instead using realtime text streams, covered in [Sending text](https://docs.livekit.io/transport/data/text-streams/).  
    * Your backend can also join the same room as a server-side participant to subscribe to audio and text streams, synthesize them, and push structured results back to the frontend via additional text streams or participant metadata. Rooms cleanly model your “session,” and participants map naturally to venue nodes, as outlined in [Participant management](https://docs.livekit.io/intro/basics/rooms-participants-tracks/participants/).  
    * LiveKit can handle STT for nodes that stream raw audio.  
    * Using the Agents framework, you attach an STT model (via LiveKit Inference or a provider plugin) to a backend agent that subscribes to each node’s audio track and transcribes it in realtime, as described in [STT overview](https://docs.livekit.io/agents/models/stt/). The standalone streaming example on that page shows how to push audio frames from a track into an STT stream and receive interim and final transcripts.  
  * Realtime Python SDK (RTC): [https://docs.livekit.io/reference/python/livekit/rtc/index.html](https://docs.livekit.io/reference/python/livekit/rtc/index.html)  
  * Server API (Python): [https://docs.livekit.io/reference/python/livekit/api/](https://docs.livekit.io/reference/python/livekit/api/)  
  * Agents SDK (Python): [https://docs.livekit.io/reference/python/livekit/agents/](https://docs.livekit.io/reference/python/livekit/agents/)  
  * Realtime Python SDK (RTC): [https://github.com/livekit/python-sdks](https://github.com/livekit/python-sdks)  
  * Server API SDK (Python): [https://github.com/livekit/python-sdks](https://github.com/livekit/python-sdks)  
     (the same repo contains both `livekit-rtc` and `livekit-api` packages)  
  * Agents SDK (Python): [https://github.com/livekit/agents](https://github.com/livekit/agents)  
* Moss  
  * [Documentation](https://docs.moss.dev/docs) and [repo](https://github.com/usemoss/moss)  
    * Overview & API reference: [/docs/reference/python/api](https://docs.moss.dev/docs/reference/python/api)  
    * Sessions: [/docs/reference/python/sessions](https://docs.moss.dev/docs/reference/python/sessions)  
  * Example project using **LiveKit and Moss together**: [https://github.com/livekit-examples/moss-hacker-starter](https://github.com/livekit-examples/moss-hacker-starter)  
  * Documentation index for **coding agents** (Claude Code should read this): [https://docs.moss.dev/llms.txt](https://docs.moss.dev/llms.txt)  
  * An MCP server is configured in the project for coding agents to interact with Moss and its docs  
  * Use case (AI-generated summary from docs)  
    * Based on the documentation, here's how Moss fits into Phontology's backend:  
    * Moss handles the real-time search and retrieval layer your spec describes. As transcript chunks stream in from nodes, your backend can ingest them into a Moss session using addDocs — which indexes documents locally with sub-10ms query latency and no cloud round-trip. The LLM summarization processes can then query Moss to retrieve the most relevant recent context per node to generate one-line summaries and structured overviews.  
    * Key fit:  
      * Session-based local indexing for live, per-session transcript ingestion  
      * Hybrid search (semantic \+ keyword) to surface relevant conversation context  
      * Instant index updates as new transcript chunks arrive  
    * [Real-time Local Indexing](https://docs.moss.dev/docs/build/real-time-local-indexing)  
    * [Indexing Data](https://docs.moss.dev/docs/integrate/indexing-data)  
    * [Quickstart](https://docs.moss.dev/docs/start/quickstart)   
* OpenAI  
  * Assume you know **nothing** about the current state of these APIs, models, and their capabilities, because it is not reflected in Claude Code’s training data  
  * General [documentation](https://developers.openai.com/api/docs)  
  * [Structured outputs API](https://developers.openai.com/api/docs/guides/structured-outputs)  
  * [Python SDK](https://github.com/openai/openai-python)  
  * Current recommended small model for structured-output summarization: **gpt-5.4-mini**.
  * We will use OpenAI models for summarization, but **not** for voice, embeddings, or other purposes.  
* Frontend libraries (loaded via CDN; no bundler)
  * `livekit-client` (dashboard + node client realtime), `qrcode` (QR join links)
  * `wordcloud2.js` — word cloud rendering: [repo](https://github.com/timdream/wordcloud2.js) · [API](https://github.com/timdream/wordcloud2.js/blob/gh-pages/API.md)
* Claude Code references  
  * .mcp.json docs: [https://code.claude.com/docs/en/mcp](https://code.claude.com/docs/en/mcp) (use if adding more MCPs to the project for developer use)