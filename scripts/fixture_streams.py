"""Sample streamed assistant chats (backend 2.7.0, contract 1.2.0).

Each chat is one ``POST /v2/assistant/chat/stream`` request. The reported
``ttft_ms`` is the moment the first word reached the phone; the answer's
``duration_ms`` is the whole turn, so it is never shorter than the first word.
The four model values and the three tool values are the staging report's;
the last tool answer is the 11.2 s slow case.
"""

from __future__ import annotations

import random
from datetime import datetime
from typing import Any

from scripts.fixture_chats import (
    Chat,
    answer_line,
    generate,
    retrieve,
    route_check,
    tool_call,
)
from scripts.fixture_core import CHAT_STREAM_ROUTE, Ids, Line, milliseconds

# (path, tools, ttft_ms, minimum whole-answer duration in ms)
STREAM_PLANS: tuple[tuple[str, tuple[str, ...], int, int], ...] = (
    ("model", (), 1095, 3000),
    ("model", (), 1292, 3000),
    ("model", (), 1303, 3000),
    ("model", (), 1475, 3000),
    ("model_with_tools", ("predict_match",), 2218, 4000),
    ("model_with_tools", ("upcoming_fixtures",), 2604, 4500),
    ("model_with_tools", ("team_matches",), 2878, 5000),
    ("model_with_tools", ("predict_match",), 11228, 11700),
)


def _plan(
    chat: Chat, plan: tuple[str, tuple[str, ...], int, int]
) -> tuple[list[Line], dict[str, Any]]:
    """Run one streamed chat, then report its first word and whole duration."""
    path, tools, ttft_ms, minimum_ms = plan
    route_check(chat, matched=False)
    retrieve(chat, top_score=0.78)
    generate(chat, 1)
    for tool in tools:
        tool_call(chat, tool)
    if tools:
        generate(chat, 2)
    floor = max(ttft_ms + 500, minimum_ms)
    chat.now = max(chat.now, chat.started + milliseconds(floor))
    answer_line(chat, path, 5, 0.78, len(tools), streamed=True, ttft_ms=ttft_ms)
    return chat.answer(200, None)


def stream_chats(
    ids: Ids,
    rng: random.Random,
    users: tuple[str, ...],
    starts: tuple[datetime, ...],
) -> tuple[list[Line], list[dict[str, Any]]]:
    """Return the lines and traces of the eight sample streamed chats."""
    lines: list[Line] = []
    traces: list[dict[str, Any]] = []
    for index, (plan, moment) in enumerate(zip(STREAM_PLANS, starts, strict=True)):
        chat = Chat(
            ids,
            rng,
            moment,
            users[index % len(users)],
            route=CHAT_STREAM_ROUTE,
        )
        chat_lines, trace = _plan(chat, plan)
        lines += chat_lines
        traces.append(trace)
    return lines, traces
