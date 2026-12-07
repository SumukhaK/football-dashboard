"""Contract version compatibility: same major, older minor, patch differences."""

from __future__ import annotations

from typing import Any

import pytest

from app.contract import Contract, ContractError, load_contract, validate_event

REQUEST_ATTRIBUTES: dict[str, Any] = {
    "method": "GET",
    "route": "/v2/teams",
    "status": 200,
    "duration_ms": 12,
    "error_code": None,
}

ANSWER_ATTRIBUTES: dict[str, Any] = {
    "path": "model",
    "question_chars": 40,
    "retrieved_count": 5,
    "top_score": 0.82,
    "confidence": 0.8,
    "tool_rounds": 0,
    "model": "qwen2.5:7b-instruct",
    "prompt_tokens": 900,
    "completion_tokens": 120,
    "cost_usd": None,
    "duration_ms": 6400,
}


def line(
    version: object,
    *,
    event: str = "http.request",
    attributes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One contract-shaped log line announcing ``version``."""
    return {
        "timestamp": "2026-12-06T09:00:00.000Z",
        "severity": "INFO",
        "message": "Sample log line",
        "logger": "backend.app.middleware.request_context",
        "event": event,
        "request_id": "abcdef0123456789",
        "logging.googleapis.com/trace": None,
        "logging.googleapis.com/spanId": None,
        "trace_id": None,
        "service": "football-api",
        "revision": None,
        "api_version": "2.7.0",
        "contract_version": version,
        "attributes": dict(REQUEST_ATTRIBUTES if attributes is None else attributes),
    }


@pytest.fixture(scope="module")
def contract() -> Contract:
    """The committed contract, loaded once."""
    return load_contract()


@pytest.mark.parametrize("version", ["1.0.0", "1.1.0", "1.2.0", "1.2.9"])
def test_same_major_not_newer_is_readable(contract: Contract, version: str) -> None:
    """An older minor and any patch of the same major are still readable."""
    validate_event(contract, line(version))


@pytest.mark.parametrize(
    "version",
    ["1.3.0", "2.0.0", "0.9.0", "1.2", "v1.2.0", None, 120],
)
def test_unreadable_or_malformed_version_is_rejected(
    contract: Contract, version: object
) -> None:
    """A newer minor, another major or a malformed value is refused and named."""
    with pytest.raises(ContractError, match="contract version"):
        validate_event(contract, line(version))


def test_1_2_answer_accepts_streaming_fields(contract: Contract) -> None:
    """A 1.2.0 answer may carry ttft_ms and streamed."""
    attributes = {
        **ANSWER_ATTRIBUTES,
        "ttft_ms": 1700,
        "streamed": True,
    }
    validate_event(
        contract, line("1.2.0", event="assistant.answer", attributes=attributes)
    )


def test_1_1_answer_without_streaming_fields_still_validates(
    contract: Contract,
) -> None:
    """A pre-2.7.0 answer has no streaming fields and stays readable."""
    validate_event(
        contract, line("1.1.0", event="assistant.answer", attributes=ANSWER_ATTRIBUTES)
    )


def test_older_line_may_carry_a_newer_optional_field(contract: Contract) -> None:
    """Attributes are checked against the newer catalogue, on purpose.

    The version rule decides readability, not the field set: a 1.1.0 line that
    happens to carry ttft_ms is accepted because the console's catalogue is
    1.2.0. This is recorded so the behaviour is a decision, not an accident.
    """
    attributes = {**ANSWER_ATTRIBUTES, "ttft_ms": 1700, "streamed": True}
    validate_event(
        contract, line("1.1.0", event="assistant.answer", attributes=attributes)
    )


def test_streaming_fields_are_optional_only_on_assistant_answer(
    contract: Contract,
) -> None:
    """ttft_ms and streamed belong to assistant.answer and no other event."""
    for event, specification in contract.events.items():
        optional = specification["optional"]
        if event == "assistant.answer":
            assert "ttft_ms" in optional
            assert "streamed" in optional
        else:
            assert "ttft_ms" not in optional, event
            assert "streamed" not in optional, event
