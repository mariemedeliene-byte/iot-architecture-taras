/*
 * Практична робота 2. Розумна теплиця (ESP32 + 5 датчиків + 5 актуаторів + MQTT/TLS)
 * Дисципліна: Технології IoT та SMART-технології
 *
 * Датчики (етап 1):
 *   DHT22 (GPIO15) - температура/вологість повітря
 *   Ємнісний датчик вологості ґрунту (GPIO34, ADC1)
 *   BH1750 (I2C 0x23, SDA 21, SCL 22) - освітленість
 *   MQ-135 (GPIO35, ADC1) - якість повітря / CO2 (орієнтовно)
 *   DS18B20 (GPIO4, 1-Wire) - температура ґрунту
 * Актуатори (етап 2):
 *   Насос поливу (реле GPIO26) + датчик тиску (GPIO32)
 *   Вентилятор, PWM (GPIO25)
 *   LED фітолампа, PWM-димування (GPIO27)
 *   Сервопривід вікна (GPIO13) + зворотний зв'язок положення (GPIO33)
 *   Нагрівач з терморегулятором (реле GPIO14)
 *   Датчик струму (GPIO36) - сумарний струм актуаторів
 *
 * Бібліотеки: DHT sensor library, Adafruit Unified Sensor, PubSubClient
 * (BH1750 і DS18B20 реалізовано напряму через Wire та 1-Wire без сторонніх бібліотек).
 */
#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <Preferences.h>
#include <Wire.h>
#include <DHT.h>
#include <math.h>
#include "secrets.h"

// ---------------------------------------------------------------- Піни
const uint8_t PIN_DHT        = 15;
const uint8_t PIN_SOIL       = 34;
const uint8_t PIN_MQ135      = 35;
const uint8_t PIN_DS18B20    = 4;
const uint8_t PIN_PUMP       = 26;
const uint8_t PIN_PRESSURE   = 32;
const uint8_t PIN_FAN        = 25;
const uint8_t PIN_GROWLED    = 27;
const uint8_t PIN_SERVO      = 13;
const uint8_t PIN_WIN_FB     = 33;
const uint8_t PIN_HEATER     = 14;
const uint8_t PIN_CURRENT    = 36;
const uint8_t PIN_STATUS_LED = 2;
const uint8_t PIN_SDA        = 21;
const uint8_t PIN_SCL        = 22;

// PWM-канали (для ESP32 Arduino core 2.x; у core 3.x канали призначаються автоматично)
const uint8_t CH_FAN = 0, CH_LED = 1, CH_SERVO = 2;

// ---------------------------------------------------------------- Параметри
const uint32_t SENSOR_PERIOD_MS  = 5000;    // період опитування датчиків
const uint32_t PUBLISH_PERIOD_MS = 10000;   // період публікації в MQTT
const uint32_t ACT_PERIOD_MS     = 500;     // період контролю актуаторів

// Захист і аварійні пороги
const float    MAX_TOTAL_CURRENT_A   = 4.0;     // перевантаження по струму
const float    OVERHEAT_AIR_C        = 38.0;    // аварійний перегрів повітря
const float    HEATER_ABS_MAX_C      = 35.0;    // вище - нагрівач завжди вимкнений
const uint32_t PUMP_MAX_RUN_MS       = 120000;  // максимальний неперервний полив
const uint32_t PUMP_COOLDOWN_MS      = 30000;   // пауза після поливу
const uint32_t PUMP_PRIME_MS         = 3000;    // час набору тиску
const float    PUMP_MIN_PRESSURE_BAR = 0.8;     // нижче - "сухий хід" (немає води)
const uint32_t HEATER_MAX_ON_MS      = 600000;  // максимальний неперервний нагрів
const float    WIN_TOLERANCE_PCT     = 8.0;     // допуск положення вікна
const uint32_t WIN_SETTLE_MS         = 6000;    // час, за який вікно має дійти до цілі

