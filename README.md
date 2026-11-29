# SUBSENSE: Multi-Modal Ground Subsidence Monitoring Prototype

## Objective

SUBSENSE is a low-cost, AI-based ground tilt and mining-subsidence monitoring
research prototype. Its primary research focus is distinguishing blast-induced
transient vibrations from subsidence-induced progressive tilt using a
multi-modal sensor design based on ESP32 and MPU6050. The system aims to reduce
false subsidence alarms associated with routine blasts and environmental noise.

## Research Gap & Novelty

Traditional anomaly detectors such as Isolation Forest can underrepresent
transient events when tilt deviation from baseline is low. SUBSENSE explores
this gap with a temporal-spectral fusion classifier that combines:

- **Spectral features:** Dominant frequency, spectral centroid, and spectral
  entropy to characterize high-frequency, short-duration vibration signatures.
- **Temporal features:** Tilt drift rate and cumulative drift to characterize
  gradual, persistent movement. Acceleration peak and RMS features complement
  the two feature groups.

## Architecture

1. **Sensor node design:** ESP32-S3 with MPU6050 accelerometer/gyroscope and a
   vibration sensor.
2. **Ingestion:** MQTT telemetry with HMAC-SHA256 authentication and nonce
   replay protection.
3. **Backend:** FastAPI processes telemetry using sliding-window signal
   processing and feature extraction, with TimescaleDB or SQLite storage.
4. **AI engine:** A Random Forest research prototype
   (`ai_engine/models/blast_subsidence_rf.joblib`) classifies feature windows as
   `NORMAL`, `BLAST_TRANSIENT`, or `SUBSIDENCE_PROGRESSIVE`. A mock prediction
   is available when the classifier cannot be loaded or used.
5. **Dashboard:** A Next.js interface presents node status and risk
   trajectories.

## Data Disclaimer

These readings are simulated, not measured. The classifier's training data is
generated programmatically to represent sensor noise, transient vibration, and
progressive tilt.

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

Generate simulated training windows, train the classifier, and save the model:

```powershell
python -m ai_engine.training.train_classifier
```

### Run the AI engine tests

```powershell
python -m pytest ai_engine/tests -q
```
