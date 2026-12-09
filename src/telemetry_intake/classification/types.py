"""Classification contracts.

Severity is not universal. A heart rate of 132 is normal on a run and
concerning during sleep, and an SpO2 of 88 can be a known COPD baseline.
So the design keeps two things apart, and injects both at runtime:

- the CONTEXT: what we know about this person and moment (thresholds,
  baseline, activity, recent readings, clinical flags), supplied by a
  ``ContextProvider``;
- the STRATEGY: how we judge the signals given that context, supplied as a
  ``Classifier``.
"""

from datetime import timedelta
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from telemetry_intake.models import RawTelemetryEvent, StressLevel, VitalSigns


class Level(StrEnum):
    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return _RANK[self]


_RANK = {Level.NORMAL: 0, Level.WARNING: 1, Level.CRITICAL: 2}


def max_level(levels: list[Level]) -> Level:
    return max(levels, key=lambda lv: lv.rank, default=Level.NORMAL)


# --------------------------------------------------------------------------- context


class Thresholds(BaseModel):
    """Default population thresholds. ILLUSTRATIVE ONLY: these need clinical sign-off.

    A boundary value is not in the band it bounds. For example, with
    ``hr_warning_above=120``, an HR of 120 is normal and 121 is a warning.
    """

    model_config = ConfigDict(frozen=True)

    spo2_critical_below: int = 90
    spo2_warning_below: int = 94
    hr_critical_above: int = 150
    hr_warning_above: int = 120
    hr_warning_below: int = 50
    hr_critical_below: int = 40
    stress_warning_levels: frozenset[StressLevel] = frozenset({StressLevel.HIGH})


class ActivityState(StrEnum):
    REST = "rest"
    SLEEP = "sleep"
    EXERCISE = "exercise"


class UserBaseline(BaseModel):
    model_config = ConfigDict(frozen=True)

    resting_heart_rate: int | None = None
    typical_blood_oxygen: int | None = None


class RecentWindow(BaseModel):
    """Rolling statistics over recent readings, for trend-aware strategies."""

    model_config = ConfigDict(frozen=True)

    window: timedelta
    n_readings: int
    heart_rate_mean: float | None = None
    blood_oxygen_min: int | None = None


class ClassificationContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    thresholds: Thresholds
    profile_id: str  # which threshold set was used; stamped onto the record for audit
    user_baseline: UserBaseline | None = None
    activity_state: ActivityState | None = None
    recent_window: RecentWindow | None = None
    clinical_flags: frozenset[str] | None = None

    def missing_parts(self) -> tuple[str, ...]:
        """Context the classification had to do without."""
        optional = ("user_baseline", "activity_state", "recent_window", "clinical_flags")
        return tuple(name for name in optional if getattr(self, name) is None)


class ContextProvider(Protocol):
    def context_for(self, event: RawTelemetryEvent) -> ClassificationContext: ...


# --------------------------------------------------------------------------- output


class Reason(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str  # e.g. "spo2_low", "hr_elevated"
    signal: str
    level: Level
    observed: int | float | str
    threshold: int | float | str


class Classification(BaseModel):
    model_config = ConfigDict(frozen=True)

    level: Level
    reasons: tuple[Reason, ...]
    evaluated_signals: tuple[str, ...]  # an empty tuple means "normal" only because there was no data
    classifier_version: str
    context_profile_id: str
    context_missing: tuple[str, ...]  # e.g. ("activity_state", ...): made without that context


class Classifier(Protocol):
    """A classification strategy. It must be pure: no I/O, no clock, no globals."""

    @property
    def version(self) -> str: ...

    def __call__(self, metrics: VitalSigns, ctx: ClassificationContext) -> Classification: ...