// Калібрування та масштабування
const float ADC_VREF           = 3.3;
const float MQ_RL_KOHM         = 10.0;
const float MQ_PARA            = 116.6020682;   // коефіцієнти кривої MQ-135 (CO2)
const float MQ_PARB            = 2.769034857;
const uint32_t MQ_WARMUP_MS    = 20000;         // скорочений прогрів (повний - десятки годин)
const float CURRENT_V_PER_A    = 0.122;         // ACS712-5A після дільника напруги
const float PRESSURE_BAR_PER_V = 1.5;           // датчик тиску після кондиціонування

// ---------------------------------------------------------------- Топіки
// Ієрархія: greenhouse/<вузол>/<група>/<параметр>
#define T_ROOT "greenhouse/" NODE_ID
const char* T_STATUS     = T_ROOT "/status";
const char* T_DIAG       = T_ROOT "/diagnostics";
const char* T_ALARM      = T_ROOT "/alarm";
const char* T_AIR_T      = T_ROOT "/sensors/air_temperature";
const char* T_AIR_H      = T_ROOT "/sensors/air_humidity";
const char* T_SOIL_M     = T_ROOT "/sensors/soil_moisture";
const char* T_LIGHT      = T_ROOT "/sensors/light";
const char* T_AIRQ       = T_ROOT "/sensors/air_quality";
const char* T_SOIL_T     = T_ROOT "/sensors/soil_temperature";
const char* T_FB_PRESS   = T_ROOT "/feedback/pump_pressure";
const char* T_FB_CURR    = T_ROOT "/feedback/current";
const char* T_FB_WIN     = T_ROOT "/feedback/window_position";
const char* T_PUMP_ST    = T_ROOT "/actuators/pump/state";
const char* T_FAN_ST     = T_ROOT "/actuators/fan/state";
const char* T_LED_ST     = T_ROOT "/actuators/growlight/state";
const char* T_WIN_ST     = T_ROOT "/actuators/window/state";
const char* T_HEAT_ST    = T_ROOT "/actuators/heater/state";
const char* T_MODE_ST    = T_ROOT "/mode/state";
const char* T_CMD_WILD   = T_ROOT "/+/+/set";      // actuators/<x>/set, mode/<x>/set
const char* T_CMD_EMERG  = T_ROOT "/cmd/emergency";
const char* T_CMD_RESET  = T_ROOT "/cmd/reset";
const char* T_CMD_CALIB  = T_ROOT "/cmd/recalibrate";

// ---------------------------------------------------------------- Об'єкти
DHT dht(PIN_DHT, DHT22);
// MQTT_USE_TLS=1 - бойова конфігурація (TLS, порт 8883, перевірка CA); 0 - лише для симуляції у Wokwi
#ifndef MQTT_USE_TLS
#define MQTT_USE_TLS 1
#endif
#if MQTT_USE_TLS
WiFiClientSecure netClient;
#else
WiFiClient netClient;
#endif
PubSubClient mqtt(netClient);
Preferences prefs;

// Дані датчика з валідацією
struct Reading {
  float    value = NAN;
  bool     valid = false;
  uint16_t failCount = 0;
  uint32_t lastOkMs = 0;
};
Reading rAirT, rAirH, rSoil, rLight, rAirQ, rSoilT;
float   pressureBar = 0, currentA = 0, windowPosPct = 0;

// Калібрувальні константи (зберігаються в NVS)
int   soilDryRaw  = 3200;    // ADC у повітрі
int   soilWetRaw  = 1400;    // ADC у воді
float mqR0        = 10.0;    // R0 у чистому повітрі, кОм
float currentZeroV = 1.65;   // нуль датчика струму, В

// Стан актуаторів
struct Actuators {
  bool  pump = false;
  uint8_t fanPct = 0;
  uint8_t ledPct = 0;
  uint8_t windowTargetPct = 0;
  bool  heater = false;
  float heaterSetpointC = 18.0;
} act;

