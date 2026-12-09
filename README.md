# SUBSENSE: A Low-Cost Multi-Modal Prototype for Reducing Blast-Induced False Alarms in Ground Tilt Monitoring

## Objective

SUBSENSE is a research and engineering prototype for distinguishing blast-induced transient vibration from progressive ground tilt using a low-cost sensor design based on an ESP32 and MPU6050. It explores how combining spectral and temporal features may help reduce blast-related false alarms in tilt monitoring.

## Research Gap and Approach

Anomaly detectors focused on deviations from a tilt baseline can underrepresent short vibration events when tilt remains near baseline. SUBSENSE applies multi-modal feature fusion using a classical machine-learning approach under a low-cost hardware constraint:

- **Spectral features:** Dominant frequency, spectral centroid, and spectral entropy characterize transient vibration.
- **Temporal features:** Tilt drift rate and cumulative tilt drift characterize progressive movement. Acceleration peak and RMS provide complementary event-amplitude features.

Training examples are generated programmatically and are simulated. The accelerometer and gyroscope noise-density settings provide a sensor-noise reference; event dynamics and the small gyro bias random walk remain simulation assumptions.

## Model Identity

The primary discrimination model is a 3-class Random Forest stored at `ai_engine/models/blast_subsidence_rf.joblib`. Its classes are `NORMAL`, `BLAST_TRANSIENT`, and `SUBSIDENCE_PROGRESSIVE`. An Isolation Forest is included strictly as a legacy anomaly-detection baseline and fallback.

## Architecture

1. **Sensor node design:** ESP32-S3 with MPU6050 accelerometer/gyroscope and a vibration sensor.
2. **Ingestion:** MQTT telemetry with HMAC-SHA256 authentication and nonce replay protection.
3. **Backend:** FastAPI sliding-window signal processing and feature extraction, with TimescaleDB or SQLite storage. An in-process simulated bridge supports DB-free development.
4. **AI engine:** The Random Forest classifies feature windows; the dashboard labels simulated data and supports offline development.
5. **Dashboard:** A Next.js interface presents node status, risk trajectories, and a virtual India demonstration map.

## Paper Claims vs. Repository Reality

| Claim | Repository Reality |
|---|---|
| Distinguishes blasts from subsidence | Yes, via 3-class RF on calibrated synthetic/simulated data. |
| Low-cost hardware | Yes, ESP32 + MPU6050 circuit designed. |
| Field-tested in a mine | No. System is currently validated on calibrated simulation and in-process demos only. |
| Real-time processing | Yes, demonstrated via in-process pipeline. |

## Data

These readings are simulated, not measured. The training pipeline generates sensor windows programmatically; it does not use real mine or field recordings.

### Validation on Open-Source Real-World Traces

While no proprietary mine data was used, the system's feature extraction and classification pipeline was successfully validated against resampled, open-source public seismic/vibration waveforms (via ObsPy), confirming its ability to process real-world sensor artifacts beyond pure mathematical simulation.

The reproducible check uses the USGS M4.8 Tewksbury, New Jersey earthquake (`us7000ma74`) and the public EarthScope FDSN waveform `LD.PAL..BHZ`. The script removes the station instrument response to obtain ground acceleration, converts it to g, resamples it to 50 Hz, and combines a selected two-second segment with synthetic zero-tilt values. This is an input-processing demonstration: the tilt remains synthetic, the trace is an earthquake rather than a mine blast, and the resulting classifier output is not a held-out performance estimate or evidence of mine-event discrimination.

```powershell
python -m ai_engine.evaluation.validate_public_data
```

Event metadata: [USGS event record](https://earthquake.usgs.gov/earthquakes/eventpage/us7000ma74). Waveform and response metadata: [EarthScope FDSN services](https://service.earthscope.org/fdsnws/).

## How to Run

Run these commands from the repository root in PowerShell.

### Setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
python -m pip install -r ai_engine\requirements.txt
```

### Train the classifier

Generate simulated training windows, compare the Random Forest with a simple rule baseline on that training set, and save the model:

```powershell
python -m ai_engine.training.train_classifier
```

### Run the AI engine tests

```powershell
python -m pytest ai_engine/tests -q
```
