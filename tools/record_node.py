"""Record one node's serial JSON lines to CSV, writing each row as it arrives.

    python tools/record_node.py --port COM4 --output recordings/still.csv

Stop with Ctrl+C. Serial input needs pyserial.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.log_serial_to_csv import CSV_COLUMNS, _serial_lines, normalize_serial_record

COLUMNS = (*CSV_COLUMNS[:-1], "temperature_c", CSV_COLUMNS[-1])


def record(lines: Iterable[str], output: Path) -> tuple[int, int]:
    """Write every valid line; return (rows written, lines skipped)."""
    output.parent.mkdir(parents=True, exist_ok=True)
    written = skipped = 0
    # "x" refuses to overwrite an earlier recording.
    with output.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        try:
            for number, line in enumerate(lines, start=1):
                try:
                    data = json.loads(line)
                    row = normalize_serial_record(data, number)
                    temperature = data.get("temperature_c")
                    row["temperature_c"] = (
                        "" if temperature is None else float(temperature)
                    )
                except (ValueError, TypeError, AttributeError):
                    skipped += 1  # boot messages and half lines
                    continue
                row["label"] = ""
                writer.writerow(row)
                written += 1
                if written % 250 == 0:
                    stream.flush()
        except KeyboardInterrupt:
            pass
    return written, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, help="Serial device, such as COM4.")
    parser.add_argument("--baudrate", type=int, default=921600)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    written, skipped = record(_serial_lines(args.port, args.baudrate), args.output)
    print(f"Wrote {written} rows to {args.output}; skipped {skipped} lines")


if __name__ == "__main__":
    main()
