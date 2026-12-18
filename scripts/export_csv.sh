#!/usr/bin/env bash
# export_csv.sh - щоденний експорт даних теплиці у CSV (для агрономічного аналізу).
# Потрібні: curl, токен InfluxDB у змінній INFLUX_TOKEN.
set -euo pipefail
INFLUX_URL="${INFLUX_URL:-http://influxdb:8086}"
ORG="${ORG:-college}"
OUT_DIR="${OUT_DIR:-/var/lib/openhab/export}"
mkdir -p "$OUT_DIR"
OUT="$OUT_DIR/greenhouse_$(date +%F).csv"

FLUX='from(bucket: "greenhouse")
  |> range(start: -24h)
  |> filter(fn: (r) => r._field == "value")
  |> filter(fn: (r) => r._measurement =~ /^Greenhouse_(AirTemp|AirHum|SoilMoisture|SoilTemp|Light|AirQ|Current|PumpPressure)$/)
  |> aggregateWindow(every: 5m, fn: mean, createEmpty: false)
  |> pivot(rowKey: ["_time"], columnKey: ["_measurement"], valueColumn: "_value")'

curl -sS --fail -X POST "$INFLUX_URL/api/v2/query?org=$ORG" \
  -H "Authorization: Token ${INFLUX_TOKEN:?INFLUX_TOKEN не задано}" \
  -H "Content-Type: application/vnd.flux" -H "Accept: application/csv" \
  --data "$FLUX" > "$OUT"
echo "CSV збережено: $OUT"
