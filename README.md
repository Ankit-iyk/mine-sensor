# SUBSENSE

**Ground subsidence tracking and risk prediction for mines, from a handful of low-cost tilt sensors.**

SUBSENSE reads the tilt of several sensors together to work out where the ground is sinking, how deep, and how fast. It then looks ahead: the chance of reaching each risk level over the next 10 days, with a dated log of everything that has happened.

![SUBSENSE dashboard demo](docs/media/demo.gif)

[Watch the demo as a video (MP4)](docs/media/demo.mp4)

## What it does

**Tracks the sinking**
- Fits the ground as a Gaussian (Knothe) trough, the standard shape in mining subsidence work, across every sensor at once.
- Reports the centre, depth, radius and steepest slope, each with a range. The centre can lie between sensors.
- Tells a single bumped sensor from real sinking: one sensor moving alone is flagged, and sinking is confirmed only after three consecutive evaluations.
- Advises where one more sensor would sharpen the answer most.

**Predicts the risk**
- Draws the likely depth range for the next 10 days.
- Gives the chance of reaching each level (Watch, Warning, Danger) within 3 and 10 days, and the most likely day.
- Keeps a dated event log: first suspicion, confirmation, each level reached.
- Replays any day of the demo site with a slider.

**Watches each node**
- A slow-creep detector fits two days of tilt against time and temperature, with shocks and sensor shifts removed, and raises an alarm on a sustained trend.
- An Isolation Forest scores every reading for anomalies and feeds the risk engine and alerts.
- A 3-class Random Forest labels 50 Hz windows as normal, shock, or ground tilting.

**Shows it all**
- A Next.js dashboard with the ground-tracking panel, risk timeline, an India map of mining regions with published subsidence references, live node telemetry, active incidents and explainable alert diagnostics.
- A FastAPI backend with MQTT ingestion (HMAC-SHA256 authentication and replay protection), WebSocket alerts, and TimescaleDB or SQLite storage.
- Optional ESP32-S3 + MPU6050 firmware and recording tools for building a physical node.

## How it works

```
tilt sensors ─► ingestion (MQTT, HMAC) ─► processing pipeline ─┬─► risk engine ─► alerts / incidents
                                                                ├─► slow-creep detector (per node)
                                                                └─► trough tracker (whole site) ─► risk timeline
```

1. **Per node:** readings are windowed and reduced to features. The Isolation Forest scores them, the creep detector tracks the tilt trend, and the Random Forest labels 50 Hz windows.
2. **Per site:** the tilt change of every node since its first day is converted to a ground slope. A grid of hypotheses (centre and radius) is weighed against all slopes, with the depth integrated out, so every answer carries its uncertainty.
3. **Over time:** each confirmed day adds a depth estimate. Many plausible futures are drawn from that history, and their spread gives the range and the chances shown on the timeline.

Levels are set at 25%, 50% and 100% of the site's depth limit. They are settings of this prototype, not an engineering standard.

## Results

Measured on generated test data with seeds fixed in advance. Full tables are in [`docs/evaluation`](docs/evaluation).

| What | Result |
|---|---|
| Sinking events found (9 sensors, 80 m site) | 90% |
| Median error in the centre | 1.9 m, against 14.4 m for picking the most tilted sensor |
| Median error in depth | 9% |
| Slow tilt of 0.1 degrees per day | 100% detected, 1% of quiet weeks falsely alarmed |
| Fifth sensor placed where advised | 1.9 m centre error, against 3.9 m for a random spot |

When the timeline gives a chance, it matches what then happens:

| Chance given | Under 20% | 20-40% | 40-60% | 60-80% | Over 80% |
|---|---:|---:|---:|---:|---:|
| Happened | 8% | 18% | 40% | 70% | 95% |

Details and the conditions where it does worse:
- [Trough tracker](docs/evaluation/tracking/results.md)
- [Risk prediction](docs/evaluation/prediction/results.md)
- [Slow-creep detector](docs/evaluation/ground_motion/results.md)
- [Model card](MODEL_CARD.md) and [datasheet](DATASHEET.md)

## Run it

From the repository root in PowerShell.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
python -m pip install -r ai_engine\requirements.txt
```

Start the backend and the dashboard in two terminals:

```powershell
python -m uvicorn app.main:app --app-dir backend --port 8000
```

```powershell
cd dashboard
npm ci
npm run dev
```

Open http://localhost:3000. If the backend is on another port, set `NEXT_PUBLIC_API_URL` for the dashboard.

Run the tests:

```powershell
python -m pytest ai_engine\tests -q
cd backend; python -m pytest tests -q
```

Regenerate the evaluations:

```powershell
python -m ai_engine.evaluation.trough_eval
python -m ai_engine.evaluation.prediction_eval
python -m ai_engine.evaluation.ground_motion_eval
```

Retrain the event classifier with `python -m ai_engine.training.train_classifier`.

## Using your own site

Describe the sensor positions in a file like [`docs/site-layout.example.json`](docs/site-layout.example.json) and set `SITE_LAYOUT_PATH` to it. Each node needs one day of data for its starting position. Set `noise_mm_per_m` to each node's measured noise first: the tracker is sensitive to it. Set `GROUND_MOTION_STATE_DIR` to keep creep history across restarts.

Sensors should be no farther apart than about the trough radius, and mounted flat with their x axes aligned to the site.

## Building a node

[`firmware/subsense_logger`](firmware/subsense_logger/subsense_logger.ino) streams 50 Hz readings from an ESP32-S3 with an MPU6050 (it compiles; it has not yet run on a board). Record with `tools/record_node.py`, replay with `ai_engine.evaluation.replay_recording`. A one-sensor tabletop survey is in `tools/tabletop_survey.py`, and [`docs/data-collection-protocol.md`](docs/data-collection-protocol.md) describes validation runs. The wiring design is in [`docs/images`](docs/images/hardware-design.jpg).

## Scope and limits

SUBSENSE is a research prototype, not certified mine-safety equipment, and has not been deployed in the field.

- Tilt sensors suit local troughs of tens of millimetres, not slow regional settlement of a few millimetres a year.
- Sensor spacing matters: a 4-sensor layout 60 m apart found only 3% of events.
- The tracker assumes noise that you set. At twice the assumed noise, 57% of quiet sites were reported as sinking.
- The timeline underrates sinking that is speeding up and overrates sinking that is slowing down.
- One accelerometer cannot tell a blast from any other shock. The classifier labels shocks; it does not identify their cause.
- The slow-creep detector breaks down when the temperature reading lags by about 3 hours or the sensor drifts far more than assumed.

Related documents: [threat model](docs/THREAT_MODEL.md), [reproduction notes](docs/REPRODUCE.md), [citation](CITATION.cff). Licensed under the terms in [LICENSE](LICENSE).
