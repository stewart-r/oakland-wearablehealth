"""Structural gate: can we trust what this event *is*?

``validate`` never raises. It returns ``Valid`` or ``Invalid``, and ``Invalid``
carries a ``DeadLetter`` ready to be written to the DLQ.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from telemetry_intake.models import RawTelemetryEvent

VALIDATOR_VERSION = "raw-telemetry-schema-v1"

DeadLetterReason = Literal[
    "malformed_json", "not_an_object", "schema_violation", "processing_error"
]


class DeadLetter(BaseModel):
    """What goes to the DLQ.

    NOTE: ``raw_payload`` contains raw user and device identifiers and health
    data. The DLQ needs the same access control and retention policy as the
    raw (bronze) layer.
    """

    model_config = ConfigDict(frozen=True)

    reason: DeadLetterReason
    errors: tuple[dict[str, Any], ...]
    raw_payload: str
    received_at: AwareDatetime
    validator_version: str = VALIDATOR_VERSION


@dataclass(frozen=True)
class Valid:
    event: RawTelemetryEvent


@dataclass(frozen=True)
class Invalid:
    dead_letter: DeadLetter


RawInput = bytes | str | Mapping[str, Any]


def _to_text(raw: RawInput) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        return raw
    # Validate dicts through the JSON path as well, so that strict mode
    # behaves the same as it would for bytes arriving from a broker.
    return json.dumps(raw, default=str)


def validate(raw: RawInput, *, received_at: datetime) -> Valid | Invalid:
    text = _to_text(raw)

    def dead(reason: DeadLetterReason, errors: list[dict[str, Any]]) -> Invalid:
        return Invalid(
            DeadLetter(
                reason=reason,
                errors=tuple(errors),
                raw_payload=text,
                received_at=received_at,
            )
        )

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        return dead("malformed_json", [{"type": "json_invalid", "msg": str(exc)}])

    if not isinstance(parsed, dict):
        return dead(
            "not_an_object",
            [{"type": "not_an_object", "msg": f"expected object, got {type(parsed).__name__}"}],
        )

    try:
        return Valid(RawTelemetryEvent.model_validate_json(text))
    except ValidationError as exc:
        # Round-trip through JSON so the error list is always serialisable.
        return dead("schema_violation", json.loads(exc.json(include_url=False)))