bool autoMode = true;            // AUTO - локальна аварійна логіка активна
bool emergencyLatched = false;   // аварія зафіксована до команди reset
String lastAlarm = "";

uint32_t pumpStartMs = 0, pumpStopMs = 0, heaterStartMs = 0, windowCmdMs = 0;
uint32_t tSensor = 0, tPublish = 0, tAct = 0, tReconnect = 0, tDsConvert = 0;
bool dsConversionPending = false;

// ---------------------------------------------------------------- PWM-обгортки
void pwmInit(uint8_t pin, uint8_t ch, uint32_t freq, uint8_t bits) {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttach(pin, freq, bits);
#else
  ledcSetup(ch, freq, bits);
  ledcAttachPin(pin, ch);
#endif
}
void pwmWrite(uint8_t pin, uint8_t ch, uint32_t duty) {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(pin, duty);
#else
  ledcWrite(ch, duty);
#endif
}

// ---------------------------------------------------------------- Мінімальний 1-Wire для DS18B20
bool owReset() {
  pinMode(PIN_DS18B20, OUTPUT_OPEN_DRAIN);
  digitalWrite(PIN_DS18B20, LOW);
  delayMicroseconds(480);
  digitalWrite(PIN_DS18B20, HIGH);
  delayMicroseconds(70);
  bool present = (digitalRead(PIN_DS18B20) == LOW);
  delayMicroseconds(410);
  return present;
}
void owWriteBit(bool bit) {
  noInterrupts();
  digitalWrite(PIN_DS18B20, LOW);
  delayMicroseconds(bit ? 6 : 60);
  digitalWrite(PIN_DS18B20, HIGH);
  delayMicroseconds(bit ? 64 : 10);
  interrupts();
}
bool owReadBit() {
  noInterrupts();
  digitalWrite(PIN_DS18B20, LOW);
  delayMicroseconds(6);
  digitalWrite(PIN_DS18B20, HIGH);
  delayMicroseconds(9);
  bool bit = digitalRead(PIN_DS18B20);
  delayMicroseconds(55);
  interrupts();
  return bit;
}
void owWrite(uint8_t b) { for (uint8_t i = 0; i < 8; i++) owWriteBit((b >> i) & 1); }
uint8_t owRead() { uint8_t b = 0; for (uint8_t i = 0; i < 8; i++) if (owReadBit()) b |= (1 << i); return b; }
uint8_t owCrc8(const uint8_t* d, uint8_t n) {
  uint8_t crc = 0;
  while (n--) {
    uint8_t in = *d++;
    for (uint8_t i = 0; i < 8; i++) {
      uint8_t mix = (crc ^ in) & 1;
      crc >>= 1;
      if (mix) crc ^= 0x8C;
      in >>= 1;
    }
  }
  return crc;
}
// Запуск вимірювання (єдиний датчик на шині: SKIP ROM + CONVERT T)
bool dsStartConversion() {
  if (!owReset()) return false;
  owWrite(0xCC);
  owWrite(0x44);
  return true;
}
// Читання результату попереднього вимірювання; NAN при помилці CRC/зв'язку
float dsReadTemperature() {
  if (!owReset()) return NAN;
  owWrite(0xCC);
  owWrite(0xBE);
  uint8_t sp[9];
  for (uint8_t i = 0; i < 9; i++) sp[i] = owRead();
  if (owCrc8(sp, 8) != sp[8]) return NAN;
  int16_t raw = (int16_t)((sp[1] << 8) | sp[0]);
  return raw / 16.0f;
}

// ---------------------------------------------------------------- BH1750 (I2C, без бібліотеки)
const uint8_t BH1750_ADDR = 0x23;
bool bhInit() {
  Wire.beginTransmission(BH1750_ADDR);
  Wire.write(0x01);                      // Power on
  if (Wire.endTransmission() != 0) return false;
  Wire.beginTransmission(BH1750_ADDR);
  Wire.write(0x10);                      // Continuous H-resolution mode
  return Wire.endTransmission() == 0;
}
float bhRead() {
  if (Wire.requestFrom((int)BH1750_ADDR, 2) != 2) return NAN;
  uint16_t raw = (Wire.read() << 8) | Wire.read();
  return raw / 1.2f;                     // люкс
}

