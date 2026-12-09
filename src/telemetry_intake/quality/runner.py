"""Run a set of rules, and the default ruleset."""

from collections.abc import Collection, Iterable, Sequence

from telemetry_intake.models import Clock, RawTelemetryEvent
from telemetry_intake.quality import rules as r
from telemetry_intake.quality.types import DQIssue, Rule, Severity

RULESET_VERSION = "dq-ruleset-v1"

# Illustrative: the real list would come from the device fleet registry.
DEFAULT_FIRMWARE_ALLOWLIST: frozenset[str] = frozenset({"4.1.0", "4.2.0", "4.2.1"})


def default_rules(
    clock: Clock, firmware_allowlist: Collection[str] = DEFAULT_FIRMWARE_ALLOWLIST
) -> tuple[Rule, ...]:
    return (
        # Plausibility: an ERROR nulls the value in the cleaned output.
        r.range_rule("hr_range", "heart_rate", 25, 250),
        r.range_rule("spo2_range", "blood_oxygen", 50, 100),
        r.range_rule("sleep_score_range", "sleep_score", 0, 100),
        r.range_rule("battery_range", "battery_level", 0.0, 1.0),
        # Completeness
        r.null_rule("hr_null", "heart_rate", severity=Severity.WARN),
        r.null_rule("spo2_null", "blood_oxygen", severity=Severity.WARN),
        r.null_rule("sleep_score_null", "sleep_score", severity=Severity.INFO),
        # Reliability and timeliness
        r.battery_low(0.2),
        r.timestamp_not_future(clock),
        r.not_late(clock),
        # Schema and fleet drift
        r.known_firmware(firmware_allowlist),
        r.no_unknown_fields(),
    )


def run_rules(event: RawTelemetryEvent, rules: Iterable[Rule]) -> tuple[DQIssue, ...]:
    """Apply every rule. A rule that raises becomes an issue; it never stops the intake."""
    issues: list[DQIssue] = []
    for rule in rules:
        try:
            findings = list(rule.check(event))
        except Exception as exc:  # noqa: BLE001 -- deliberate isolation boundary
            issues.append(
                DQIssue(
                    rule_id=rule.id,
                    rule_version=rule.version,
                    code="rule_execution_error",
                    field=None,
                    severity=Severity.WARN,
                    message=f"rule raised {type(exc).__name__}: {exc}",
                )
            )
            continue
        issues.extend(
            DQIssue(
                rule_id=rule.id,
                rule_version=rule.version,
                code=f.code,
                field=f.field,
                severity=f.severity,
                message=f.message,
                observed=f.observed,
            )
            for f in findings
        )
    return tuple(issues)


def unusable_fields(issues: Sequence[DQIssue]) -> frozenset[str]:
    """Fields with at least one ERROR issue."""
    return frozenset(i.field for i in issues if i.severity is Severity.ERROR and i.field)
