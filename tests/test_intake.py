"""End to end through TelemetryIntake, with collaborators swapped in."""

import hashlib
import json
from dataclasses import replace

from conftest import EXAMPLES, FIXED_NOW, fixed_clock, payload
from telemetry_intake import Admitted, DeadLettered, TelemetryIntake
from telemetry_intake.classification import (
    ActivityState,
    Classification,
    ClassificationContext,
    Level,
    Thresholds,
)
from telemetry_intake.quality import Rule, Severity
from telemetry_intake.quality.types import Finding

SALT = "test-salt"


def intake(**changes) -> TelemetryIntake:
    return replace(TelemetryIntake.default(salt=SALT, clock=fixed_clock), **changes)


def sha(v: str) -> str:
    return hashlib.sha256(f"{SALT}{v}".encode()).hexdigest()


def test_golden_sample_record():
    result = intake().admit((EXAMPLES / "sample_event.json").read_bytes())
    assert isinstance(result, Admitted)
    rec = json.loads(result.record.model_dump_json())

    env = rec.pop("envelope")
    assert env["ingested_at"] == env["processed_at"] == "2026-07-01T08:15:22Z"
    assert env["ruleset_version"] == "dq-ruleset-v1"
    assert env["classifier_version"] == "threshold-v1.0.0"
    assert env["context_profile_id"] == "population-default-v1"

    assert rec == {
        "subject": {"user_key": sha("U-10492"), "device_key": sha("WH-98234")},
        "event": {
            "event_timestamp": "2026-07-01T08:14:22Z",
            "event_date": "2026-07-01",
            "firmware_version": "4.2.1",
            "battery_level": 0.18,
        },
        "metrics": {"heart_rate": 132, "blood_oxygen": 91, "sleep_score": None, "stress_level": "high"},
        "quality": {
            "status": "flagged",
            "nulled_fields": [],
            "issues": [
                {"rule_id": "sleep_score_null", "rule_version": "1", "code": "null", "field": "sleep_score",
                 "severity": "info", "message": "sleep_score is null", "observed": None},
                {"rule_id": "battery_low", "rule_version": "1", "code": "battery_low", "field": "battery_level",
                 "severity": "warn",
                 "message": "battery 18% below 20%; sensor readings may be less reliable", "observed": 0.18},
            ],
        },
        "classification": {
            "level": "warning",
            "reasons": [
                {"code": "spo2_low", "signal": "blood_oxygen", "level": "warning", "observed": 91, "threshold": "<94"},
                {"code": "hr_elevated", "signal": "heart_rate", "level": "warning", "observed": 132,
                 "threshold": ">120"},
                {"code": "stress_high", "signal": "stress_level", "level": "warning", "observed": "high",
                 "threshold": "in {high}"},
            ],
            "evaluated_signals": ["blood_oxygen", "heart_rate", "stress_level"],
            "classifier_version": "threshold-v1.0.0",
            "context_profile_id": "population-default-v1",
            "context_missing": ["user_baseline", "activity_state", "recent_window", "clinical_flags"],
        },
    }


def test_structurally_bad_examples_are_dead_lettered():
    for name in ("dlq_missing_user_id.json", "dlq_wrong_types.json"):
        result = intake().admit((EXAMPLES / name).read_bytes())
        assert isinstance(result, DeadLettered), name
        assert result.dead_letter.reason == "schema_violation"


def test_impossible_value_is_nulled_and_does_not_drive_classification():
    result = intake().admit((EXAMPLES / "flagged_impossible_values.json").read_bytes())
    assert isinstance(result, Admitted)
    rec = result.record
    assert rec.metrics.heart_rate is None  # 900 was nulled, not classified as "critical high HR"
    assert rec.quality.nulled_fields == ("heart_rate",)
    assert [r.code for r in rec.classification.reasons] == ["spo2_critical_low"]  # other signals still count
    assert rec.classification.level is Level.CRITICAL
    assert {i.rule_id for i in rec.quality.issues} == {"hr_range", "firmware_known", "unknown_fields"}


def test_broker_receive_time_is_respected():
    received = FIXED_NOW.replace(minute=0)
    rec = intake().admit(payload(), ingested_at=received).record
    assert rec.envelope.ingested_at == received
    assert rec.envelope.processed_at == FIXED_NOW


def test_late_event_with_real_clock_is_flagged_not_dropped():
    late = intake(rules=TelemetryIntake.default(salt=SALT, clock=lambda: FIXED_NOW.replace(month=12)).rules)
    rec = late.admit(payload()).record
    assert "late_arrival" in {i.rule_id for i in rec.quality.issues}


# ---- injection seams ----


def test_custom_rules_are_injected():
    def always(e):
        yield Finding("custom", None, Severity.WARN, "custom finding")

    rec = intake(rules=[Rule("custom_rule", "1", "always fires", always)]).admit(payload()).record
    assert [i.rule_id for i in rec.quality.issues] == ["custom_rule"]


def test_custom_context_provider_is_injected():
    class ExerciseAwareProvider:
        def context_for(self, event):
            return ClassificationContext(
                thresholds=Thresholds(hr_warning_above=170, hr_critical_above=195),
                profile_id="exercise-v0",
                activity_state=ActivityState.EXERCISE,
            )

    rec = intake(context_provider=ExerciseAwareProvider()).admit(payload()).record
    assert "hr_elevated" not in [r.code for r in rec.classification.reasons]
    assert rec.envelope.context_profile_id == "exercise-v0"
    assert "activity_state" not in rec.classification.context_missing


def test_custom_classifier_strategy_is_injected():
    class AlwaysCritical:
        version = "always-critical-test"

        def __call__(self, metrics, ctx):
            return Classification(
                level=Level.CRITICAL, reasons=(), evaluated_signals=(), classifier_version=self.version,
                context_profile_id=ctx.profile_id, context_missing=ctx.missing_parts(),
            )

    rec = intake(classifier=AlwaysCritical()).admit(payload()).record
    assert rec.classification.level is Level.CRITICAL
    assert rec.envelope.classifier_version == "always-critical-test"


def test_failure_after_validation_dead_letters_instead_of_losing_the_event():
    class BrokenProvider:
        def context_for(self, event):
            raise RuntimeError("feature store unavailable")

    result = intake(context_provider=BrokenProvider()).admit(payload())
    assert isinstance(result, DeadLettered)
    assert result.dead_letter.reason == "processing_error"
    assert json.loads(result.dead_letter.raw_payload)["user_id"] == "U-10492"
