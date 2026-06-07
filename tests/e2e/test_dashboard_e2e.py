"""End-to-end browser tests for the dashboard and node client.

Strategy: stub only what the environment cannot provide — the livekit-client
CDN import (replaced with a fake that records sendText + exposes text-stream
handlers) and the browser Web Speech API. All of our own page code runs for
real. No LiveKit/OpenAI credentials or microphone required.
"""

import json
from urllib.parse import quote

# Fake ESM module replacing livekit-client@2: records sendText calls and exposes
# registered text-stream handlers so the test can drive a summary through them.
FAKE_LK = """
export const RoomEvent = {
  Connected: 'connected',
  Disconnected: 'disconnected',
  ConnectionQualityChanged: 'connectionQualityChanged',
};
window.__lk = window.__lk || { rooms: [], sentText: [], handlers: {} };
export class Room {
  constructor() {
    this._h = {};
    this.name = 'phontology-test-room';
    this.localParticipant = {
      identity: 'node-abc12345',
      sendText: async (text, opts) => { window.__lk.sentText.push({ text, opts }); return { id: 's' + window.__lk.sentText.length }; },
      publishTrack: async () => ({}),
    };
    window.__lk.rooms.push(this);
  }
  on(ev, cb) { (this._h[ev] = this._h[ev] || []).push(cb); return this; }
  _emit(ev, ...a) { (this._h[ev] || []).forEach(cb => cb(...a)); }
  registerTextStreamHandler(topic, handler) { window.__lk.handlers[topic] = handler; }
  async connect(url, token) { this.url = url; this.token = token; setTimeout(() => this._emit(RoomEvent.Connected), 0); }
  async disconnect() { this._emit(RoomEvent.Disconnected); }
}
export async function createLocalAudioTrack() { return {}; }
"""

# Fake Web Speech API (open-source Chromium has no functional SpeechRecognition).
FAKE_SR = """
window.SpeechRecognition = class {
  constructor() { this.continuous = false; this.interimResults = true; this.lang = ''; window.__sr = this; }
  start() { window.__srStarted = (window.__srStarted || 0) + 1; }
  stop() { window.__srStopped = (window.__srStopped || 0) + 1; }
};
"""

_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' width='900' height='560'>"
    "<rect width='900' height='560' fill='#0b1220'/>"
    "<rect x='40' y='40' width='820' height='480' fill='none' stroke='#3b82f6' stroke-width='4'/>"
    "<text x='160' y='180' fill='#93c5fd' font-size='28'>Main Hall</text>"
    "</svg>"
)
FLOORPLAN_URL = "data:image/svg+xml;utf8," + quote(_SVG)

SUMMARY_INJECT = """
() => {
  const summary = {
    node_id: 'node-1',
    one_line_summary: 'Two founders pitching a seed-stage AI startup',
    topics: ['fundraising', 'seed round', 'AI infrastructure'],
    participants: [
      { label: 'Speaker 0', description: 'Founder pitching the product' },
      { label: 'Speaker 1', description: 'Investor asking about traction' },
    ],
    recent_transcripts: [
      { speaker: 'Speaker 0', text: "We're building real-time conversation intelligence for events." },
      { speaker: 'Speaker 1', text: 'How are you handling on-device transcription?' },
      { speaker: 'Speaker 0', text: 'Nodes can do STT locally or stream audio to the backend.' },
    ],
    updated_at: 1717718400,
  };
  return window.__lk.handlers['phontology.summary']({ readAll: async () => JSON.stringify(summary) }, 'agent');
}
"""


def _stub_livekit(page):
    page.route("**/+esm", lambda r: r.fulfill(content_type="application/javascript", body=FAKE_LK))
    page.route(
        "**/livekit-client@2/**",
        lambda r: r.fulfill(content_type="application/javascript", body=FAKE_LK),
    )


