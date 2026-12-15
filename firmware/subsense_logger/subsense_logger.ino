// SUBSENSE data logger: ESP32-S3 + MPU6050.
// Prints one JSON line per sample at 50 Hz for tools/record_node.py.
// Not yet run on hardware. Check the pins against your board first.

#include <Arduino.h>
#include <WiFi.h>
#include <Wire.h>
#include <math.h>
#include <sys/time.h>
#include <time.h>

// Wi-Fi is used only to get the time (NTP). Fill in locally; do not commit.
// Left unchanged, the logger starts without it and timestamps count from 1970,
// which is fine for the tabletop survey but not for long recordings.
const char *WIFI_SSID = "YOUR_WIFI_NAME";
const char *WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char *NODE_ID = "N01";
const char *ZONE_ID = "Z01";

// Pins from docs/images/hardware-design.jpg. On ESP32-S3 modules with octal
// PSRAM, GPIO35-37 are not available: move SDA/SCL to GPIO8/GPIO9.
const int PIN_SDA = 36;
const int PIN_SCL = 37;
const int PIN_VIBRATION = 4;  // digital D0 of the vibration module

const uint8_t MPU_ADDRESS = 0x68;
const uint32_t SAMPLE_PERIOD_US = 20000;  // 50 Hz
const float COUNTS_PER_G = 16384.0f;      // +/-2 g range
const float GRAVITY = 9.80665f;

uint32_t nextSample = 0;

void writeRegister(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU_ADDRESS);
  Wire.write(reg);
  Wire.write(value);
  Wire.endTransmission();
}

bool readSensor(int16_t &ax, int16_t &ay, int16_t &az, int16_t &temperature) {
  Wire.beginTransmission(MPU_ADDRESS);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(MPU_ADDRESS, (uint8_t)8) != 8) return false;
  int16_t values[4];
  for (int i = 0; i < 4; i++) {
    int high = Wire.read();
    int low = Wire.read();
    values[i] = (int16_t)((high << 8) | low);
  }
  ax = values[0];
  ay = values[1];
  az = values[2];
  temperature = values[3];
  return true;
}

void setup() {
  Serial.begin(921600);
  pinMode(PIN_VIBRATION, INPUT);
  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(400000);
  writeRegister(0x6B, 0x01);  // wake, gyro X clock
  writeRegister(0x1A, 0x04);  // low-pass about 21 Hz, below half the sample rate
  writeRegister(0x1C, 0x00);  // accelerometer +/-2 g

  if (strcmp(WIFI_SSID, "YOUR_WIFI_NAME") != 0) {
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    while (WiFi.status() != WL_CONNECTED) delay(500);
    configTime(0, 0, "pool.ntp.org");
    while (time(nullptr) < 1700000000) delay(200);
  }
  nextSample = micros();
}

void loop() {
  if ((int32_t)(micros() - nextSample) < 0) return;
  nextSample += SAMPLE_PERIOD_US;

  int16_t rawX, rawY, rawZ, rawTemperature;
  if (!readSensor(rawX, rawY, rawZ, rawTemperature)) return;

  struct timeval now;
  gettimeofday(&now, nullptr);
  struct tm utc;
  gmtime_r(&now.tv_sec, &utc);
  char stamp[24];
  strftime(stamp, sizeof(stamp), "%Y-%m-%dT%H:%M:%S", &utc);

  float x = rawX / COUNTS_PER_G * GRAVITY;
  float y = rawY / COUNTS_PER_G * GRAVITY;
  float z = rawZ / COUNTS_PER_G * GRAVITY;
  float tiltX = atan2f(x, hypotf(y, z)) * 180.0f / PI;
  float tiltY = atan2f(y, hypotf(x, z)) * 180.0f / PI;
  float celsius = rawTemperature / 340.0f + 36.53f;
  int vibration = digitalRead(PIN_VIBRATION) ? 1023 : 0;

  Serial.printf(
      "{\"timestamp\":\"%s.%03ldZ\",\"node_id\":\"%s\",\"zone_id\":\"%s\","
      "\"accel_x\":%.5f,\"accel_y\":%.5f,\"accel_z\":%.5f,"
      "\"tilt_x\":%.4f,\"tilt_y\":%.4f,\"vibration\":%d,"
      "\"temperature_c\":%.2f}\n",
      stamp, (long)(now.tv_usec / 1000), NODE_ID, ZONE_ID, x, y, z, tiltX,
      tiltY, vibration, celsius);
}
