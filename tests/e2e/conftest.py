"""Fixtures + opt-in gate for the Playwright E2E suite.

These tests drive real Chromium against the static frontend/ and node_client/
pages, stubbing the livekit-client import and the Web Speech API so they are
deterministic and need no LiveKit/OpenAI credentials or microphone.

They are NOT collected by default (so `uv run pytest` stays fast). Run them with:

    RUN_E2E=1 uv run pytest tests/e2e

Prerequisite (one-time): uv run playwright install chromium
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Skip collecting the E2E test modules unless explicitly opted in.
collect_ignore_glob = [] if os.environ.get("RUN_E2E") == "1" else ["test_*.py"]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(directory: Path, port: int) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--directory", str(directory)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return proc
        except OSError:
            time.sleep(0.1)
    proc.terminate()
    raise RuntimeError(f"http.server failed to start on port {port}")


@pytest.fixture(scope="session")
def servers():
    """Serve frontend/ and node_client/ on ephemeral localhost ports."""
    fe_port, nc_port = _free_port(), _free_port()
    fe = _serve(ROOT / "frontend", fe_port)
    nc = _serve(ROOT / "node_client", nc_port)
    try:
        yield {
            "frontend_origin": f"http://127.0.0.1:{fe_port}",
            "frontend": f"http://127.0.0.1:{fe_port}/index.html",
            "node_client": f"http://127.0.0.1:{nc_port}/index.html",
        }
    finally:
        fe.terminate()
        nc.terminate()


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    pg.console_errors = errors
    yield pg
    ctx.close()
