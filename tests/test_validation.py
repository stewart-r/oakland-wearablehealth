"""Structural gate: what goes to the DLQ, and, just as important, what does not."""

import json

import pytest

from conftest import DROP, FIXED_NOW, payload
from telemetry_intake.validation import Invalid, Valid, validate


def check(raw):
    return validate(raw, received_at=FIXED_NOW)


def test_sample_event_is_structurally_valid(sample_payload):
    result = check(sample_payload)
    assert isinstance(result, Valid)
    assert result.event.heart_rate == 132


@pytest.mark.parametrize("raw_form", [bytes, str, dict])
def test_accepts_bytes_str_and_mapping(sample_payload, raw_form):
    raw = {
        bytes: json.dumps(sample_payload).encode(),
        str: json.dumps(sample_payload),
        dict: sample_payload,
    }[raw_form]
    assert isinstance(check(raw), Valid)


@pytest.mark.parametrize(
    ("overrides", "bad_field", "error_type"),
    [
        ({"user_id": DROP}, "user_id", "missing"),
        ({"device_id": DROP}, "device_id", "missing"),
        ({"event_timestamp": DROP}, "event_timestamp", "missing"),
        ({"user_id": ""}, "user_id", "string_pattern_mismatch"),
        ({"device_id": "98234"}, "device_id", "string_pattern_mismatch"),
        ({"user_id": None}, "user_id", "string_type"),
        ({"event_timestamp": "2026-07-01T08:14:22"}, "event_timestamp", "timezone_aware"),
        ({"event_timestamp": "yesterday"}, "event_timestamp", "datetime_parsing"),
        ({"event_timestamp": 1782893662}, "event_timestamp", "datetime_type"),
        ({"heart_rate": "132"}, "heart_rate", "int_type"),  # strict: no coercion
        ({"heart_rate": True}, "heart_rate", "int_type"),
        ({"heart_rate": 132.5}, "heart_rate", "int_type"),
        ({"stress_level": "very high"}, "stress_level", "enum"),
        ({"battery_level": "18%"}, "battery_level", "float_type"),
    ],
)
def test_structural_failures_are_dead_lettered(overrides, bad_field, error_type):
    result = check(payload(**overrides))
    assert isinstance(result, Invalid)
    dl = result.dead_letter
    assert dl.reason == "schema_violation"
    assert (error_type, (bad_field,)) in {(e["type"], tuple(e["loc"])) for e in dl.errors}


def test_malformed_json_is_dead_lettered():
    result = check(b'{"device_id": "WH-1",')
    assert isinstance(result, Invalid)
    assert result.dead_letter.reason == "malformed_json"
    assert result.dead_letter.raw_payload == '{"device_id": "WH-1",'


@pytest.mark.parametrize("raw", ["[]", "42", '"hello"', "null"])
def test_non_object_json_is_dead_lettered(raw):
    result = check(raw)
    assert isinstance(result, Invalid)
    assert result.dead_letter.reason == "not_an_object"


def test_dead_letter_is_json_serialisable_and_keeps_raw_payload():
    result = check(payload(heart_rate="132"))
    assert isinstance(result, Invalid)
    dumped = json.loads(result.dead_letter.model_dump_json())
    assert json.loads(dumped["raw_payload"])["heart_rate"] == "132"
    assert dumped["validator_version"] == "raw-telemetry-schema-v1"


# ---- Things that must NOT reach the DLQ (they are data-quality issues) ----


@pytest.mark.parametrize(
    "overrides",
    [
        {"heart_rate": 900},  # implausible, but structurally fine
        {"blood_oxygen": 140},
        {"battery_level": -3.0},
        {"heart_rate": None, "blood_oxygen": None},  # nulls
        {"sleep_score": DROP, "firmware_version": DROP},  # absent optional fields
        {"skin_temp_c": 36.4},  # unknown field from newer firmware
        {"battery_level": 1},  # int is acceptable where a float is expected
        {"event_timestamp": "2026-07-01T09:14:22+01:00"},  # any explicit offset
    ],
)
def test_quality_problems_pass_the_structural_gate(overrides):
    assert isinstance(check(payload(**overrides)), Valid)
