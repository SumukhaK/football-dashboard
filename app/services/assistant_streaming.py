"""First-word and streaming split for the assistant page.

Every function is pure: it takes the answer lines the assistant read already
returns and gives back the rows the Streaming section shows. Nothing here reads
a source, so a 1.2.0 field can be tested on hand-written lines.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from app.domain.assistant import SLOW_FIRST_WORD_MS
from app.domain.assistant_streaming import (
    FirstWordRow,
    StreamingSummary,
    UnfinishedStream,
    UnfinishedStreams,
)
from app.domain.models import TelemetryEvent, TimeWindow
from app.services.events import duration_ms, text
from app.services.labels import display_name, format_duration_ms, ist_time
from app.services.links import request_detail_link, requests_link
from app.services.path_tones import path_key, path_tone
from app.services.stats import percentile, rate

UNKNOWN = "<unknown>"
NO_TEXT = "no text"
NOT_STREAMED = "—"
STREAM_ROUTE = "/v2/assistant/chat/stream"
# Cloud Logging charges one call per 100 ids, so a page caps the candidates.
CANDIDATE_LIMIT = 200
# The list under the first-word table stays scannable at ten rows.
NEWEST_UNFINISHED = 10
# The answer line is written before http.request, so a stream starting just
# before the window may have its answer just outside it.
STREAM_WIDEN = timedelta(minutes=5)


def is_streamed(answer: TelemetryEvent) -> bool:
    """Whether the answer went out on the stream, by an identity True only."""
    return answer.attributes.get("streamed") is True


def first_word_ms(answer: TelemetryEvent) -> float | None:
    """The reported time to first word, or None when it is not a number."""
    value = answer.attributes.get("ttft_ms")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def first_word_label(answer: TelemetryEvent) -> str:
    """A dash for an unstreamed answer, a duration, or "no text" for a null one."""
    if not is_streamed(answer):
        return NOT_STREAMED
    value = first_word_ms(answer)
    return NO_TEXT if value is None else format_duration_ms(value)


def is_slow_first_word(p95_ms: float | None) -> bool:
    """Whether a first-word p95 is over the slow threshold; missing is not."""
    return p95_ms is not None and p95_ms > SLOW_FIRST_WORD_MS


def streaming_summary(answers: Sequence[TelemetryEvent]) -> StreamingSummary:
    """Count streamed answers and give first-word percentiles by path."""
    streamed = [answer for answer in answers if is_streamed(answer)]
    values = [
        value for answer in streamed if (value := first_word_ms(answer)) is not None
    ]
    p50 = percentile(values, 0.5)
    p95 = percentile(values, 0.95)
    return StreamingSummary(
        streamed=len(streamed),
        not_streamed=len(answers) - len(streamed),
        share=rate(len(streamed), len(answers)),
        no_text=len(streamed) - len(values),
        first_word_p50_ms=p50,
        first_word_p95_ms=p95,
        first_word_p50_label=format_duration_ms(p50),
        first_word_p95_label=format_duration_ms(p95),
        slow=is_slow_first_word(p95),
        rows=_first_word_rows(streamed, _tones(answers)),
    )


def _tones(answers: Sequence[TelemetryEvent]) -> dict[str, str]:
    """The colour each path wears in the answered table for this window."""
    paths = sorted({_path(answer) for answer in answers}, key=path_key)
    return {path: path_tone(index) for index, path in enumerate(paths)}


def _first_word_rows(
    streamed: Sequence[TelemetryEvent], tones: Mapping[str, str]
) -> tuple[FirstWordRow, ...]:
    """One row per path among the streamed answers, in contract order."""
    grouped: dict[str, list[TelemetryEvent]] = {}
    for answer in streamed:
        grouped.setdefault(_path(answer), []).append(answer)
    return tuple(
        _row(path, grouped[path], tones[path]) for path in sorted(grouped, key=path_key)
    )


def _row(path: str, answers: Sequence[TelemetryEvent], tone: str) -> FirstWordRow:
    """One path's percentiles over the same streamed answers."""
    firsts = [
        value for answer in answers if (value := first_word_ms(answer)) is not None
    ]
    wholes = [value for answer in answers if (value := duration_ms(answer)) is not None]
    p50 = percentile(firsts, 0.5)
    p95 = percentile(firsts, 0.95)
    return FirstWordRow(
        path=path,
        label=display_name(path),
        tone=tone,
        streamed_answers=len(answers),
        first_word_p50_label=format_duration_ms(p50),
        first_word_p95_label=format_duration_ms(p95),
        whole_p50_label=format_duration_ms(percentile(wholes, 0.5)),
        whole_p95_label=format_duration_ms(percentile(wholes, 0.95)),
        slow=is_slow_first_word(p95),
    )


def _path(answer: TelemetryEvent) -> str:
    """The answer's path, or the unknown marker when it reported none."""
    return text(answer.attributes.get("path")) or UNKNOWN


def stream_candidates(
    stream_requests: Sequence[TelemetryEvent], answers: Sequence[TelemetryEvent]
) -> tuple[tuple[str, ...], bool]:
    """2xx stream ids with no answer in the window, newest first and capped."""
    answered = {
        answer.request_id
        for answer in answers
        if answer.event == "assistant.answer" and answer.request_id is not None
    }
    ordered: list[str] = []
    seen: set[str] = set()
    for request in sorted(stream_requests, key=_newest_key, reverse=True):
        request_id = request.request_id
        if request_id is None or request_id in answered or request_id in seen:
            continue
        seen.add(request_id)
        ordered.append(request_id)
    return tuple(ordered[:CANDIDATE_LIMIT]), len(ordered) > CANDIDATE_LIMIT


def unfinished_streams(
    stream_requests: Sequence[TelemetryEvent],
    answers: Sequence[TelemetryEvent],
    follow_up: Sequence[TelemetryEvent],
    window: TimeWindow,
) -> UnfinishedStreams:
    """Join streams with their answer or refusal; the rest ended unfinished."""
    candidates, capped = stream_candidates(stream_requests, answers)
    resolved = {
        event.request_id
        for event in follow_up
        if event.request_id is not None and _resolves(event)
    }
    open_ids = [request_id for request_id in candidates if request_id not in resolved]
    by_id = {
        request.request_id: request
        for request in stream_requests
        if request.request_id is not None
    }
    return UnfinishedStreams(
        streams=len(by_id),
        unfinished=len(open_ids),
        rate=rate(len(open_ids), len(by_id)),
        newest=tuple(
            _unfinished_row(by_id[request_id])
            for request_id in open_ids[:NEWEST_UNFINISHED]
        ),
        requests_link=requests_link(window, "/requests", route=STREAM_ROUTE),
        truncated=capped,
    )


def _resolves(event: TelemetryEvent) -> bool:
    """An answer, or a safety refusal, is an ending the user saw."""
    if event.event == "assistant.answer":
        return True
    return event.event == "guardrail.event" and event.attributes.get("kind") == "safety"


def _unfinished_row(request: TelemetryEvent) -> UnfinishedStream:
    """One open stream's detail link, IST time and whole-request duration."""
    request_id = request.request_id or ""
    return UnfinishedStream(
        request_id=request_id,
        link=request_detail_link(request_id) if request_id else "",
        timestamp_label=ist_time(request.timestamp),
        duration_label=format_duration_ms(duration_ms(request)),
    )


def _newest_key(event: TelemetryEvent) -> tuple[datetime, str]:
    """Newest first; rows sharing a timestamp are ordered by request id."""
    return (event.timestamp, event.request_id or "")
