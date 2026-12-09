"""Demo CLI: ``python -m telemetry_intake examples/sample_event.json [more.json ...]``

Prints one JSON result per input file. ``--now`` pins the processing clock,
so the timeliness rules behave as they would at ingest time rather than today.
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from telemetry_intake.intake import Admitted, TelemetryIntake
from telemetry_intake.models import utc_now


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="telemetry_intake")
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--now", type=datetime.fromisoformat, help="pin the clock, e.g. 2026-07-01T08:15:00Z")
    parser.add_argument(
        "--salt",
        default=os.environ.get("TELEMETRY_INTAKE_SALT", "demo-salt-not-a-secret"),
        help="placeholder pseudonymisation salt (see pseudonymise.py)",
    )
    args = parser.parse_args(argv)

    clock = (lambda: args.now) if args.now else utc_now
    intake = TelemetryIntake.default(salt=args.salt, clock=clock)

    for path in args.paths:
        result = intake.admit(path.read_bytes())
        if isinstance(result, Admitted):
            out = {"file": str(path), "outcome": "admitted", "record": result.record.model_dump(mode="json")}
        else:
            out = {"file": str(path), "outcome": "dead_lettered", "dead_letter": result.dead_letter.model_dump(mode="json")}
        json.dump(out, sys.stdout, indent=2)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
