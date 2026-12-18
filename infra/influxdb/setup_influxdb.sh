#!/usr/bin/env bash
# setup_influxdb.sh - створення bucket-ів із політиками ретенції та задачі даунсемплінгу.
# Потрібен встановлений CLI `influx` і токен адміністратора в змінній INFLUX_TOKEN.
set -euo pipefail
ORG="${ORG:-college}"

# Сирі дані: зберігаються 30 діб
influx bucket create --name greenhouse     --org "$ORG" --retention 30d
# Погодинні середні: зберігаються 365 діб
influx bucket create --name greenhouse_1h  --org "$ORG" --retention 365d

# Задача даунсемплінгу: щогодини переносить середні значення у greenhouse_1h
influx task create --org "$ORG" <<'FLUX'
option task = {name: "greenhouse_downsample_1h", every: 1h}

from(bucket: "greenhouse")
  |> range(start: -task.every)
  |> filter(fn: (r) => r._field == "value")
  |> filter(fn: (r) => r._measurement =~ /^Greenhouse_(AirTemp|AirHum|SoilMoisture|SoilTemp|Light|AirQ|Current|PumpPressure)$/)
  |> aggregateWindow(every: 1h, fn: mean, createEmpty: false)
  |> to(bucket: "greenhouse_1h", org: "college")
FLUX
echo "InfluxDB: bucket-и та задачу створено."
