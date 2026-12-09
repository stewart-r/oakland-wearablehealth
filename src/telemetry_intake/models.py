"""Data models for the raw event and the cleaned vital signs.

The raw model is the *structural contract* only: identity, time and shape.
It deliberately carries no plausibility ranges. "Is a heart rate of 900
believable?" is a data-quality question (see ``quality/``), not a schema
question, so an implausible value never sends an event to the DLQ.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class StressLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RawTelemetryEvent(BaseModel):
    """Structural contract for an inbound telemetry event.

    - ``strict=True``: no silent coercion (``"132"`` is not an int, a bool is
      not an int, a naive or space-separated timestamp is rejected).
    - ``extra="allow"``: a firmware that adds a new field is not dead-lettered;
      the ``unknown_fields`` DQ rule flags it instead.
    - Identity and event time are required. Metrics are optional: a missing
      metric is a quality issue, not a structural one.
    """

    model_config = ConfigDict(strict=True, extra="allow", frozen=True)

    device_id: str = Field(pattern=r"^WH-\d+$")
    user_id: str = Field(pattern=r"^U-\d+$")
    event_timestamp: AwareDatetime

    heart_rate: int | None = None
    blood_oxygen: int | None = None
    sleep_score: int | None = None
    stress_level: StressLevel | None = None
    firmware_version: str | None = None
    battery_level: float | None = None


# Fields whose values a DQ rule may declare unusable (ERROR severity). An
# unusable value is set to null in the cleaned output.
NULLABLE_METRIC_FIELDS: frozenset[str] = frozenset(
    {"heart_rate", "blood_oxygen", "sleep_score", "stress_level", "battery_level"}
)


class VitalSigns(BaseModel):
    """Cleaned physiological signals: the classifier's only input."""

    model_config = ConfigDict(frozen=True)

    heart_rate: int | None = None
    blood_oxygen: int | None = None
    sleep_score: int | None = None
    stress_level: StressLevel | None = None


def clean_vitals(event: RawTelemetryEvent, unusable: frozenset[str]) -> VitalSigns:
    """Copy the vitals from the event, nulling any field DQ declared unusable."""
    return VitalSigns(
        **{
            name: None if name in unusable else getattr(event, name)
            for name in VitalSigns.model_fields
        }
    )
