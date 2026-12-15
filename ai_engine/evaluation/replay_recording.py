"""Run a recording from tools/record_node.py through the two-speed detector.

    python -m ai_engine.evaluation.replay_recording recordings/still.csv
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
from pathlib import Path

from ai_engine.detection.ground_motion import NodeMonitor


def replay(path: Path, rate_threshold: float | None = None) -> dict[str, dict]:
    """Return per node: final status, peak rate, first alarm and row count."""
    monitors: dict[str, NodeMonitor] = {}
    summary: dict[str, dict] = {}
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            node = row["node_id"]
            monitor = monitors.setdefault(node, NodeMonitor(rate_threshold))
            result = summary.setdefault(
                node, {"rows": 0, "peak_rate": None, "first_alarm": None}
            )
            temperature = row.get("temperature_c")
            monitor.add(
                datetime.fromisoformat(
                    row["timestamp"].replace("Z", "+00:00")
                ).timestamp(),
                float(row["accel_x"]),
                float(row["accel_y"]),
                float(row["accel_z"]),
                float(temperature) if temperature else None,
            )
            result["rows"] += 1
            rate = monitor.detector.rate_deg_per_day
            if rate is not None:
                result["peak_rate"] = max(rate, result["peak_rate"] or 0.0)
            if monitor.detector.alarm and result["first_alarm"] is None:
                result["first_alarm"] = row["timestamp"]
    for node, monitor in monitors.items():
        summary[node].update(monitor.status())
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--rate-threshold", type=float, help="deg/day")
    args = parser.parse_args()
    for node, result in replay(args.recording, args.rate_threshold).items():
        print(node)
        for key, value in result.items():
            print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