// ---------------------------------------------------------------- ADC
float adcAvgRaw(uint8_t pin, uint8_t n = 16) {
  uint32_t sum = 0;
  for (uint8_t i = 0; i < n; i++) { sum += analogRead(pin); delayMicroseconds(200); }
  return sum / (float)n;
}
float adcVolts(uint8_t pin, uint8_t n = 16) { return adcAvgRaw(pin, n) * ADC_VREF / 4095.0f; }

float mqRs(float volts) {                // опір датчика, кОм
  if (volts < 0.01f) return NAN;
  return (ADC_VREF / volts - 1.0f) * MQ_RL_KOHM;
}

// ---------------------------------------------------------------- Валідація даних
// Приймає значення, якщо воно у фізичному діапазоні і не стрибнуло занадто різко.
void validate(Reading& r, float v, float lo, float hi, float maxJump) {
  bool ok = !isnan(v) && v >= lo && v <= hi;
  if (ok && r.valid && fabsf(v - r.value) > maxJump) ok = false;
  if (ok) {
    r.value = v; r.valid = true; r.failCount = 0; r.lastOkMs = millis();
  } else {
    if (r.failCount < 65535) r.failCount++;
    if (r.failCount >= 3) r.valid = false;           // 3 помилки поспіль = датчик у відмові
    // одноразовий різкий стрибок приймаємо після 2 повторів - значить зміна справжня
    if (!isnan(v) && v >= lo && v <= hi && r.failCount >= 2) {
      r.value = v; r.valid = true; r.failCount = 0; r.lastOkMs = millis();
    }
  }
}

// ---------------------------------------------------------------- Калібрування
void saveCalibration() {
  prefs.begin("gh-calib", false);
  prefs.putInt("soilDry", soilDryRaw);
  prefs.putInt("soilWet", soilWetRaw);
  prefs.putFloat("mqR0", mqR0);
  prefs.putFloat("curZero", currentZeroV);
  prefs.end();
}

// Автоматичне калібрування при старті:
//  - нуль датчика струму (актуатори вимкнені);
//  - R0 датчика MQ-135 у "чистому" повітрі (припущення: 400 ppm);
//  - верхня межа сухості ґрунту (зонд у повітрі/сухому ґрунті);
//  - вологий край оновлюється самонавчанням під час роботи (див. readSensors).
void calibrateSensors() {
  Serial.println("[CAL] Калібрування датчиків...");
  currentZeroV = adcVolts(PIN_CURRENT, 64);
  Serial.printf("[CAL] нуль датчика струму: %.3f В\n", currentZeroV);

  Serial.printf("[CAL] прогрів MQ-135 %lu мс...\n", (unsigned long)MQ_WARMUP_MS);
  uint32_t t0 = millis();
  while (millis() - t0 < MQ_WARMUP_MS) { digitalWrite(PIN_STATUS_LED, !digitalRead(PIN_STATUS_LED)); delay(250); }
  float rs = mqRs(adcVolts(PIN_MQ135, 64));
  if (!isnan(rs) && rs > 0.5f && rs < 500.0f) {
    mqR0 = rs / powf(400.0f / MQ_PARA, -1.0f / MQ_PARB);
    Serial.printf("[CAL] MQ-135: Rs=%.2f кОм, R0=%.2f кОм\n", rs, mqR0);
  } else {
    Serial.println("[CAL] MQ-135: некоректний Rs, використано збережене R0");
  }

  int raw = (int)adcAvgRaw(PIN_SOIL, 64);
  if (raw > 2000 && raw < 4095) { soilDryRaw = raw; }
  Serial.printf("[CAL] ґрунт: сухо=%d, мокро=%d\n", soilDryRaw, soilWetRaw);
  digitalWrite(PIN_STATUS_LED, LOW);
  saveCalibration();
}

