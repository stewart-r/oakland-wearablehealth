"""Telemetry intake: one stage of a wider data pipeline.

For each raw wearable event the intake either *admits* it (validated,
quality-checked, classified, packaged for analytics) or *dead-letters* it
(structurally unusable). See README.md for the design notes.
"""

from telemetry_intake._version import INTAKE_VERSION
from telemetry_intake.intake import Admitted, DeadLettered, TelemetryIntake

__all__ = ["INTAKE_VERSION", "Admitted", "DeadLettered", "TelemetryIntake"]
