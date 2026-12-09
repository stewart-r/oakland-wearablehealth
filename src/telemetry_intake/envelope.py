"""The analytics record: cleaned event + quality + classification, in an envelope.

``build_record`` is a pure function of its arguments. The clock and the
pseudonymiser are passed in, so tests can pin every byte of the output.

To extend: add a field (optional where possible) and bump ``SCHEMA_VERSION``.
Downstream consumers branch on ``envelope.schema_version``.
"""

import hashlib
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict

from telemetry_intake.classification import Classification
from telemetry_intake.models import RawTelemetryEvent, VitalSigns
from telemetry_intake.pseudonymise import Pseudonymiser
from telemetry_intake.quality import DQIssue, Severity

SCHEMA_VERSION = "analytics-record-v1"

_Frozen = ConfigDict(frozen=True)


class Envelope(BaseModel):
    """Lineage and provenance: enough to reproduce or re-process this record."""

    model_config = _Frozen

    schema_version: str
    record_id: str  # deterministic, so it doubles as an idempotency / dedupe key
    source: str
    ingested_at: AwareDatetime
    processed_at: AwareDatetime
    intake_version: str
    validator_version: str
    ruleset_version: str
    classifier_version: str
    context_profile_id: str
    pseudonymisation_scheme: str


class Subject(BaseModel):
    model_config = _Frozen

    user_key: str
    device_key: str


class EventInfo(BaseModel):
    model_config = _Frozen

    event_timestamp: AwareDatetime
    event_date: date  # partition key (UTC)
    firmware_version: str | None
    battery_level: float | None


class Quality(BaseModel):
    model_config = _Frozen

    status: Literal["clean", "flagged"]  # flagged = at least one WARN or ERROR
    issues: tuple[DQIssue, ...]
    nulled_fields: tuple[str, ...]


class AnalyticsRecord(BaseModel):
    model_config = _Frozen

    envelope: Envelope
    subject: Subject
    event: EventInfo
    metrics: VitalSigns
    quality: Quality
    classification: Classification


def make_record_id(device_key: str, event_timestamp: datetime) -> str:
    # Built from the *pseudonymised* device key, never the raw id. Otherwise
    # the record id would leak the device id to a brute-force attack.
    return hashlib.sha256(f"{device_key}|{event_timestamp.isoformat()}".encode()).hexdigest()[:32]


def build_record(
    *,
    event: RawTelemetryEvent,
    issues: Sequence[DQIssue],
    nulled_fields: frozenset[str],
    metrics: VitalSigns,
    classification: Classification,
    pseudonymiser: Pseudonymiser,
    source: str,
    ingested_at: datetime,
    processed_at: datetime,
    intake_version: str,
    validator_version: str,
    ruleset_version: str,
) -> AnalyticsRecord:
    device_key = pseudonymiser.pseudonymise(event.device_id)
    # Normalise to UTC so that partitioning and dedupe don't depend on the device's offset.
    event_ts = event.event_timestamp.astimezone(UTC)
    flagged = any(i.severity in (Severity.WARN, Severity.ERROR) for i in issues)

    return AnalyticsRecord(
        envelope=Envelope(
            schema_version=SCHEMA_VERSION,
            record_id=make_record_id(device_key, event_ts),
            source=source,
            ingested_at=ingested_at,
            processed_at=processed_at,
            intake_version=intake_version,
            validator_version=validator_version,
            ruleset_version=ruleset_version,
            classifier_version=classification.classifier_version,
            context_profile_id=classification.context_profile_id,
            pseudonymisation_scheme=pseudonymiser.scheme,
        ),
        subject=Subject(
            user_key=pseudonymiser.pseudonymise(event.user_id),
            device_key=device_key,
        ),
        event=EventInfo(
            event_timestamp=event_ts,
            event_date=event_ts.date(),
            firmware_version=event.firmware_version,
            battery_level=None if "battery_level" in nulled_fields else event.battery_level,
        ),
        metrics=metrics,
        quality=Quality(
            status="flagged" if flagged else "clean",
            issues=tuple(issues),
            nulled_fields=tuple(sorted(nulled_fields)),
        ),
        classification=classification,
    )
