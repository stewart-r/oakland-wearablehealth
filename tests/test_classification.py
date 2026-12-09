"""The classifier is a pure function of (metrics, context): test it with no other part of the intake."""

import pytest

from telemetry_intake.classification import (
    ActivityState,
    ClassificationContext,
    Level,
    StaticContextProvider,
    ThresholdClassifierV1,
    Thresholds,
    get_classifier,
)
from telemetry_intake.models import StressLevel, VitalSigns

classify = ThresholdClassifierV1()
DEFAULT_CTX = ClassificationContext(thresholds=Thresholds(), profile_id="test-default")


def level(ctx=DEFAULT_CTX, **vitals) -> Level:
    return classify(VitalSigns(**vitals), ctx).level


# ---- boundary tables, one signal at a time ----


@pytest.mark.parametrize(
    ("spo2", "expected"),
    [(100, Level.NORMAL), (94, Level.NORMAL), (93, Level.WARNING), (90, Level.WARNING),
     (89, Level.CRITICAL), (70, Level.CRITICAL)],
)
def test_spo2_bands(spo2, expected):
    assert level(blood_oxygen=spo2) is expected


@pytest.mark.parametrize(
    ("hr", "expected"),
    [(39, Level.CRITICAL), (40, Level.WARNING), (49, Level.WARNING), (50, Level.NORMAL),
     (72, Level.NORMAL), (120, Level.NORMAL), (121, Level.WARNING), (150, Level.WARNING),
     (151, Level.CRITICAL)],
)
def test_heart_rate_bands(hr, expected):
    assert level(heart_rate=hr) is expected


@pytest.mark.parametrize(
    ("stress", "expected"),
    [(StressLevel.LOW, Level.NORMAL), (StressLevel.MEDIUM, Level.NORMAL), (StressLevel.HIGH, Level.WARNING)],
)
def test_stress_bands(stress, expected):
    assert level(stress_level=stress) is expected


# ---- combining signals ----


def test_final_level_is_the_worst_signal():
    assert level(heart_rate=72, blood_oxygen=88, stress_level=StressLevel.LOW) is Level.CRITICAL


def test_sample_event_is_warning_with_three_reasons():
    out = classify(VitalSigns(heart_rate=132, blood_oxygen=91, stress_level=StressLevel.HIGH), DEFAULT_CTX)
    assert out.level is Level.WARNING
    assert [r.code for r in out.reasons] == ["spo2_low", "hr_elevated", "stress_high"]
    assert out.evaluated_signals == ("blood_oxygen", "heart_rate", "stress_level")


# ---- "normal" must not hide "no data" ----


def test_no_signals_is_normal_but_says_nothing_was_evaluated():
    out = classify(VitalSigns(), DEFAULT_CTX)
    assert out.level is Level.NORMAL
    assert out.evaluated_signals == ()


def test_sleep_score_is_not_a_classification_signal():
    assert classify(VitalSigns(sleep_score=5), DEFAULT_CTX).evaluated_signals == ()


# ---- context is injected, not hard-coded ----


def test_thresholds_come_from_the_context():
    athlete = ClassificationContext(
        thresholds=Thresholds(hr_warning_above=170, hr_critical_above=195), profile_id="cohort-athlete"
    )
    assert level(heart_rate=160) is Level.CRITICAL
    assert level(athlete, heart_rate=160) is Level.NORMAL
    assert classify(VitalSigns(heart_rate=160), athlete).context_profile_id == "cohort-athlete"


def test_stress_levels_are_configurable():
    strict = ClassificationContext(
        thresholds=Thresholds(stress_warning_levels=frozenset({StressLevel.MEDIUM, StressLevel.HIGH})),
        profile_id="strict",
    )
    assert level(strict, stress_level=StressLevel.MEDIUM) is Level.WARNING


def test_missing_context_is_reported():
    assert classify(VitalSigns(), DEFAULT_CTX).context_missing == (
        "user_baseline", "activity_state", "recent_window", "clinical_flags",
    )
    partial = DEFAULT_CTX.model_copy(update={"activity_state": ActivityState.EXERCISE})
    assert "activity_state" not in classify(VitalSigns(), partial).context_missing


def test_static_provider_stub_gives_population_defaults():
    from conftest import event

    ctx = StaticContextProvider().context_for(event())
    assert ctx.thresholds == Thresholds()
    assert ctx.profile_id == "population-default-v1"


# ---- properties ----


def test_lower_spo2_never_lowers_severity():
    ranks = [level(blood_oxygen=s).rank for s in range(100, 49, -1)]
    assert ranks == sorted(ranks)


def test_heart_rate_further_from_normal_never_lowers_severity():
    up = [level(heart_rate=h).rank for h in range(85, 251)]
    down = [level(heart_rate=h).rank for h in range(85, 24, -1)]
    assert up == sorted(up)
    assert down == sorted(down)


def test_classifier_is_deterministic():
    v = VitalSigns(heart_rate=132, blood_oxygen=91, stress_level=StressLevel.HIGH)
    assert classify(v, DEFAULT_CTX) == classify(v, DEFAULT_CTX)


# ---- registry / versioning ----


def test_registry_resolves_default_and_rejects_unknown():
    assert get_classifier().version == "threshold-v1.0.0"
    with pytest.raises(KeyError, match="unknown classifier"):
        get_classifier("nope")
