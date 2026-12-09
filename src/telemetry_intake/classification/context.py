"""Context providers.

``StaticContextProvider`` is a STUB. It returns the same population-default
thresholds for every event, with no user, activity or window data.

A production provider would be injected at runtime and would assemble the
context per user and event, for example:
  - per-user or per-cohort thresholds (age band, clinician-set limits);
  - the user's baseline from a feature store (resting HR, usual SpO2);
  - activity state from the accelerometer stream or a workout session;
  - a rolling window of recent readings from stream state, for trends;
  - clinical flags from a consented care-plan integration.
For throughput it would likely be batched or cached upstream, not called per event.
"""

from dataclasses import dataclass, field

from telemetry_intake.classification.types import ClassificationContext, Thresholds
from telemetry_intake.models import RawTelemetryEvent

DEFAULT_PROFILE_ID = "population-default-v1"


@dataclass(frozen=True)
class StaticContextProvider:
    thresholds: Thresholds = field(default_factory=Thresholds)
    profile_id: str = DEFAULT_PROFILE_ID

    def context_for(self, event: RawTelemetryEvent) -> ClassificationContext:
        return ClassificationContext(thresholds=self.thresholds, profile_id=self.profile_id)
