# Phontology

Real-time conversational intelligence for in-person events. Microphone **nodes**
placed around a venue stream audio (or on-device transcripts) into a session; the
backend transcribes and summarizes each node's conversation in real time, and a live
**dashboard** shows a floor-plan map with a one-line summary, topics, participant
breakdown, and recent transcript for every node.

![Phontology dashboard](docs/dashboard.png)

Built with **LiveKit** (audio + agents), **Moss** (real-time retrieval), and
**OpenAI** (structured-output summarization).

## Documentation

- [PROJECT.md](PROJECT.md) — project context, architecture, and component docs
- [SETUP.md](SETUP.md) — how to set up, run, and smoke-test the full pipeline
