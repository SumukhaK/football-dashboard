"""Builds the assistant page model from the telemetry source.

Three reads cover the page's eight sections: the answers and abstentions, the
assistant's own tool, retry and fallback lines, and the outbound dependency
calls. The dependency calls are read on their own because they are by far the
noisiest of the three — each answer makes several — and would otherwise fill the
read's limit and push the other events out of the window the page shows.
"""

from __future__ import annotations

from app.config import WINDOW_HOURS, Config
from app.domain.assistant import AssistantModel
from app.domain.assistant_streaming import UnfinishedStreams
from app.domain.clock import Clock
from app.domain.errors import SourceUnavailableError
from app.domain.models import MAX_QUERY_LIMIT, EventQuery, TelemetryEvent, TimeWindow
from app.services.assistant_answers import (
    abstention_rows,
    answered_path_rows,
    cost_summary,
    latency_rows,
    path_rows,
    slowest_answers,
    token_summary,
)
from app.services.assistant_calls import (
    fallback_rows,
    gave_up_ids,
    gave_up_link,
    model_call_rows,
    tool_rows,
    worst_dependency,
)
from app.services.assistant_streaming import (
    STREAM_ROUTE,
    STREAM_WIDEN,
    stream_candidates,
    streaming_summary,
    unfinished_streams,
)
from app.services.currency import conversion_note, cost_label
from app.services.events import by_event
from app.services.stats import rate
from app.services.windows import resolve_window_hours, window_for_hours
from app.sources.base import TelemetrySource

__all__ = [
    "ANSWER_EVENTS",
    "CALL_EVENTS",
    "DEPENDENCY_EVENTS",
    "WINDOW_HOURS",
    "AssistantModel",
    "AssistantService",
    "SourceUnavailableError",
]

# The answer lines, the assistant's own call lines, and the outbound calls.
ANSWER_EVENTS: tuple[str, ...] = ("assistant.answer", "assistant.abstain")
CALL_EVENTS: tuple[str, ...] = ("assistant.tool", "retry", "fallback")
DEPENDENCY_EVENTS: tuple[str, ...] = ("dependency.call",)


class AssistantService:
    """Turns a window of assistant telemetry into the assistant page model."""

    def __init__(self, source: TelemetrySource, clock: Clock, settings: Config) -> None:
        """Store the source, clock and settings the service reads through."""
        self._source = source
        self._clock = clock
        self._settings = settings

    def resolve_hours(self, hours: int | None) -> int:
        """Return the requested window size, defaulting and validating it."""
        return resolve_window_hours(hours, self._settings.default_window_hours)

    def build_for_hours(self, hours: int) -> AssistantModel:
        """Return the assistant model for the given window size in hours."""
        return self.build(window_for_hours(hours, self._clock()))

    def build(self, window: TimeWindow) -> AssistantModel:
        """Return the assistant model for the given window."""
        answers_read, calls_read, dependencies = self._page_reads(window)
        unfinished, stream_reads = self._unfinished(window, answers_read)
        answers = by_event(answers_read, "assistant.answer")
        abstains = by_event(answers_read, "assistant.abstain")
        paths = path_rows(answers)
        latency = latency_rows(answers)
        model_calls = model_call_rows(dependencies, by_event(calls_read, "retry"))
        gave_up = gave_up_ids(model_calls)
        cost_total, cost_per_answer = cost_summary(answers)
        return AssistantModel(
            window=window,
            answers=len(answers),
            by_path=paths,
            answered_paths=answered_path_rows(paths, latency),
            abstentions=abstention_rows(abstains),
            abstention_rate=rate(len(abstains), len(answers)),
            latency=latency,
            tools=tool_rows(by_event(calls_read, "assistant.tool")),
            model_calls=model_calls,
            worst_dependency=worst_dependency(model_calls),
            gave_up_count=len(gave_up),
            gave_up_link=gave_up_link(gave_up, window),
            fallbacks=fallback_rows(by_event(calls_read, "fallback")),
            prompt=token_summary(answers, "prompt_tokens"),
            completion=token_summary(answers, "completion_tokens"),
            cost_total=cost_total,
            cost_per_answer=cost_per_answer,
            cost_total_label=cost_label(cost_total, self._settings),
            cost_per_answer_label=cost_label(cost_per_answer, self._settings),
            cost_conversion_note=conversion_note(self._settings),
            slowest=slowest_answers(answers),
            streaming=streaming_summary(answers),
            unfinished=unfinished,
            truncated=MAX_QUERY_LIMIT
            in (len(answers_read), len(calls_read), len(dependencies), *stream_reads),
            limit=MAX_QUERY_LIMIT,
        )

    def _page_reads(
        self, window: TimeWindow
    ) -> tuple[list[TelemetryEvent], list[TelemetryEvent], list[TelemetryEvent]]:
        """The page's three event reads, in the order the model uses them."""
        return (
            self._read(window, ANSWER_EVENTS),
            self._read(window, CALL_EVENTS),
            self._read(window, DEPENDENCY_EVENTS),
        )

    def _read(
        self, window: TimeWindow, events: tuple[str, ...]
    ) -> list[TelemetryEvent]:
        """Read only the wanted event types in the window, newest first."""
        query = EventQuery(window=window, events=events, limit=MAX_QUERY_LIMIT)
        return self._source.events(query)

    def _unfinished(
        self, window: TimeWindow, answers: list[TelemetryEvent]
    ) -> tuple[UnfinishedStreams, tuple[int, int]]:
        """Read the stream requests and resolve those that did answer."""
        requests = self._stream_requests(window)
        candidates, _ = stream_candidates(requests, answers)
        follow_up = self._follow_up(window, candidates)
        summary = unfinished_streams(requests, answers, follow_up, window)
        return summary, (len(requests), len(follow_up))

    def _stream_requests(self, window: TimeWindow) -> list[TelemetryEvent]:
        """The 2xx stream requests in the window, newest first."""
        query = EventQuery(
            window=window,
            events=("http.request",),
            route=STREAM_ROUTE,
            min_status=200,
            max_status=300,
            limit=MAX_QUERY_LIMIT,
        )
        return self._source.events(query)

    def _follow_up(
        self, window: TimeWindow, candidates: tuple[str, ...]
    ) -> list[TelemetryEvent]:
        """The answer or refusal of each candidate, over a slightly wider window."""
        if not candidates:
            return []
        widened = TimeWindow(
            start=window.start - STREAM_WIDEN,
            end=window.end,
        )
        query = EventQuery(
            window=widened,
            events=("assistant.answer", "guardrail.event"),
            request_ids=candidates,
            limit=MAX_QUERY_LIMIT,
        )
        return self._source.events(query)