void loadCalibration() {
  prefs.begin("gh-calib", true);
  soilDryRaw   = prefs.getInt("soilDry", soilDryRaw);
  soilWetRaw   = prefs.getInt("soilWet", soilWetRaw);
  mqR0         = prefs.getFloat("mqR0", mqR0);
  currentZeroV = prefs.getFloat("curZero", currentZeroV);
  prefs.end();
}

// ---------------------------------------------------------------- Аварії
void publishAlarm(const String& msg) {
  lastAlarm = msg;
  Serial.println("[ALARM] " + msg);
  if (mqtt.connected()) mqtt.publish(T_ALARM, msg.c_str(), true);
}

// ---------------------------------------------------------------- Керування актуаторами
void setPump(bool on) {
  if (on == act.pump) return;
  if (on) {
    if (emergencyLatched) return;
    if (millis() - pumpStopMs < PUMP_COOLDOWN_MS && pumpStopMs != 0) return;  // пауза між поливами
    pumpStartMs = millis();
  } else {
    pumpStopMs = millis();
  }
  act.pump = on;
  digitalWrite(PIN_PUMP, on ? HIGH : LOW);
}
void setFan(uint8_t pct) {
  act.fanPct = constrain(pct, 0, 100);
  pwmWrite(PIN_FAN, CH_FAN, map(act.fanPct, 0, 100, 0, 255));
}
void setGrowLight(uint8_t pct) {
  if (emergencyLatched) pct = 0;
  act.ledPct = constrain(pct, 0, 100);
  pwmWrite(PIN_GROWLED, CH_LED, map(act.ledPct, 0, 100, 0, 1023));
}
void setHeater(bool on) {
  if (on && (emergencyLatched || (rAirT.valid && rAirT.value >= HEATER_ABS_MAX_C))) on = false;
  if (on && !act.heater) heaterStartMs = millis();
  act.heater = on;
  digitalWrite(PIN_HEATER, on ? HIGH : LOW);
}
void setWindow(uint8_t pct) {
  act.windowTargetPct = constrain(pct, 0, 100);
  windowCmdMs = millis();
  float angle = act.windowTargetPct * 0.9f;                   // 0..100 % = 0..90 градусів
  uint32_t us = 600 + (uint32_t)(angle / 180.0f * 1800.0f);   // 600..2400 мкс
  uint32_t duty = (uint32_t)((float)us / 20000.0f * 65535.0f);
  pwmWrite(PIN_SERVO, CH_SERVO, duty);
}

// Аварійне вимкнення: усі навантаження вимкнено (окрім сценарію перегріву).
void emergencyShutdown(const String& reason, bool coolDown) {
  emergencyLatched = true;
  setPump(false);
  setHeater(false);
  setGrowLight(0);
  if (coolDown) { setFan(100); setWindow(100); }   // перегрів: вентилятор на максимум і вікно відкрити
  else          { setFan(0); }
  publishAlarm("EMERGENCY: " + reason);
}

