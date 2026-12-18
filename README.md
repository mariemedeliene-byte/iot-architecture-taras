# iot-architecture-taras

Практична робота 2 «Архітектура та компоненти IoT» - «Розумна теплиця»

Студент: Тарас Денис Миколайович, група alk43. Дисципліна: Технології IoT та SMART-технології. Викладач: О.А. Клименко.

ESP32 з п'ятьма датчиками (DHT22, ємнісний датчик вологості ґрунту, BH1750, MQ-135, DS18B20), п'ятьма актуаторами (насос, вентилятор PWM, фітолампа PWM, серво вікна, нагрівач), MQTT поверх TLS, openHAB 3.x (`.things`, `.items`, `.rules`, `.sitemap`), InfluxDB, Grafana, Telegram.

## Склад

| Шлях | Призначення |
| :--- | :--- |
| `sketch.ino`, `secrets.h.example` | Прошивка ESP32 (Arduino C++). Шаблон `secrets.h.example` містить лише плейсхолдери; свій `secrets.h` створити копіюванням, у git він не потрапляє (`.gitignore`) |
| `diagram.json`, `libraries.txt` | Схема Wokwi (не перевірена в симуляторі) і список бібліотек |
| `openhab/things/greenhouse.things` | MQTT-брокер з TLS, канали, трансформації JSONPATH, Astro, Network, погода, Telegram |
| `openhab/items/greenhouse.items` | Items із семантичними тегами, одиницями, `ga`/`alexa`, віртуальні items |
| `openhab/rules/greenhouse.rules` | Адаптивний клімат, полив за прогнозом, освітлення за фазою, аномалії, аварії, Telegram |
| `openhab/sitemaps`, `persistence`, `services`, `transform` | Інтерфейс, збереження в InfluxDB, конфіг InfluxDB, мапа статусів |
| `infra/mosquitto` | `mosquitto.conf` (TLS 8883), `acl`, інструкція зі сертифікатів |
| `infra/influxdb/setup_influxdb.sh` | Bucket-и з ретенцією 30 діб / 365 діб і задача даунсемплінгу |
| `infra/grafana` | Provisioning джерела даних і дашборд `greenhouse.json` |
| `scripts/export_csv.sh`, `scripts/backup_restore.sh` | Експорт CSV, резервна копія та відновлення конфігурації |

## Запуск (коротко)

1. Скопіювати `secrets.h.example` у `secrets.h` і заповнити (Wi-Fi, брокер, сертифікат CA), зібрати та прошити скетч (плата `esp32:esp32:esp32`).
2. Підняти Mosquitto з `infra/mosquitto`, створити сертифікати та користувачів.
3. Скопіювати каталоги `openhab/*` у конфігурацію openHAB, замінити всі `YOUR_*` на справжні значення.
4. Виконати `infra/influxdb/setup_influxdb.sh`, підключити Grafana provisioning.

## Що перевірено та що ні

Перевірено: скетч компілюється (arduino-cli, ядро esp32:esp32 4.0.0, плата ESP32 Dev Module, без попереджень); JSON/YAML/Bash-файли проходять синтаксичну перевірку; усі items із правил і sitemap існують, усі канали items описані в `.things`.
Не перевірено запуском: робота на ESP32 або в Wokwi, openHAB, Mosquitto, InfluxDB, Grafana, Telegram. 

Не реалізовано: HABPanel (налаштовується через UI), email-звіти з фотографіями (камери немає), Home Assistant-автовиявлення MQTT (виявлення мережі - через Network binding), реальні моделі машинного навчання (правила використовують статистичну адаптацію за історією InfluxDB).

## Що ще не зроблено

- Стенд не запускався: ESP32 або Wokwi, Mosquitto, openHAB, InfluxDB, Grafana і Telegram не перевірялися запуском.
- Сценарії перевірки з розділу 7 звіту не виконувалися, вимірювань і фактичних результатів немає.
- Скриншотів і відео в репозиторії немає.
- Справжній `secrets.h` (Wi-Fi, брокер, сертифікат CA) не створювався; у репозиторії лише `secrets.h.example`.

## Декларація використання ШІ

Відповідно до принципів академічної доброчесності зазначаю, що під час виконання роботи використовувався ШІ-асистент Claude (Anthropic) для: налагодження коду, пошуку довідкової інформації та форматування звітів і документації.

- Інструмент: Claude (Anthropic), через Claude Code.
- Мета: налагодження коду, пошук довідкової інформації, форматування звітів і документації.
- Що увійшло до роботи: прошивка ESP32, конфігурації openHAB, InfluxDB, Grafana і Mosquitto, допоміжні скрипти, текст звіту й README.

Стан перевірки стенда (оновлення): портативні Mosquitto 1883, InfluxDB 8086, openHAB 8080 і Grafana 3000 піднімаються на стандартних портах. Під час першого запуску openHAB 5.2.5 виявлено помилки розбору: `greenhouse.rules` (рядок 199, позиція 27) та `influxdb.persist` (рядок 5, `default`); їх не виправлено. Сценарії S1-S4 і скриншоти стенда Не виконано (роботу зупинено до прогону).
