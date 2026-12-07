"""First-word and streaming split for the assistant page.

Every function is pure: it takes the answer lines the assistant read already
returns and gives back the rows the Streaming section shows. Nothing here reads
a source, so a 1.2.0 field can be tested on hand-written lines.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.domain.assistant import SLOW_FIRST_WORD_MS
from app.domain.assistant_streaming import FirstWordRow, StreamingSummary
from app.domain.models import TelemetryEvent
from app.services.events import duration_ms, text
from app.services.labels import display_name, format_duration_ms
from app.services.path_tones import path_key, path_tone
from app.services.stats import percentile, rate

UNKNOWN = "<unknown>"
NO_TEXT = "no text"
NOT_STREAMED = "—"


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
