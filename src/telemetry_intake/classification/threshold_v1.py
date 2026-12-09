"""Default strategy: independent fixed thresholds per signal, final level = max.

Pure: the output depends only on (metrics, ctx). The thresholds come from the
context, not from this module, so the same strategy serves different
threshold profiles.

Known limitations, which are reasons for a v2 rather than bugs:
  - It ignores ctx.activity_state. An activity-aware strategy would, for
    example, relax the HR bands during EXERCISE and tighten them during SLEEP.
  - It ignores ctx.user_baseline. A ``baseline_relative_v1`` strategy would
    judge the change from the user's own resting HR or usual SpO2.
  - It ignores ctx.recent_window, so a single spike and a sustained trend
    look the same.
  - Signals are judged independently. A combination rule (e.g. raised HR
    with low SpO2) would be a separate, clinically reviewed strategy.
New strategies sit beside this one in the registry. They can run in shadow
mode and be compared on the same events before being promoted.

This output is a triage label for analytics and routing, not a diagnosis.
"""

from dataclasses import dataclass

from telemetry_intake.classification.types import (
    Classification,
    ClassificationContext,
    Level,
    Reason,
    Thresholds,
    max_level,
)
from telemetry_intake.models import VitalSigns


def _spo2(value: int, t: Thresholds) -> Reason | None:
    if value < t.spo2_critical_below:
        return Reason(code="spo2_critical_low", signal="blood_oxygen", level=Level.CRITICAL,
                      observed=value, threshold=f"<{t.spo2_critical_below}")
    if value < t.spo2_warning_below:
        return Reason(code="spo2_low", signal="blood_oxygen", level=Level.WARNING,
                      observed=value, threshold=f"<{t.spo2_warning_below}")
    return None


def _heart_rate(value: int, t: Thresholds) -> Reason | None:
    if value > t.hr_critical_above:
        return Reason(code="hr_critical_high", signal="heart_rate", level=Level.CRITICAL,
                      observed=value, threshold=f">{t.hr_critical_above}")
    if value < t.hr_critical_below:
        return Reason(code="hr_critical_low", signal="heart_rate", level=Level.CRITICAL,
                      observed=value, threshold=f"<{t.hr_critical_below}")
    if value > t.hr_warning_above:
        return Reason(code="hr_elevated", signal="heart_rate", level=Level.WARNING,
                      observed=value, threshold=f">{t.hr_warning_above}")
    if value < t.hr_warning_below:
        return Reason(code="hr_low", signal="heart_rate", level=Level.WARNING,
                      observed=value, threshold=f"<{t.hr_warning_below}")
    return None


def _stress(value: str, t: Thresholds) -> Reason | None:
    if value in t.stress_warning_levels:
        allowed = ",".join(sorted(t.stress_warning_levels))
        return Reason(code=f"stress_{value}", signal="stress_level", level=Level.WARNING,
                      observed=value, threshold=f"in {{{allowed}}}")
    return None


@dataclass(frozen=True)
class ThresholdClassifierV1:
    version: str = "threshold-v1.0.0"

    def __call__(self, metrics: VitalSigns, ctx: ClassificationContext) -> Classification:
        t = ctx.thresholds
        evaluated: list[str] = []
        reasons: list[Reason] = []

        checks = (
            ("blood_oxygen", metrics.blood_oxygen, _spo2),
            ("heart_rate", metrics.heart_rate, _heart_rate),
            ("stress_level", metrics.stress_level, _stress),
        )
        for signal, value, judge in checks:
            if value is None:
                continue
            evaluated.append(signal)
            if (reason := judge(value, t)) is not None:
                reasons.append(reason)

        return Classification(
            level=max_level([r.level for r in reasons]),
            reasons=tuple(reasons),
            evaluated_signals=tuple(evaluated),
            classifier_version=self.version,
            context_profile_id=ctx.profile_id,
            context_missing=ctx.missing_parts(),
        )
