# Telemetry intake: Part 2, Option A

Python code that takes one raw wearable telemetry event and either **admits** it or **dead-letters** it. An admitted event has been validated, quality-checked, classified by the Telemetry Event Classifier as `normal`, `warning` or `critical`, and wrapped in an envelope ready for analytics. A dead-lettered event was structurally unusable and goes to the DLQ.

```mermaid
flowchart LR
    raw[Raw event] --> sg{Structural gate}
    sg -- fails --> dlq[(Dead-letter queue)]
    sg -- passes --> qg[Quality gate:<br/>flag issues, null bad values]
    qg --> tec[Telemetry Event Classifier:<br/>normal / warning / critical]
    tec --> env[Envelope:<br/>metadata + pseudonymised IDs]
    env --> adm[(Admitted record)]
```

```bash
uv sync
uv run pytest
uv run python -m telemetry_intake examples/sample_event.json --now 2026-07-01T08:15:00Z
uv run python -m telemetry_intake examples/*.json --now 2026-07-01T08:15:00Z
```

`--now` pins the clock. Without it, the sample event (from July 2026) is also flagged `late_arrival`, which is correct behaviour for a months-old event.

## Dataflow example: Beam ParDo

The library has no I/O, so a `DoFn` just calls `admit()` and routes the result: admitted records go to the main output and dead letters go to a side output.

```python
import apache_beam as beam
from apache_beam.pvalue import TaggedOutput

from telemetry_intake import Admitted, TelemetryIntake


class AdmitTelemetry(beam.DoFn):
    def setup(self):
        # Built once per worker; the salt would come from a secret manager.
        self.intake = TelemetryIntake.default(salt=load_salt())

    def process(self, message: bytes):
        result = self.intake.admit(message)
        if isinstance(result, Admitted):
            yield result.record.model_dump(mode="json")
        else:
            yield TaggedOutput("dead_letter", result.dead_letter.model_dump_json().encode())


with beam.Pipeline() as p:
    results = (
        p
        | beam.io.ReadFromPubSub(subscription=SUBSCRIPTION)
        | beam.ParDo(AdmitTelemetry()).with_outputs("dead_letter", main="admitted")
    )
    results.admitted | beam.io.WriteToBigQuery(TABLE)
    results.dead_letter | beam.io.WriteToPubSub(DLQ_TOPIC)
```

## Result for the given event

| | |
|---|---|
| Outcome | **admitted** |
| Telemetry Event Classification | **warning**: `spo2_low` (91 < 94), `hr_elevated` (132 > 120), `stress_high` |
| Quality | `flagged`: `battery_low` (warn, 18%), `sleep_score_null` (info) |
| Context missing | user_baseline, activity_state, recent_window, clinical_flags |
| Identifiers | user and device ids replaced by pseudonymous keys (placeholder scheme) |

## Design principle: two gates

| Gate | Question | Tool | On failure |
|---|---|---|---|
| **Structural** | Can we trust what this event *is* (identity, time, shape)? | pydantic, strict mode | **DLQ**, with the raw payload and pydantic's error list |
| **Quality** | Can we trust what this event *says*? | injectable rule functions | **Keep and flag.** ERROR values are nulled; WARN and INFO only annotate |

The structural gate rejects:
- a missing or malformed `device_id` or `user_id`
- a missing, unparseable or timezone-naive `event_timestamp`
- a wrong type: strict mode means `"132"` or `true` is not a heart rate
- a `stress_level` outside the enum
- input that isn't a JSON object

The structural gate deliberately **does not** check plausibility. HR 900, SpO2 140 and battery -3 are well-formed events with bad readings:
- The bad reading is nulled in `metrics`, recorded in `quality.nulled_fields`, and **never reaches the Telemetry Event Classifier**.
- The event's other signals still count. In `examples/flagged_impossible_values.json`, HR 900 is nulled, but SpO2 85 still makes the event `critical`.

Unknown fields (`extra="allow"`) are kept and flagged at INFO level, so a firmware release that adds a field doesn't flood the DLQ. A metric that is absent is a quality issue, not a structural one. The null rule tells an absent key apart from an explicit `null`.

If something fails *after* validation (a broken context provider, for example), the event is dead-lettered as `processing_error` rather than lost. A failing DQ rule doesn't stop the intake: it becomes a `rule_execution_error` issue.

## Components

```
src/telemetry_intake/
  models.py           RawTelemetryEvent (structural contract), VitalSigns, clean_vitals
  validation.py       validate(raw) -> Valid | Invalid(DeadLetter)
  quality/            Rule = (id, version, description, check: event -> findings)
    rules.py          factories: range_rule, null_rule, battery_low, timestamp_not_future(clock), ...
    runner.py         run_rules, default_rules(clock, firmware_allowlist), unusable_fields
  classification/
    types.py          ClassificationContext, Thresholds, Classifier + ContextProvider protocols
    context.py        StaticContextProvider: STUB, population defaults only
    threshold_v1.py   ThresholdClassifierV1: default strategy, pure
    __init__.py       REGISTRY + get_classifier(name)
  pseudonymise.py     Pseudonymiser protocol; SaltedSha256Pseudonymiser: PLACEHOLDER
  envelope.py         AnalyticsRecord + build_record(...): pure
  intake.py           TelemetryIntake: orchestration only; every collaborator is injected
```

Everything except `TelemetryIntake.admit` is a pure function of its inputs. The clock, the rules, the context provider, the Telemetry Event Classifier and the pseudonymiser are all injected, so each can be tested on its own and swapped without touching the rest. `TelemetryIntake.default(salt=...)` sets up the default wiring.

