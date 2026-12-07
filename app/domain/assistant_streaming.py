"""Frozen view models for the assistant page's Streaming section."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FirstWordRow:
    """One path's streamed answers and their first-word percentiles.

    ``tone`` is the same stacked-bar colour the "How questions were answered"
    row uses, and the whole-answer labels are over the same streamed answers.
    """

    path: str
    label: str
    tone: str
    streamed_answers: int
    first_word_p50_label: str
    first_word_p95_label: str
    whole_p50_label: str
    whole_p95_label: str
    slow: bool


@dataclass(frozen=True)
class StreamingSummary:
    """The streamed split and the first-word percentiles of one window."""

    streamed: int
    not_streamed: int
    share: float | None
    no_text: int
    first_word_p50_ms: float | None
    first_word_p95_ms: float | None
    first_word_p50_label: str
    first_word_p95_label: str
    slow: bool
    rows: tuple[FirstWordRow, ...]

    @property
    def has_streams(self) -> bool:
        """Whether any answer in the window went out on the stream."""
        return self.streamed > 0
