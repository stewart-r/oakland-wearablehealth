"""Each DQ rule tested on its own; then the runner."""

from datetime import timedelta

import pytest

from conftest import DROP, FIXED_NOW, event, fixed_clock
from telemetry_intake.quality import Rule, Severity, default_rules, run_rules, unusable_fields
from telemetry_intake.quality import rules as r


def findings(rule: Rule, **overrides):
    return list(rule.check(event(**overrides)))


# ---- range_rule ----


@pytest.mark.parametrize(
    ("value", "flagged"),
    [(24, True), (25, False), (132, False), (250, False), (251, True), (900, True), (None, False)],
)
def test_range_rule_boundaries(value, flagged):
    rule = r.range_rule("hr_range", "heart_rate", 25, 250)
    out = findings(rule, heart_rate=value)
    assert bool(out) is flagged
    if flagged:
        assert out[0].severity is Severity.ERROR
        assert out[0].code == "out_of_range"
        assert out[0].observed == value


# ---- null_rule ----


def test_null_rule_tells_null_from_absent():
    rule = r.null_rule("sleep_score_null", "sleep_score", severity=Severity.INFO)
    assert [f.code for f in findings(rule, sleep_score=None)] == ["null"]
    assert [f.code for f in findings(rule, sleep_score=DROP)] == ["absent"]
    assert findings(rule, sleep_score=80) == []


# ---- battery_low ----


@pytest.mark.parametrize(("level", "flagged"), [(0.18, True), (0.0, True), (0.2, False), (0.9, False), (None, False)])
def test_battery_low(level, flagged):
    out = findings(r.battery_low(0.2), battery_level=level)
    assert bool(out) is flagged
    if flagged:
        assert out[0].severity is Severity.WARN


# ---- timeliness (fixed clock injected) ----


def ts(delta: timedelta) -> str:
    return (FIXED_NOW + delta).isoformat()


@pytest.mark.parametrize(
    ("delta", "flagged"),
    [(timedelta(minutes=5), False), (timedelta(minutes=5, seconds=1), True), (timedelta(days=-1), False)],
)
def test_timestamp_not_future(delta, flagged):
    rule = r.timestamp_not_future(fixed_clock, tolerance=timedelta(minutes=5))
    assert bool(findings(rule, event_timestamp=ts(delta))) is flagged


@pytest.mark.parametrize(
    ("delta", "flagged"),
    [(timedelta(days=-7), False), (timedelta(days=-7, seconds=-1), True), (timedelta(minutes=1), False)],
)
def test_not_late(delta, flagged):
    rule = r.not_late(fixed_clock, max_age=timedelta(days=7))
    out = findings(rule, event_timestamp=ts(delta))
    assert bool(out) is flagged
    if flagged:
        assert out[0].severity is Severity.WARN


# ---- fleet / schema drift ----


def test_known_firmware():
    rule = r.known_firmware({"4.2.1"})
    assert findings(rule) == []
    assert [f.code for f in findings(rule, firmware_version="3.9.0")] == ["unknown_firmware"]
    assert [f.code for f in findings(rule, firmware_version=DROP)] == ["absent"]


def test_no_unknown_fields():
    rule = r.no_unknown_fields()
    assert findings(rule) == []
    out = findings(rule, skin_temp_c=36.4, ambient_lux=120)
    assert out[0].observed == ["ambient_lux", "skin_temp_c"]
    assert out[0].severity is Severity.INFO


# ---- runner ----


def test_runner_stamps_rule_identity():
    issues = run_rules(event(heart_rate=900), [r.range_rule("hr_range", "heart_rate", 25, 250, version="7")])
    assert len(issues) == 1
    assert (issues[0].rule_id, issues[0].rule_version) == ("hr_range", "7")


def test_runner_isolates_a_failing_rule():
    def boom(_event):
        raise ZeroDivisionError("bad rule")

    broken = Rule("broken", "1", "always raises", boom)
    issues = run_rules(event(heart_rate=900), [broken, r.range_rule("hr_range", "heart_rate", 25, 250)])
    assert [(i.rule_id, i.code) for i in issues] == [
        ("broken", "rule_execution_error"),
        ("hr_range", "out_of_range"),
    ]


def test_custom_rule_is_just_a_function():
    def night_owl(e):
        if e.event_timestamp.hour < 5:
            yield r.Finding("unusual_hour", "event_timestamp", Severity.INFO, "event before 05:00")

    rule = Rule("night_owl", "1", "flags pre-dawn events", night_owl)
    assert run_rules(event(event_timestamp="2026-07-01T03:00:00Z"), [rule])[0].code == "unusual_hour"
    assert run_rules(event(), [rule]) == ()


def test_unusable_fields_only_counts_errors():
    issues = run_rules(event(heart_rate=900, battery_level=0.1), default_rules(fixed_clock))
    assert unusable_fields(issues) == {"heart_rate"}


def test_default_ruleset_on_sample():
    issues = run_rules(event(), default_rules(fixed_clock))
    assert {(i.rule_id, i.severity) for i in issues} == {
        ("sleep_score_null", Severity.INFO),
        ("battery_low", Severity.WARN),
    }