## Data-quality rules

A rule is a plain function `RawTelemetryEvent -> Iterable[Finding]`, wrapped with an id, a version and a description. The runner adds the rule's identity to each finding, so a rule never has to repeat its own id. Parameters such as thresholds, the clock or the firmware allowlist are bound by factory functions (closures).

To add a rule:

```python
def night_owl(e):
    if e.event_timestamp.hour < 5:
        yield Finding("unusual_hour", "event_timestamp", Severity.INFO, "event before 05:00")

rules = (*default_rules(clock), Rule("night_owl", "1", "flags pre-dawn events", night_owl))
```

Severity sets what happens to the record:
- **INFO:** noted only.
- **WARN:** the value is kept, and the record's `quality.status` becomes `flagged`.
- **ERROR:** on a metric field, the value is nulled and the record is `flagged`. On a non-metric field, such as a future timestamp, the record is only flagged.

Every issue carries `rule_id`, `rule_version` and a machine-readable `code`. DQ dashboards can then group and trend by rule.

The default ranges and limits (HR 25–250, SpO2 50–100, battery below 20%, five minutes of clock skew, seven days of lateness) are **illustrative**. They need agreeing with the device and clinical teams.

## Telemetry Event Classification: an injected strategy over an injected context

Severity is not universal. HR 132 is normal on a run and concerning during sleep, and SpO2 88 can be a known COPD baseline. The design therefore separates:

- **Context** (`ClassificationContext`): what we know about this person and this moment.
  - `thresholds` and the `profile_id` that names them
  - `user_baseline`, `activity_state`, `recent_window` and `clinical_flags`

  The context is supplied at runtime by a `ContextProvider`.
- **Strategy** (`Classifier` protocol): how the signals are judged, given that context. A strategy must be pure: `(VitalSigns, ClassificationContext) -> Classification`.

**Today, both are deliberately stubbed.**
- `StaticContextProvider` returns the same population-default thresholds for every event and leaves the optional context empty.
- `ThresholdClassifierV1` compares each signal with the context's thresholds and takes the worst level.

A production context provider would assemble the context per user and per event. It would draw on:
- thresholds per cohort or set by a clinician
- the user's baseline from a feature store
- activity state from the accelerometer or workout sessions
- rolling windows from stream state
- clinical flags from a care-plan integration where the user has consented

For throughput, it would probably be batched or cached upstream rather than called per event.

Future strategies would sit beside v1 in `REGISTRY`, for example `activity_aware_v1`, `baseline_relative_v1`, or a combination rule such as raised HR together with low SpO2. Config selects one, and a new strategy can run in shadow mode against v1 on the same events before it is promoted.

The output is built to be honest about its limits:
- `evaluated_signals` is empty when "normal" only means "no data".
- `context_missing` lists the context the decision was made without.
- `classifier_version` and `context_profile_id` are stamped on every record, so any label can be traced to the exact logic and thresholds behind it.

The v1 bands below are **illustrative and need clinical sign-off**. A label is a triage signal for analytics and routing, **not a diagnosis**.

| Signal | Warning | Critical |
|---|---|---|
| SpO2 | 90–93 | < 90 |
| Heart rate | 121–150 or 40–49 | > 150 or < 40 |
| Stress | `high` | n/a |

The Telemetry Event Classifier tests use boundary tables for each signal. Monotonicity properties check that a lower SpO2 never lowers severity, and that an HR further from normal never does either. Further tests show that the thresholds come from the context and not from the code.

## The analytics record

| Block | Purpose | Fields |
|---|---|---|
| `envelope` | Lineage and provenance | `schema_version`, `record_id`, `source`, `ingested_at`, `processed_at`, `intake_version`, `validator_version`, `ruleset_version`, `classifier_version`, `context_profile_id`, `pseudonymisation_scheme` |
| `subject` | Who and which device (pseudonymised) | `user_key`, `device_key` |
| `event` | When, and device state | `event_timestamp` (UTC), `event_date` (UTC partition key), `firmware_version`, `battery_level` |
| `metrics` | Cleaned vital signs (ERROR values nulled) | `heart_rate`, `blood_oxygen`, `sleep_score`, `stress_level` |
| `quality` | Data-quality outcome | `status` (`clean` or `flagged`), `issues[]`, `nulled_fields[]` |
| `classification` | Telemetry Event Classification | `level`, `reasons[]` (`code`, `signal`, `observed`, `threshold`), `evaluated_signals`, `classifier_version`, `context_profile_id`, `context_missing` |

- `record_id` is a deterministic hash of the *pseudonymised* device key and the UTC event time. It works as an idempotency and dedupe key, and it doesn't change when a device reports with a UTC offset. Hashing the raw device id instead would leak that id.
- Each version in the envelope means a record can be reproduced, and a bad release can be found and re-processed.
- To extend the record, add a field (optional where possible) and bump `schema_version`.

## Pseudonymisation: placeholder, needs a proper solution

`SaltedSha256Pseudonymiser` computes `sha256(salt + id)`. **It only demonstrates the concept.**
- IDs like `U-10492` have low entropy, so anyone who learns the static salt can brute-force every key.
- Production needs a keyed HMAC or a tokenisation or vault service, with the key held in a secret manager. Each record should carry a key id, so keys can be rotated.
- The code depends only on the `Pseudonymiser` protocol, so the swap touches one class.
- `pseudonymisation_scheme` is stamped on every record, so data hashed under the placeholder can be found and re-keyed.

Pseudonymised health data is still **personal, special-category data** under UK and EU GDPR. This reduces risk; it does not make the data anonymous.
