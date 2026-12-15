"""Find a dent in a soft surface by moving one sensor between marked spots.

    python tools/tabletop_survey.py --port COM4 --width 60 --height 60

Sizes are in centimetres. ``--simulate 40 20`` runs without a board, with a
made-up dent centred 40 cm right and 20 cm up. Serial input needs pyserial.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Callable
from urllib import error, request

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ai_engine.tracking.survey import MAX_SIDE_CM, MIN_SIDE_CM, survey_report
from ai_engine.tracking.trough import gradient_from_tilt, unit_gradient

SAMPLES = 150  # three seconds at 50 Hz
STILL_G = 0.02
Reader = Callable[[], np.ndarray]  # (samples, 3) accelerations in m/s^2


def tilt_of(samples: np.ndarray) -> tuple[float, float]:
    """Accelerometer tilt in degrees; raises if the sensor was moving."""
    if np.std(np.linalg.norm(samples, axis=1)) > STILL_G * 9.80665:
        raise ValueError("the sensor was moving")
    x, y, z = samples.mean(axis=0)
    return (
        math.degrees(math.atan2(x, math.hypot(y, z))),
        math.degrees(math.atan2(y, math.hypot(x, z))),
    )


def serial_reader(port: str, baudrate: int) -> Reader:
    import serial

    stream = serial.Serial(port, baudrate, timeout=2)

    def read() -> np.ndarray:
        stream.reset_input_buffer()
        stream.readline()  # probably half a line
        samples, silent = [], 0
        while len(samples) < SAMPLES:
            line = stream.readline()
            try:
                data = json.loads(line)
                samples.append([data["accel_x"], data["accel_y"], data["accel_z"]])
                silent = 0
            except (ValueError, KeyError, TypeError):
                silent += 1
                if silent >= 10:
                    raise RuntimeError(f"No readings from {port}; is the logger running?")
        return np.array(samples, dtype=float)

    return read


def measure(read: Reader, prompt: str, ask: Callable[[str], str] = input):
    """Ask, then read until the sensor holds still."""
    while True:
        ask(prompt)
        try:
            return tilt_of(read())
        except ValueError as problem:
            print(f"  {problem}; try again.")


def check_directions(read: Reader, ask: Callable[[str], str] = input) -> bool:
    """Confirm which way the sensor axes point, instead of assuming it."""
    flat = measure(read, "Lay the sensor flat, arrow to the right. Press Enter.", ask)
    right = measure(read, "Lift only the RIGHT (arrow) end a little. Press Enter.", ask)
    far = measure(read, "Flat again, then lift only the FAR edge. Press Enter.", ask)
    return right[0] - flat[0] > 2.0 and far[1] - flat[1] > 2.0


def spots(width: float, height: float, columns: int, rows: int):
    return [
        (f"S{row * columns + column + 1}",
         round(width * (column + 0.5) / columns, 1),
         round(height * (row + 0.5) / rows, 1))
        for row in range(rows)
        for column in range(columns)
    ]


def survey(read, places, width, height, *, simulated=False, ask=input) -> dict:
    readings = []
    for title in ("BEFORE: nothing pressing on the surface.",
                  "AFTER: now put the weight down BETWEEN the spots and leave it."):
        print(f"\n{title}")
        ask("Press Enter when ready.")
        readings.append(
            [measure(read, f"  {name} ({x:g} cm right, {y:g} cm up), arrow to the "
                           "right. Press Enter.", ask)
             for name, x, y in places]
        )
    sensors = [
        (name, x, y, *gradient_from_tilt(after[0] - before[0], after[1] - before[1]))
        for (name, x, y), before, after in zip(places, *readings)
    ]
    return survey_report(width, height, sensors, simulated=simulated)


def simulated_board(places, centre, seed=0):
    """A reader and prompt answerer standing in for the board and the person."""
    rng = np.random.default_rng(seed)
    points = np.array([[x, y] for _, x, y in places])
    # A dent 18 cm in radius and 12 mm deep (1200 at the tracker's scale).
    gradient = 1200 * unit_gradient(points, np.array([centre]), np.array([18.0]))[0]
    resting = rng.normal(0, 2.0, (len(places), 2))  # the surface is never level
    state = {"tilt": np.zeros(2), "loaded": False}

    def ask(prompt: str) -> str:
        words = prompt.split()
        if words[0] == "Press":  # asked once before each pass
            state["loaded"] = state.get("started", False)
            state["started"] = True
        elif words[0].startswith("S"):
            index = int(words[0][1:]) - 1
            slope = gradient[index] if state["loaded"] else np.zeros(2)
            placed = resting[index] - np.degrees(np.arctan(slope / 1000.0))
            state["tilt"] = placed + rng.normal(0, 0.1, 2)
        return ""

    def read() -> np.ndarray:
        x, y = np.sin(np.radians(state["tilt"]))
        level = np.array([x, y, math.sqrt(1 - x * x - y * y)]) * 9.80665
        return level + rng.normal(0, 0.02, (SAMPLES, 3))

    return read, ask


def send(report: dict, server: str) -> None:
    body = {
        "width_cm": report["site"]["width_m"],
        "height_cm": report["site"]["height_m"],
        "simulated": report["source"] == "survey-simulated",
        "sensors": report["sensors"],
    }
    post = request.Request(
        f"{server}/api/tracking/survey",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with request.urlopen(post, timeout=30):
            print("Shown on the dashboard.")
    except (error.URLError, TimeoutError) as problem:
        print(f"Could not reach the dashboard server at {server}: {problem}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--port", help="Serial device, such as COM4.")
    source.add_argument("--simulate", nargs=2, type=float, metavar=("RIGHT", "UP"))
    parser.add_argument("--baudrate", type=int, default=921600)
    parser.add_argument("--width", type=float, default=60.0)
    parser.add_argument("--height", type=float, default=60.0)
    parser.add_argument("--columns", type=int, default=3)
    parser.add_argument("--rows", type=int, default=3)
    parser.add_argument("--server", default="http://localhost:8000")
    args = parser.parse_args()
    if not all(MIN_SIDE_CM <= side <= MAX_SIDE_CM for side in (args.width, args.height)):
        parser.error(f"width and height must be {MIN_SIDE_CM:g} to {MAX_SIDE_CM:g} cm")
    if args.columns * args.rows < 4:
        parser.error("use at least four spots")
    places = spots(args.width, args.height, args.columns, args.rows)

    if args.simulate:
        read, ask = simulated_board(places, args.simulate)
    else:
        read, ask = serial_reader(args.port, args.baudrate), input
        if not check_directions(read):
            raise SystemExit(
                "The sensor axes do not point as expected. Turn the module so "
                "its X arrow points right, with Y away from you, and rerun."
            )
    report = survey(read, places, args.width, args.height,
                    simulated=bool(args.simulate), ask=ask)

    found = report["estimate"]
    if found:
        print(
            f"\nDent at {found['centre_x_m']:.0f} cm right, {found['centre_y_m']:.0f} cm up "
            f"(within {found['centre_uncertainty_m']:.0f} cm), about "
            f"{found['depth_mm']:.0f} mm deep."
        )
    elif report["state"] == "ONE_SENSOR":
        print("\nOnly one spot moved. Put the weight nearer the middle of the spots.")
    else:
        print("\nNo dent found. Use a softer surface or a heavier weight.")
    send(report, args.server)


if __name__ == "__main__":
    main()
