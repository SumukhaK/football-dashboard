"""Tests for the streaming split and first-word percentiles.

The functions take hand-written answer lines, so every percentile is checked
against a list whose order can be counted by hand.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from app.domain.assistant import PATH_ORDER, SLOW_FIRST_WORD_MS
from app.domain.models import TelemetryEvent, TimeWindow
from app.services.assistant_answers import answered_path_rows, latency_rows, path_rows
from app.services.assistant_streaming import (
    CANDIDATE_LIMIT,
    first_word_label,
    first_word_ms,
    is_slow_first_word,
    is_streamed,
    streaming_summary,
    unfinished_streams,
)

from .assistant_helpers import (
    NOW,
    answer_line,
    guardrail_line,
    stream_request_line,
)

WINDOW = TimeWindow(start=NOW - timedelta(hours=1), end=NOW)

# The twelve first-word values quoted from the staging e2e report.
STAGING_TTFTS = [
    1095,
    1292,
    1303,
    1320,
    1443,
    1475,
    2218,
    2335,
    2604,
    2878,
    3644,
    11228,
]


def _streamed(ttft_ms: int | None, path: str = "model") -> TelemetryEvent:
    """One streamed answer with a chosen first-word value."""
    return answer_line(NOW, path=path, streamed=True, ttft_ms=ttft_ms)


def _with(answer: TelemetryEvent, name: str, value: object) -> TelemetryEvent:
    """A copy of ``answer`` with one attribute set to a possibly malformed value."""
    return replace(answer, attributes={**answer.attributes, name: value})


def test_the_split_counts_true_false_and_absent() -> None:
    """Only an identity True is streamed; false and an absent field are not."""
    answers = [
        answer_line(NOW, streamed=True, ttft_ms=1200),
        answer_line(NOW, streamed=False, ttft_ms=None),
        answer_line(NOW),
    ]
    summary = streaming_summary(answers)

    assert summary.streamed == 1
    assert summary.not_streamed == 2
    assert summary.share == 1 / 3
    assert summary.has_streams is True


def test_a_string_or_number_is_not_a_streaming_flag() -> None:
    """The contract says bool; "true" and 1 must not be read as True."""
    string_true = _with(answer_line(NOW), "streamed", "true")
    number_one = _with(answer_line(NOW), "streamed", 1)

    assert is_streamed(string_true) is False
    assert is_streamed(number_one) is False
    assert streaming_summary([string_true, number_one]).streamed == 0


def test_a_non_numeric_first_word_is_not_a_measurement() -> None:
    """True, a numeric string and None are not first-word milliseconds."""
    for value in (True, "1200", None):
        answer = _with(answer_line(NOW, streamed=True), "ttft_ms", value)
        assert first_word_ms(answer) is None


def test_a_streamed_answer_without_text_counts_but_is_not_measured() -> None:
    """A streamed answer with a null ttft_ms is counted as no text and excluded."""
    answers = [
        answer_line(NOW, streamed=True, ttft_ms=None),
        answer_line(NOW, streamed=True, ttft_ms=1000),
    ]
    summary = streaming_summary(answers)

    assert summary.no_text == 1
    assert summary.first_word_p50_ms == 1000
    assert summary.first_word_p95_ms == 1000
    assert summary.rows[0].streamed_answers == 2


def test_rows_follow_the_path_order_and_keep_the_answered_table_tone() -> None:
    """Per-path rows come in contract order, an unknown path last, same colours."""
    answers = [
        answer_line(NOW, path="hybrid", streamed=True, ttft_ms=900),
        answer_line(NOW, path="model_with_tools", streamed=True, ttft_ms=3000),
        answer_line(NOW, path="router", streamed=True, ttft_ms=1200),
        answer_line(NOW, path="model", streamed=True, ttft_ms=1000),
    ]
    summary = streaming_summary(answers)
    answered = answered_path_rows(path_rows(answers), latency_rows(answers))
    tones = {row.path: row.tone for row in answered}

    assert [row.path for row in summary.rows] == [*PATH_ORDER, "hybrid"]
    assert {row.path: row.tone for row in summary.rows} == tones


def test_a_paths_whole_answer_percentiles_use_its_streamed_answers() -> None:
    """The two pairs describe the same answers, so they can be compared."""
    answers = [
        answer_line(NOW, path="model", duration_ms=3000, streamed=True, ttft_ms=1000),
        answer_line(NOW, path="model", duration_ms=5000, streamed=True, ttft_ms=2000),
    ]
    row = streaming_summary(answers).rows[0]

    assert row.streamed_answers == 2
    assert row.first_word_p50_label == "1000 ms"
    assert row.first_word_p95_label == "2.0 s"
    assert row.whole_p50_label == "3.0 s"
    assert row.whole_p95_label == "5.0 s"


def test_the_slow_threshold_is_over_ten_seconds() -> None:
    """Exactly 10,000 ms is not slow; one millisecond more is."""
    assert SLOW_FIRST_WORD_MS == 10000
    assert is_slow_first_word(10000) is False
    assert is_slow_first_word(10001) is True
    assert is_slow_first_word(None) is False


def test_an_empty_list_is_zero_and_no_data() -> None:
    """No answers means no share, no labels beyond "no data", no streams."""
    summary = streaming_summary([])

    assert (summary.streamed, summary.not_streamed, summary.no_text) == (0, 0, 0)
    assert summary.share is None
    assert summary.first_word_p50_label == "no data"
    assert summary.first_word_p95_label == "no data"
    assert summary.slow is False
    assert summary.rows == ()
    assert summary.has_streams is False


def test_the_staging_percentiles_pin_the_nearest_rank_method() -> None:
    """The 12 staging values give p50 1475 and p95 11228."""
    answers = [_streamed(value) for value in STAGING_TTFTS]
    summary = streaming_summary(answers)

    assert summary.first_word_p50_ms == 1475
    assert summary.first_word_p95_ms == 11228
    assert summary.slow is True


def test_the_first_word_label_covers_unstreamed_text_and_a_value() -> None:
    """A dash for unstreamed, "no text" for a null stream, otherwise a duration."""
    assert first_word_label(answer_line(NOW)) == "—"
    assert first_word_label(answer_line(NOW, streamed=True, ttft_ms=None)) == "no text"
    assert first_word_label(answer_line(NOW, streamed=True, ttft_ms=1700)) == "1700 ms"


def test_a_row_with_no_first_word_still_lists_its_whole_answer() -> None:
    """A streamed answer with no text keeps the row and its duration."""
    answer = answer_line(
        NOW, duration_ms=4200, streamed=True, ttft_ms=None, path="model_with_tools"
    )
    row = streaming_summary([answer]).rows[0]

    assert row.first_word_p50_label == "no data"
    assert row.whole_p50_label == "4.2 s"
    assert row.slow is False


def test_an_answered_stream_is_not_unfinished() -> None:
    """A stream request whose answer is in the window is not counted."""
    request = stream_request_line(NOW - timedelta(minutes=5), "rid-answered")
    answer = answer_line(
        NOW - timedelta(minutes=4),
        request_id="rid-answered",
        streamed=True,
        ttft_ms=900,
    )
    summary = unfinished_streams([request], [answer], [], WINDOW)

    assert summary.streams == 1
    assert summary.unfinished == 0
    assert summary.rate == 0
    assert summary.newest == ()


def test_a_safety_refusal_is_not_unfinished() -> None:
    """A refusal is an answer the user saw, so it is not a broken stream."""
    request = stream_request_line(NOW - timedelta(minutes=5), "rid-refused")
    refusal = guardrail_line(NOW - timedelta(minutes=4), "rid-refused", kind="safety")
    summary = unfinished_streams([request], [], [refusal], WINDOW)

    assert summary.streams == 1
    assert summary.unfinished == 0


def test_a_history_guardrail_alone_does_not_resolve_the_stream() -> None:
    """Only a safety guardrail is a refusal; a history trim is not an answer."""
    request = stream_request_line(NOW - timedelta(minutes=5), "rid-history")
    trimmed = guardrail_line(NOW - timedelta(minutes=4), "rid-history", kind="history")
    summary = unfinished_streams([request], [], [trimmed], WINDOW)

    assert summary.unfinished == 1


def test_a_stream_with_no_answer_is_counted_and_linked() -> None:
    """An open stream is counted, linked and shown with its time and duration."""
    request = stream_request_line(NOW - timedelta(minutes=5), "rid-open", 5200)
    summary = unfinished_streams([request], [], [], WINDOW)

    assert summary.streams == 1
    assert summary.unfinished == 1
    assert summary.rate == 1
    row = summary.newest[0]
    assert row.request_id == "rid-open"
    assert row.link == "/requests/rid-open"
    assert row.timestamp_label.endswith("IST")
    assert row.duration_label == "5.2 s"
    assert summary.requests_link is not None
    assert "route=%2Fv2%2Fassistant%2Fchat%2Fstream" in summary.requests_link


def test_an_answer_found_only_by_the_follow_up_read_resolves_the_stream() -> None:
    """An answer just before the window still proves the stream finished."""
    request = stream_request_line(WINDOW.start + timedelta(minutes=1))
    answer = answer_line(
        WINDOW.start - timedelta(minutes=2), request_id=request.request_id or ""
    )
    summary = unfinished_streams([request], [], [answer], WINDOW)

    assert summary.unfinished == 0


def test_an_empty_window_has_no_rate() -> None:
    """No streamed chat means no rate, not a division by zero."""
    summary = unfinished_streams([], [], [], WINDOW)

    assert summary.streams == 0 and summary.unfinished == 0
    assert summary.rate is None
    assert summary.newest == ()
    assert summary.truncated is False


def test_the_ten_newest_are_ordered_with_request_id_ties() -> None:
    """Newest first, and rows sharing a timestamp are ordered by request id."""
    ids = [f"r{index:02d}" for index in range(12)]
    requests = [stream_request_line(NOW - timedelta(minutes=1), rid) for rid in ids]
    summary = unfinished_streams(requests, [], [], WINDOW)

    assert [row.request_id for row in summary.newest] == sorted(ids, reverse=True)[:10]


def test_the_candidate_cap_sets_truncated() -> None:
    """More than the candidate limit is read as partial, not as a short list."""
    ids = [f"r{index:03d}" for index in range(CANDIDATE_LIMIT + 1)]
    requests = [stream_request_line(NOW - timedelta(minutes=1), rid) for rid in ids]
    summary = unfinished_streams(requests, [], [], WINDOW)

    assert summary.truncated is True
    assert summary.unfinished == CANDIDATE_LIMIT
    assert len(summary.newest) == 10