// ---------------------------------------------------------------- Читання датчиків і самодіагностика
void readSensors() {
  // DHT22 (опитувати частіше за 2 с не можна)
  validate(rAirT, dht.readTemperature(), -40, 80, 15);
  validate(rAirH, dht.readHumidity(), 0, 100, 40);

  // Ґрунт: самонавчання вологого краю
  float soilRaw = adcAvgRaw(PIN_SOIL);
  if (soilRaw > 100 && soilRaw < soilWetRaw) soilWetRaw = (int)soilRaw;
  float soilPct = 100.0f * (soilDryRaw - soilRaw) / (float)(soilDryRaw - soilWetRaw);
  validate(rSoil, constrain(soilPct, 0.0f, 100.0f), 0, 100, 60);
  if (soilRaw < 50 || soilRaw > 4090) rSoil.valid = false;     // обрив/замикання

  validate(rLight, bhRead(), 0, 65535, 70000);

  // MQ-135 -> ppm CO2 (орієнтовне значення)
  float rs = mqRs(adcVolts(PIN_MQ135));
  float ppm = isnan(rs) ? NAN : MQ_PARA * powf(rs / mqR0, -MQ_PARB);
  validate(rAirQ, ppm, 200, 10000, 5000);

  // DS18B20: беремо результат попереднього вимірювання, запускаємо нове
  if (dsConversionPending) validate(rSoilT, dsReadTemperature(), -20, 60, 10);
  dsConversionPending = dsStartConversion();
  if (!dsConversionPending) { if (rSoilT.failCount < 65535) rSoilT.failCount++; if (rSoilT.failCount >= 3) rSoilT.valid = false; }

  // Зворотний зв'язок
  pressureBar  = max(0.0f, (adcVolts(PIN_PRESSURE) - 0.5f) * PRESSURE_BAR_PER_V);
  currentA     = fabsf(adcVolts(PIN_CURRENT) - currentZeroV) / CURRENT_V_PER_A;
  windowPosPct = constrain(adcVolts(PIN_WIN_FB) / ADC_VREF * 100.0f, 0.0f, 100.0f);
}

// Кількість датчиків у відмові (для діагностики)
uint8_t faultySensors() {
  uint8_t n = 0;
  n += !rAirT.valid; n += !rAirH.valid; n += !rSoil.valid;
  n += !rLight.valid; n += !rAirQ.valid; n += !rSoilT.valid;
  return n;
}

// ---------------------------------------------------------------- Логіка захисту й локального керування
void controlActuators() {
  uint32_t now = millis();

  // 1. Захист від перевантаження по струму (feedback)
  if (currentA > MAX_TOTAL_CURRENT_A && !emergencyLatched) {
    emergencyShutdown("перевантаження по струму " + String(currentA, 2) + " А", false);
    return;
  }
  // 2. Аварійний перегрів
  if (rAirT.valid && rAirT.value >= OVERHEAT_AIR_C && !emergencyLatched) {
    emergencyShutdown("перегрів повітря " + String(rAirT.value, 1) + " C", true);
    return;
  }
  // 3. Насос: сухий хід, ліміт часу
  if (act.pump) {
    if (now - pumpStartMs > PUMP_PRIME_MS && pressureBar < PUMP_MIN_PRESSURE_BAR) {
      setPump(false);
      emergencyLatched = true;
      publishAlarm("EMERGENCY: немає води (тиск " + String(pressureBar, 2) + " бар)");
    } else if (now - pumpStartMs > PUMP_MAX_RUN_MS) {
      setPump(false);
      publishAlarm("WARNING: насос вимкнено за лімітом часу");
    }
  }
  // 4. Нагрівач: терморегулятор з гістерезисом 1 C, ліміт часу
  if (act.heater) {
    if (!rAirT.valid || rAirT.value >= act.heaterSetpointC + 0.5f) setHeater(false);
    else if (now - heaterStartMs > HEATER_MAX_ON_MS) { setHeater(false); publishAlarm("WARNING: нагрівач вимкнено за лімітом часу"); }
  } else if (autoMode && rAirT.valid && rAirT.value <= act.heaterSetpointC - 0.5f && !emergencyLatched) {
    setHeater(true);
  }
  // 5. Вікно: контроль положення (заклинювання сервоприводу)
  if (now - windowCmdMs > WIN_SETTLE_MS && fabsf(windowPosPct - act.windowTargetPct) > WIN_TOLERANCE_PCT) {
    windowCmdMs = now;     // не спамити
    publishAlarm("WARNING: вікно не досягло цілі (ціль " + String(act.windowTargetPct) + "%, факт " + String(windowPosPct, 0) + "%)");
  }
  // 6. Локальний резерв при втраті MQTT: терморегулятор вентилятора та вікна
  if (autoMode && !mqtt.connected() && !emergencyLatched && rAirT.valid) {
    if (rAirT.value > 30.0f)      { setFan(100); setWindow(100); }
    else if (rAirT.value < 26.0f) { setFan(20);  setWindow(0); }
  }
}

