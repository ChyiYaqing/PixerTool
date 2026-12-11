"""Application state machine, interactive controls, and event-routing package."""

from __future__ import annotations

from internal.app.input_controller import (
    TerminalKeyReader,
    dispatch_key_sequence,
    parse_key_sequence,
)
from internal.app.state_machine import AppController, KeyEvent
from internal.app.web_remote import AppRemoteServer

__all__ = [
    "AppController",
    "AppRemoteServer",
    "KeyEvent",
    "TerminalKeyReader",
    "dispatch_key_sequence",
    "parse_key_sequence",
]
