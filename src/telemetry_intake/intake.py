"""The intake: admit or dead-letter one raw event.

This module only orchestrates. Every decision is made by an injected, pure
collaborator:

    raw --validate--> event --run_rules--> issues --clean_vitals--> metrics
                                                                       |
            context_provider.context_for(event) --> ctx ---------------+
                                                                       v
                                                    classifier(metrics, ctx)
                                                                       |
                                                    build_record(...) -+--> Admitted
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from telemetry_intake._version import INTAKE_VERSION
from telemetry_intake.classification import (
    Classifier,
    ContextProvider,
    StaticContextProvider,
    get_classifier,
)
from telemetry_intake.envelope import AnalyticsRecord, build_record
from telemetry_intake.models import NULLABLE_METRIC_FIELDS, Clock, clean_vitals, utc_now
from telemetry_intake.pseudonymise import Pseudonymiser, SaltedSha256Pseudonymiser
from telemetry_intake.quality import RULESET_VERSION, Rule, default_rules, run_rules, unusable_fields
from telemetry_intake.quality.runner import DEFAULT_FIRMWARE_ALLOWLIST
from telemetry_intake.validation import (
    VALIDATOR_VERSION,
    DeadLetter,
    Invalid,
    RawInput,
    Valid,
    _to_text,
    validate,
)


@dataclass(frozen=True)
class Admitted:
    record: AnalyticsRecord


@dataclass(frozen=True)
class DeadLettered:
    dead_letter: DeadLetter


AdmitResult = Admitted | DeadLettered


@dataclass(frozen=True)
class TelemetryIntake:
    rules: Sequence[Rule]
    context_provider: ContextProvider
    classifier: Classifier
    pseudonymiser: Pseudonymiser
    clock: Clock = utc_now
    ruleset_version: str = RULESET_VERSION
    source: str = "wearable-telemetry"
    intake_version: str = field(default=INTAKE_VERSION)

    @classmethod
    def default(
        cls,
        *,
        salt: str,
        clock: Clock = utc_now,
        firmware_allowlist: Collection[str] = DEFAULT_FIRMWARE_ALLOWLIST,
    ) -> "TelemetryIntake":
        return cls(
            rules=default_rules(clock, firmware_allowlist),
            context_provider=StaticContextProvider(),
            classifier=get_classifier(),
            pseudonymiser=SaltedSha256Pseudonymiser(salt),
            clock=clock,
        )

    def admit(self, raw: RawInput, *, ingested_at: datetime | None = None) -> AdmitResult:
        """``ingested_at`` should be the broker receive time when known; otherwise the clock."""
        received_at = ingested_at or self.clock()

        match validate(raw, received_at=received_at):
            case Invalid(dead_letter):
                return DeadLettered(dead_letter)
            case Valid(event):
                pass

        try:
            issues = run_rules(event, self.rules)
            nulled = unusable_fields(issues) & NULLABLE_METRIC_FIELDS
            metrics = clean_vitals(event, nulled)
            ctx = self.context_provider.context_for(event)
            classification = self.classifier(metrics, ctx)
            record = build_record(
                event=event,
                issues=issues,
                nulled_fields=nulled,
                metrics=metrics,
                classification=classification,
                pseudonymiser=self.pseudonymiser,
                source=self.source,
                ingested_at=received_at,
                processed_at=self.clock(),
                intake_version=self.intake_version,
                validator_version=VALIDATOR_VERSION,
                ruleset_version=self.ruleset_version,
            )
        except Exception as exc:  # noqa: BLE001 -- never lose an event to a bug downstream of validation
            return DeadLettered(
                DeadLetter(
                    reason="processing_error",
                    errors=({"type": type(exc).__name__, "msg": str(exc)},),
                    raw_payload=_to_text(raw),
                    received_at=received_at,
                )
            )
        return Admitted(record)