// ---------------------------------------------------------------- MQTT
void publishFloat(const char* topic, const Reading& r, uint8_t decimals) {
  if (!r.valid) return;                    // недостовірні дані не публікуємо
  char buf[16];
  dtostrf(r.value, 1, decimals, buf);
  mqtt.publish(topic, buf);
}

void publishAll() {
  if (!mqtt.connected()) return;
  publishFloat(T_AIR_T, rAirT, 1);
  publishFloat(T_AIR_H, rAirH, 1);
  publishFloat(T_SOIL_M, rSoil, 1);
  publishFloat(T_LIGHT, rLight, 0);
  publishFloat(T_AIRQ, rAirQ, 0);
  publishFloat(T_SOIL_T, rSoilT, 1);
  char buf[16];
  dtostrf(pressureBar, 1, 2, buf);  mqtt.publish(T_FB_PRESS, buf);
  dtostrf(currentA, 1, 2, buf);     mqtt.publish(T_FB_CURR, buf);
  dtostrf(windowPosPct, 1, 0, buf); mqtt.publish(T_FB_WIN, buf);

  mqtt.publish(T_PUMP_ST, act.pump ? "ON" : "OFF", true);
  mqtt.publish(T_FAN_ST, String(act.fanPct).c_str(), true);
  mqtt.publish(T_LED_ST, String(act.ledPct).c_str(), true);
  mqtt.publish(T_WIN_ST, String(act.windowTargetPct).c_str(), true);
  mqtt.publish(T_HEAT_ST, act.heater ? "ON" : "OFF", true);
  mqtt.publish(T_MODE_ST, autoMode ? "AUTO" : "MANUAL", true);

  // Самодіагностика (JSON; у openHAB розбирається трансформацією JSONPATH)
  char diag[256];
  snprintf(diag, sizeof(diag),
           "{\"rssi\":%d,\"heap\":%u,\"uptime\":%lu,\"faulty_sensors\":%u,\"emergency\":%s}",
           WiFi.RSSI(), (unsigned)ESP.getFreeHeap(), (unsigned long)(millis() / 1000),
           faultySensors(), emergencyLatched ? "true" : "false");
  mqtt.publish(T_DIAG, diag);
  // Показання в Serial Monitor (nan - датчик у відмові або відсутній)
  Serial.printf("[SENS] T=%.1f C, H=%.0f %%, ґрунт %.0f %%, CO2 %.0f ppm, t ґрунту %.1f C | вентилятор %u %%, вікно %u %%, нагрівач %s\n",
                rAirT.valid ? rAirT.value : NAN, rAirH.valid ? rAirH.value : NAN, rSoil.valid ? rSoil.value : NAN,
                rAirQ.valid ? rAirQ.value : NAN, rSoilT.valid ? rSoilT.value : NAN,
                act.fanPct, act.windowTargetPct, act.heater ? "ON" : "OFF");
}

void onMessage(char* topic, byte* payload, unsigned int len) {
  String t(topic), p;
  for (unsigned int i = 0; i < len; i++) p += (char)payload[i];
  p.trim();
  Serial.printf("[MQTT] <- %s = %s\n", topic, p.c_str());
  String base = String(T_ROOT) + "/";

  if (t == T_CMD_EMERG) { emergencyShutdown("ручна аварійна зупинка", false); return; }
  if (t == T_CMD_RESET) { emergencyLatched = false; publishAlarm("OK: аварію скинуто"); return; }
  if (t == T_CMD_CALIB) { calibrateSensors(); return; }

  if (t == base + "mode/mode/set")                 { autoMode = (p == "AUTO"); return; }
  if (t == base + "actuators/heater/setpoint/set") { act.heaterSetpointC = constrain(p.toFloat(), 5.0f, 30.0f); return; }
  if (emergencyLatched) { publishAlarm("WARNING: команду відхилено - активна аварія"); return; }

  if (t == base + "actuators/pump/set")        setPump(p == "ON");
  else if (t == base + "actuators/fan/set")    setFan(p.toInt());
  else if (t == base + "actuators/growlight/set") setGrowLight(p.toInt());
  else if (t == base + "actuators/window/set") setWindow(p.toInt());
  else if (t == base + "actuators/heater/set") setHeater(p == "ON");
}

