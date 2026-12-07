"""Contract loading and validation.

Loads the contract from contract/telemetry-events.json once at startup,
stores it in app.state, and provides validation for telemetry events.

A line is readable when it shares the contract's major version and is not from
a newer minor. A minor bump only adds optional fields, so an older line is a
subset of this catalogue; reading it keeps retained history visible across an
upgrade. A future minor still needs a conscious catalogue change.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TypedDict


class ContractError(ValueError):
    """Raised when a telemetry event fails contract validation."""


class _EventsDict(TypedDict):
    required: list[str]
    optional: list[str]


@dataclass(frozen=True)
class Contract:
    """Machine-readable telemetry contract."""

    version: str
    common_fields: list[str]
    components: list[str]
    events: dict[str, _EventsDict]
    forbidden_attribute_names: list[str]


DEFAULT_CONTRACT_PATH = (
    Path(__file__).resolve().parent.parent / "contract" / "telemetry-events.json"
)

_VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")


def load_contract(path: Path = DEFAULT_CONTRACT_PATH) -> Contract:
    """Load the contract from a JSON file."""
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return Contract(
        version=data["contract_version"],
        common_fields=data["common_fields"],
        components=data["components"],
        events=data["events"],
        forbidden_attribute_names=data["forbidden_attribute_names"],
    )


def validate_event(contract: Contract, line: Any) -> None:
    """Validate a telemetry event against the contract.

    Raises ContractError with the field name in the message on failure.
    """
    if not isinstance(line, Mapping):
        raise ContractError("event line must be a mapping")
    for field_name in contract.common_fields:
        if field_name not in line:
            raise ContractError(f"missing common field: {field_name}")
    _check_timestamp(line.get("timestamp"))
    # An older minor of this major is a subset of this catalogue, so it stays
    # readable: that is what keeps retained history visible across an upgrade.
    version = line.get("contract_version")
    if not _is_readable(version, contract.version):
        raise ContractError(
            f"contract version mismatch: {version} is not readable by "
            f"{contract.version}"
        )
    event_name = _check_event_name(contract, line.get("event"))
    attrs = line.get("attributes")
    if not isinstance(attrs, Mapping):
        raise ContractError("invalid field: attributes must be a mapping")
    if event_name is not None:
        _check_event_attributes(contract, event_name, attrs)
    for forbidden in contract.forbidden_attribute_names:
        if forbidden in line:
            raise ContractError(f"forbidden field present: {forbidden}")
        if forbidden in attrs:
            raise ContractError(f"forbidden attribute present: {forbidden}")


def _parse_version(raw: object) -> tuple[int, int, int]:
    """Parse a ``major.minor.patch`` version, refusing anything else.

    The refused value is not echoed: it is untrusted input, and the skip
    classifier matches message text to name the cause.
    """
    if not isinstance(raw, str) or _VERSION_PATTERN.fullmatch(raw) is None:
        raise ContractError("invalid contract version: expected major.minor.patch")
    major, minor, patch = raw.split(".")
    return int(major), int(minor), int(patch)


def _is_readable(line_version: object, console_version: str) -> bool:
    """Whether a line shares this major and is not from a newer minor.

    Patch differences never change what a reader may rely on, so they are
    accepted. A newer minor might carry fields this catalogue does not list, so
    it is refused until the console's copy is updated.
    """
    major, minor, _line_patch = _parse_version(line_version)
    console_major, console_minor, _console_patch = _parse_version(console_version)
    return major == console_major and minor <= console_minor


def _check_timestamp(raw_ts: object) -> None:
    """The timestamp must be an ISO string with a timezone offset."""
    if not isinstance(raw_ts, str):
        raise ContractError("invalid timestamp: timestamp must be an ISO format string")
    try:
        ts = datetime.fromisoformat(raw_ts)
    except (ValueError, TypeError):
        raise ContractError("invalid timestamp: unusable ISO format")
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ContractError("invalid timestamp: missing timezone offset")


def _check_event_name(contract: Contract, event_name: object) -> str | None:
    """An event, when present, must be a string from the catalogue."""
    if event_name is None:
        return None
    if not isinstance(event_name, str):
        raise ContractError("invalid field: event must be a string")
    if event_name not in contract.events:
        raise ContractError(f"unknown event: {event_name}")
    return event_name


def _check_event_attributes(
    contract: Contract, event_name: str, attrs: Mapping[Any, Any]
) -> None:
    """The event's required attributes are present and no others appear."""
    event_spec = contract.events[event_name]
    required = event_spec["required"]
    allowed = set(required) | set(event_spec["optional"])
    for req in required:
        if req not in attrs:
            raise ContractError(f"missing required attribute: {req}")
    for attr_name in attrs:
        if not isinstance(attr_name, str) or attr_name not in allowed:
            raise ContractError(f"attribute not allowed for {event_name}: {attr_name}")
