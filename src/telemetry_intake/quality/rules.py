"""Data-quality rules.

Each rule is pure and independent. Parameterised rules are built by factory
functions (closures), so a threshold, clock or allowlist is injected rather
than read from global state. That keeps every rule testable on its own with
a fixed clock.

All thresholds here are ILLUSTRATIVE and would need agreeing with the
device and clinical teams.
"""

from collections.abc import Collection, Iterator
from datetime import timedelta

from telemetry_intake.models import Clock, RawTelemetryEvent
from telemetry_intake.quality.types import Finding, Rule, Severity


def range_rule(
    rule_id: str,
    field: str,
    lo: float,
    hi: float,
    *,
    severity: Severity = Severity.ERROR,
    version: str = "1",
) -> Rule:
    """Flag a value outside [lo, hi]. Nulls are skipped: ``null_rule`` covers those."""

    def check(event: RawTelemetryEvent) -> Iterator[Finding]:
        value = getattr(event, field)
        if value is not None and not (lo <= value <= hi):
            yield Finding(
                code="out_of_range",
                field=field,
                severity=severity,
                message=f"{field}={value} outside plausible range [{lo}, {hi}]",
                observed=value,
            )

    return Rule(rule_id, version, f"{field} within [{lo}, {hi}]", check)


def null_rule(
    rule_id: str,
    field: str,
    *,
    severity: Severity,
    version: str = "1",
) -> Rule:
    """Flag a missing metric. Tells an explicit ``null`` apart from an absent key."""

    def check(event: RawTelemetryEvent) -> Iterator[Finding]:
        if getattr(event, field) is None:
            absent = field not in event.model_fields_set
            yield Finding(
                code="absent" if absent else "null",
                field=field,
                severity=severity,
                message=f"{field} is {'absent' if absent else 'null'}",
            )

    return Rule(rule_id, version, f"{field} present and non-null", check)


def battery_low(threshold: float = 0.2, *, version: str = "1") -> Rule:
    """A low battery can degrade optical (PPG) sensor readings: keep the value, flag it."""

    def check(event: RawTelemetryEvent) -> Iterator[Finding]:
        level = event.battery_level
        if level is not None and 0 <= level < threshold:
            yield Finding(
                code="battery_low",
                field="battery_level",
                severity=Severity.WARN,
                message=f"battery {level:.0%} below {threshold:.0%}; sensor readings may be less reliable",
                observed=level,
            )

    return Rule("battery_low", version, f"battery_level >= {threshold}", check)


def timestamp_not_future(
    clock: Clock, tolerance: timedelta = timedelta(minutes=5), *, version: str = "1"
) -> Rule:
    """A future event time usually means device clock skew."""

    def check(event: RawTelemetryEvent) -> Iterator[Finding]:
        skew = event.event_timestamp - clock()
        if skew > tolerance:
            yield Finding(
                code="future_timestamp",
                field="event_timestamp",
                severity=Severity.ERROR,
                message=f"event_timestamp is {skew} ahead of processing time",
                observed=event.event_timestamp.isoformat(),
            )

    return Rule("timestamp_future", version, f"event_timestamp <= now + {tolerance}", check)


def not_late(clock: Clock, max_age: timedelta = timedelta(days=7), *, version: str = "1") -> Rule:
    """A late event (e.g. a device sync after a week offline) is kept but flagged."""

    def check(event: RawTelemetryEvent) -> Iterator[Finding]:
        age = clock() - event.event_timestamp
        if age > max_age:
            yield Finding(
                code="late_arrival",
                field="event_timestamp",
                severity=Severity.WARN,
                message=f"event arrived {age} after it occurred (limit {max_age})",
                observed=event.event_timestamp.isoformat(),
            )

    return Rule("late_arrival", version, f"event age <= {max_age}", check)


def known_firmware(allowlist: Collection[str], *, version: str = "1") -> Rule:
    def check(event: RawTelemetryEvent) -> Iterator[Finding]:
        fw = event.firmware_version
        if fw is None:
            yield Finding("absent", "firmware_version", Severity.WARN, "firmware_version missing")
        elif fw not in allowlist:
            yield Finding(
                code="unknown_firmware",
                field="firmware_version",
                severity=Severity.WARN,
                message=f"firmware {fw} not in the supported list",
                observed=fw,
            )

    return Rule("firmware_known", version, "firmware_version in supported list", check)


def no_unknown_fields(*, version: str = "1") -> Rule:
    """Fields outside the schema are kept in the raw layer; flag them so schema drift is visible."""

    def check(event: RawTelemetryEvent) -> Iterator[Finding]:
        extras = sorted(event.model_extra or {})
        if extras:
            yield Finding(
                code="unknown_fields",
                field=None,
                severity=Severity.INFO,
                message=f"fields not in schema: {', '.join(extras)}",
                observed=extras,
            )

    return Rule("unknown_fields", version, "no fields outside the schema", check)
