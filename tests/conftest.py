import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from telemetry_intake.models import RawTelemetryEvent

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

# One minute after the sample event, so the timeliness rules are quiet by default.
FIXED_NOW = datetime(2026, 7, 1, 8, 15, 22, tzinfo=UTC)


def fixed_clock() -> datetime:
    return FIXED_NOW


SAMPLE: dict[str, Any] = json.loads((EXAMPLES / "sample_event.json").read_text())


def payload(**overrides: Any) -> dict[str, Any]:
    """The sample payload with overrides. Pass ``field=DROP`` to remove a key."""
    data = {**SAMPLE, **overrides}
    return {k: v for k, v in data.items() if v is not DROP}


DROP = object()


def event(**overrides: Any) -> RawTelemetryEvent:
    return RawTelemetryEvent.model_validate_json(json.dumps(payload(**overrides)))


@pytest.fixture
def sample_payload() -> dict[str, Any]:
    return payload()
