"""Tests for the headless node's registration logic."""

from unittest.mock import patch

import pytest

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
    fake = {
        "node_id": "node-abcd1234",
        "token": "jwt-token",
        "livekit_url": "wss://x.livekit.cloud",
    }
    with patch("node_client.headless._post_json", return_value=fake):
        reg = register_node("http://localhost:8000", "sess-1", "Pi 1", 0.5, 0.5)
    assert isinstance(reg, NodeRegistration)
    assert reg.node_id == "node-abcd1234"
    assert reg.token == "jwt-token"
    assert reg.livekit_url == "wss://x.livekit.cloud"


def test_register_node_exits_on_network_error():
    with patch("node_client.headless._post_json", side_effect=OSError("connection refused")):
        with pytest.raises(SystemExit):
            register_node("http://localhost:8000", "sess-1", "Pi 1", 0.5, 0.5)


def test_arg_parser_parses_required_args():
    args = build_arg_parser().parse_args(
        [
            "--api-url",
            "http://localhost:8000",
            "--session-id",
            "sess-1",
            "--name",
            "Pi 1",
            "--x",
            "0.3",
            "--y",
            "0.4",
        ]
    )
    assert args.api_url == "http://localhost:8000"
    assert args.session_id == "sess-1"
    assert args.name == "Pi 1"
    assert args.x == 0.3
    assert args.y == 0.4