void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("[WiFi] підключення");
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) { delay(300); Serial.print("."); }
  Serial.println(WiFi.status() == WL_CONNECTED ? " OK " + WiFi.localIP().toString() : " невдало");
}

void connectMqtt() {
  if (mqtt.connected() || WiFi.status() != WL_CONNECTED) return;
  if (millis() - tReconnect < 5000) return;                    // пауза між спробами
  tReconnect = millis();
  String clientId = String("esp32-") + NODE_ID;
  // LWT: брокер сам опублікує "offline", якщо вузол зникне
  if (mqtt.connect(clientId.c_str(), MQTT_USER, MQTT_PASSWORD, T_STATUS, 1, true, "offline")) {
    mqtt.publish(T_STATUS, "online", true);
    mqtt.subscribe(T_CMD_WILD, 1);
    mqtt.subscribe((String(T_ROOT) + "/actuators/heater/setpoint/set").c_str(), 1);
    mqtt.subscribe(T_CMD_EMERG, 1);
    mqtt.subscribe(T_CMD_RESET, 1);
    mqtt.subscribe(T_CMD_CALIB, 1);
    Serial.println(MQTT_USE_TLS ? "[MQTT] підключено (TLS)" : "[MQTT] підключено (без TLS, лише симуляція Wokwi)");
  } else {
    Serial.printf("[MQTT] помилка, rc=%d\n", mqtt.state());
  }
}

// ---------------------------------------------------------------- setup / loop
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== Розумна теплиця ESP32 ===");

  pinMode(PIN_PUMP, OUTPUT);   digitalWrite(PIN_PUMP, LOW);
  pinMode(PIN_HEATER, OUTPUT); digitalWrite(PIN_HEATER, LOW);
  pinMode(PIN_STATUS_LED, OUTPUT);
  pwmInit(PIN_FAN, CH_FAN, 20000, 8);
  pwmInit(PIN_GROWLED, CH_LED, 5000, 10);
  pwmInit(PIN_SERVO, CH_SERVO, 50, 16);
  setFan(0); setGrowLight(0); setWindow(0);

  analogReadResolution(12);
  Wire.begin(PIN_SDA, PIN_SCL);
  dht.begin();

  // Самодіагностика при старті
  bool bhOk = bhInit();
  bool dsOk = owReset();
  Serial.printf("[DIAG] BH1750: %s, DS18B20: %s\n", bhOk ? "OK" : "НЕ ЗНАЙДЕНО", dsOk ? "OK" : "НЕ ЗНАЙДЕНО");

  loadCalibration();
  calibrateSensors();

#if MQTT_USE_TLS
  netClient.setCACert(MQTT_CA_CERT);       // перевірка сертифікату брокера (TLS)
#endif
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMessage);
  mqtt.setBufferSize(512);
  mqtt.setKeepAlive(30);
  connectWifi();
}

void loop() {
  uint32_t now = millis();
  connectWifi();
  connectMqtt();
  mqtt.loop();

  if (now - tSensor >= SENSOR_PERIOD_MS)  { tSensor = now;  readSensors(); }
  if (now - tAct >= ACT_PERIOD_MS)        { tAct = now;     controlActuators(); }
  if (now - tPublish >= PUBLISH_PERIOD_MS){ tPublish = now; publishAll(); }

  digitalWrite(PIN_STATUS_LED, mqtt.connected() && !emergencyLatched ? HIGH : (now / 250) % 2);
}
