"""Types for the quality gate: can we trust what this event *says*?

A rule is a named, versioned, pure function from an event to zero or more
``Finding``s. The runner adds the rule's identity to each finding, which
gives a ``DQIssue``. Rules therefore never need to know their own id.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict

from telemetry_intake.models import RawTelemetryEvent


class Severity(StrEnum):
    """What a finding means for the record.

    INFO  -- worth knowing, no action (e.g. sleep_score null during the day).
    WARN  -- value kept, but treat it with caution (e.g. low battery).
    ERROR -- value is untrustworthy. For a metric field it is nulled in the
             cleaned output, so the classifier never sees it.
    """

    INFO = "info"
    WARN = "warn"
    ERROR = "error"


@dataclass(frozen=True)
class Finding:
    code: str  # machine-readable, e.g. "out_of_range", "null", "late_arrival"
    field: str | None
    severity: Severity
    message: str
    observed: Any = None


class DQIssue(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule_id: str
    rule_version: str
    code: str
    field: str | None
    severity: Severity
    message: str
    observed: Any = None


RuleCheck = Callable[[RawTelemetryEvent], Iterable[Finding]]


@dataclass(frozen=True)
class Rule:
    id: str
    version: str
    description: str
    check: RuleCheck
