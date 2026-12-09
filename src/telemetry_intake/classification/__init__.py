"""Event classification: an injected strategy over an injected context."""

from telemetry_intake.classification.context import DEFAULT_PROFILE_ID, StaticContextProvider
from telemetry_intake.classification.threshold_v1 import ThresholdClassifierV1
from telemetry_intake.classification.types import (
    ActivityState,
    Classification,
    ClassificationContext,
    Classifier,
    ContextProvider,
    Level,
    Reason,
    RecentWindow,
    Thresholds,
    UserBaseline,
)

# Registered strategies, keyed by name. Config selects one at runtime, and
# several can run side by side for a shadow-mode comparison.
REGISTRY: dict[str, Classifier] = {
    "threshold-v1": ThresholdClassifierV1(),
}
DEFAULT_CLASSIFIER = "threshold-v1"


def get_classifier(name: str = DEFAULT_CLASSIFIER) -> Classifier:
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown classifier {name!r}; registered: {sorted(REGISTRY)}") from None


__all__ = [
    "DEFAULT_CLASSIFIER",
    "DEFAULT_PROFILE_ID",
    "REGISTRY",
    "ActivityState",
    "Classification",
    "ClassificationContext",
    "Classifier",
    "ContextProvider",
    "Level",
    "Reason",
    "RecentWindow",
    "StaticContextProvider",
    "ThresholdClassifierV1",
    "Thresholds",
    "UserBaseline",
    "get_classifier",
]
