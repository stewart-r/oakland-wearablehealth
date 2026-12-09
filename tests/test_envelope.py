"""The envelope builder and pseudonymiser, tested on their own."""

import json

from conftest import FIXED_NOW, event
from telemetry_intake.classification import ClassificationContext, ThresholdClassifierV1, Thresholds
from telemetry_intake.envelope import SCHEMA_VERSION, build_record, make_record_id
from telemetry_intake.models import clean_vitals
from telemetry_intake.pseudonymise import SaltedSha256Pseudonymiser
from telemetry_intake.quality import Severity
from telemetry_intake.quality.types import DQIssue

PSEUDO = SaltedSha256Pseudonymiser("test-salt")
CTX = ClassificationContext(thresholds=Thresholds(), profile_id="p")


def build(ev=None, issues=(), nulled=frozenset(), pseudonymiser=PSEUDO):
    ev = ev or event()
    metrics = clean_vitals(ev, nulled)
    return build_record(
        event=ev,
        issues=issues,
        nulled_fields=nulled,
        metrics=metrics,
        classification=ThresholdClassifierV1()(metrics, CTX),
        pseudonymiser=pseudonymiser,
        source="test",
        ingested_at=FIXED_NOW,
        processed_at=FIXED_NOW,
        intake_version="t",
        validator_version="t",
        ruleset_version="t",
    )


def issue(severity: Severity, field="battery_level") -> DQIssue:
    return DQIssue(rule_id="r", rule_version="1", code="c", field=field, severity=severity, message="m")


# ---- pseudonymiser (placeholder) ----


def test_pseudonymiser_is_deterministic_and_salt_dependent():
    assert PSEUDO.pseudonymise("U-10492") == PSEUDO.pseudonymise("U-10492")
    assert PSEUDO.pseudonymise("U-10492") != SaltedSha256Pseudonymiser("other").pseudonymise("U-10492")
    assert PSEUDO.pseudonymise("U-10492") != PSEUDO.pseudonymise("U-10493")


def test_salt_is_not_shown_in_repr():
    assert "test-salt" not in repr(PSEUDO)


def test_raw_identifiers_never_appear_in_output():
    dumped = build().model_dump_json()
    assert "U-10492" not in dumped
    assert "WH-98234" not in dumped
    assert "10492" not in dumped and "98234" not in dumped


def test_scheme_is_stamped_for_later_reprocessing():
    assert build().envelope.pseudonymisation_scheme == "salted-sha256-placeholder-v0"


# ---- envelope ----


def test_record_id_is_deterministic_and_timezone_invariant():
    utc = build(event(event_timestamp="2026-07-01T08:14:22Z"))
    bst = build(event(event_timestamp="2026-07-01T09:14:22+01:00"))
    assert utc.envelope.record_id == build().envelope.record_id
    assert utc.envelope.record_id == bst.envelope.record_id
    assert bst.event.event_timestamp.utcoffset().total_seconds() == 0


def test_record_id_is_derived_from_pseudonymised_key():
    rec = build()
    assert rec.envelope.record_id == make_record_id(rec.subject.device_key, rec.event.event_timestamp)


def test_event_date_is_utc_partition():
    rec = build(event(event_timestamp="2026-07-02T00:30:00+02:00"))
    assert rec.event.event_date.isoformat() == "2026-07-01"


def test_versions_and_lineage_present():
    env = build().envelope
    assert env.schema_version == SCHEMA_VERSION
    assert env.classifier_version == "threshold-v1.0.0"
    assert env.context_profile_id == "p"


# ---- quality block ----


def test_status_clean_when_only_info():
    assert build(issues=(issue(Severity.INFO),)).quality.status == "clean"
    assert build(issues=()).quality.status == "clean"


def test_status_flagged_on_warn_or_error():
    assert build(issues=(issue(Severity.WARN),)).quality.status == "flagged"
    assert build(issues=(issue(Severity.ERROR),)).quality.status == "flagged"


def test_nulled_fields_are_null_in_output():
    rec = build(event(heart_rate=900, battery_level=7.0), nulled=frozenset({"heart_rate", "battery_level"}))
    assert rec.metrics.heart_rate is None
    assert rec.event.battery_level is None
    assert rec.quality.nulled_fields == ("battery_level", "heart_rate")


def test_record_serialises_to_plain_json():
    data = json.loads(build().model_dump_json())
    assert data["classification"]["level"] == "warning"
    assert set(data) == {"envelope", "subject", "event", "metrics", "quality", "classification"}