def test_browser_on_device_stt(page, servers, tmp_path):
    """On-device STT mode sends a TranscriptChunk on the phontology.transcript topic."""
    page.add_init_script(FAKE_SR)
    _stub_livekit(page)
    page.goto(servers["node_client"], wait_until="domcontentloaded")

    page.fill("#livekitUrl", "wss://fake.livekit.cloud")
    page.fill("#token", "fake-node-token")
    page.select_option("#mode", "stt")
    page.click("#connectBtn")

    page.wait_for_function("() => window.__sr && window.__srStarted >= 1", timeout=8000)
    page.evaluate(
        "() => window.__sr.onresult({ resultIndex: 0, results: "
        "[{ isFinal: true, length: 1, 0: { transcript: 'hello from the e2e test' } }] })"
    )
    page.wait_for_function("() => window.__lk.sentText.length >= 1", timeout=8000)

    sent = page.evaluate("() => window.__lk.sentText")
    page.screenshot(path=str(tmp_path / "nodeclient-stt.png"))

    assert len(sent) == 1
    assert sent[0]["opts"]["topic"] == "phontology.transcript"
    payload = json.loads(sent[0]["text"])
    assert payload["text"] == "hello from the e2e test"
    assert payload["is_final"] is True
    assert isinstance(payload["node_id"], str) and payload["node_id"]
    assert isinstance(payload["timestamp"], (int, float))
    assert page.console_errors == []


def test_dashboard_visual_and_transcript(page, servers, tmp_path):
    """Floor-plan image, summary bubble, detail sections, transcript order, mobile sheet."""
    _stub_livekit(page)
    session = {
        "session_id": "test-session",
        "name": "Demo Night",
        "room_name": "phontology-test-room",
        "created_at": 1,
        "floorplan_url": FLOORPLAN_URL,
        "nodes": {
            "node-1": {"node_id": "node-1", "name": "Demo Area", "location": {"x": 0.72, "y": 0.52}}
        },
    }
    page.route(
        "**/sessions/test-session",
        lambda r: r.fulfill(content_type="application/json", body=json.dumps(session)),
    )
    page.route(
        "**/sessions/test-session/frontend-token",
        lambda r: r.fulfill(
            content_type="application/json",
            body=json.dumps(
                {"token": "x", "livekit_url": "wss://fake", "room_name": "phontology-test-room"}
            ),
        ),
    )

    page.goto(servers["frontend"], wait_until="domcontentloaded")
    page.fill("#apiUrl", servers["frontend_origin"])  # same-origin so the fetch route matches
    page.fill("#sessionId", "test-session")
    page.click("#connectBtn")

    page.wait_for_function(
        "() => getComputedStyle(document.getElementById('setupOverlay')).display === 'none'",
        timeout=8000,
    )
    page.evaluate(SUMMARY_INJECT)
    page.wait_for_function(
        "() => { const b = document.getElementById('bubble-node-1'); return b && b.textContent.includes('seed-stage AI startup'); }",
        timeout=8000,
    )

    floor = page.evaluate(
        "() => { const i = document.getElementById('floorplanImg'); return { present: !!i, src: i ? i.src.slice(0, 30) : null }; }"
    )
    page.screenshot(path=str(tmp_path / "dashboard-desktop.png"))

    page.click("#circle-node-1")
    page.wait_for_selector("#detailPanel.open", timeout=8000)
    page.wait_for_function(
        "() => document.querySelectorAll('#panelTranscript .transcript-line').length >= 1",
        timeout=8000,
    )
    detail = page.evaluate(
        """() => ({
          summary: document.getElementById('panelSummary').textContent,
          topics: document.querySelectorAll('#panelTopics .topic-chip').length,
          participants: document.querySelectorAll('#panelParticipants .participant-row').length,
          lines: [...document.querySelectorAll('#panelTranscript .transcript-line')].map(e => e.textContent),
          speakers: [...document.querySelectorAll('#panelTranscript .transcript-speaker')].map(e => e.textContent),
        })"""
    )
    page.screenshot(path=str(tmp_path / "dashboard-detail.png"))

    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_timeout(300)
    mobile = page.evaluate(
        "() => { const cs = getComputedStyle(document.getElementById('detailPanel')); return { position: cs.position, bottom: cs.bottom }; }"
    )
    page.screenshot(path=str(tmp_path / "dashboard-mobile.png"))

    assert floor["present"] and floor["src"].startswith("data:image/svg")
    assert "seed-stage AI startup" in detail["summary"]
    assert detail["topics"] == 3
    assert detail["participants"] == 2
    assert len(detail["lines"]) == 3
    assert len(detail["speakers"]) == 3
    # newest-first ordering: last source entry renders at index 0, first at index 2
    assert "Nodes can do STT locally" in detail["lines"][0]
    assert "real-time conversation intelligence" in detail["lines"][2]
    assert mobile["position"] == "fixed" and mobile["bottom"] == "0px"
    assert page.console_errors == []
