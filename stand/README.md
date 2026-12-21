# Стенд для прогону сценаріїв ПР2

Скрипти, якими виконано розділ 7 звіту (19.12.2026). Docker не використовувався: портативні Mosquitto 2.1.4, openHAB 5.2.5 (JDK 21), InfluxDB 2.7.11, Grafana 11.3.0 на одному ПК із Windows, усе на 127.0.0.1.

## Налаштування стенда (як було)

| Компонент | Налаштування |
| :--- | :--- |
| Mosquitto | `listener 1883 127.0.0.1`, `allow_anonymous true`, без TLS і паролів |
| InfluxDB | порт 8086, org `college`, bucket `greenhouse` (30 діб) і `greenhouse_1h` (365 діб), токен локальний, у репозиторій не входить |
| openHAB | порт 8081 (8080 був зайнятий сторонім екземпляром), `conf` - копія `openhab/*` з двома змінами в `.things`: брокер `127.0.0.1:1883` без TLS і облікових даних, вилучено Thing погоди й Telegram; add-on-и: mqtt, astro, network, jsonpath, map, influxdb, basicui |
| `influxdb.cfg` | `url=http://127.0.0.1:8086`, `db=college`, `retentionPolicy=greenhouse`, `token=<локальний токен>` |
| Grafana | provisioning з `infra/grafana` із джерелом даних на `127.0.0.1:8086` і локальним токеном |

## Скрипти

- `run_scenarios.py` - емулює вузол ESP32 (публікує ті самі топіки, що `sketch.ino`) і перевіряє реакцію openHAB через REST: сценарії S1 (день/ніч), S2 (немає води), S3 (перегрів), S4 (обрив MQTT з Last Will), S5 (перевантаження по струму), S6 (TLS брокера), S7 (фаза росту), S8 (резервна копія). Запуск: `python run_scenarios.py --oh http://127.0.0.1:8081 --wait-cron` (потрібен API-токен openHAB у змінній `OH_TOKEN`; залежності: `paho-mqtt`, bash із Git for Windows для S8, openssl для S6).
- `run_tls_test.py` - S6: піднімає окремий Mosquitto із `infra/mosquitto/mosquitto.conf` і `acl` на 127.0.0.1:8883 з тимчасовими сертифікатами та випадковим паролем, перевіряє TLS, автентифікацію й ACL, зупиняє лише власний процес. Шляхи до Mosquitto та openssl задаються змінними `MOSQ_DIR` і `OPENSSL`.
- `results.md`, `results.json` - результати останнього прогону.

Скрипти замінюють вузол емулятором; прошивку запущено окремо у Wokwi (звіт, розділ 7.5).
