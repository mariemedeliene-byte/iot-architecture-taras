# iot-architecture-taras

Практична робота 2 «Архітектура та компоненти IoT» - «Розумна теплиця»

Студент: Тарас Денис Миколайович, група alk43. Дисципліна: Технології IoT та SMART-технології. Викладач: О.А. Клименко.

ESP32 з п'ятьма датчиками (DHT22, ємнісний датчик вологості ґрунту, BH1750, MQ-135, DS18B20), п'ятьма актуаторами (насос, вентилятор PWM, фітолампа PWM, серво вікна, нагрівач), MQTT поверх TLS, openHAB 3.x (`.things`, `.items`, `.rules`, `.sitemap`), InfluxDB, Grafana, Telegram.

## Склад

| Шлях | Призначення |
| :--- | :--- |
| `sketch.ino`, `secrets.h.example` | Прошивка ESP32 (Arduino C++). Шаблон `secrets.h.example` містить лише плейсхолдери; свій `secrets.h` створити копіюванням, у git він не потрапляє (`.gitignore`) |
| `diagram.json`, `libraries.txt` | Схема Wokwi і список бібліотек |
| `openhab/things/greenhouse.things` | MQTT-брокер з TLS, канали, трансформації JSONPATH, Astro, Network, погода, Telegram |
| `openhab/items/greenhouse.items` | Items із семантичними тегами, одиницями, `ga`/`alexa`, віртуальні items |
| `openhab/rules/greenhouse.rules` | Адаптивний клімат, полив за прогнозом, освітлення за фазою, аномалії, аварії, Telegram |
| `openhab/sitemaps`, `persistence`, `services`, `transform` | Інтерфейс, збереження в InfluxDB, конфіг InfluxDB, мапа статусів |
| `infra/mosquitto` | `mosquitto.conf` (TLS 8883), `acl`, інструкція зі сертифікатів |
| `infra/influxdb/setup_influxdb.sh` | Bucket-и з ретенцією 30 діб / 365 діб і задача даунсемплінгу |
| `infra/grafana` | Provisioning джерела даних і дашборд `greenhouse.json` |
| `scripts/export_csv.sh`, `scripts/backup_restore.sh` | Експорт CSV, резервна копія та відновлення конфігурації |
| `stand/` | Скрипти прогону сценаріїв на портативному стенді (емулятор вузла, перевірка TLS брокера), результати `results.md`/`results.json` |
| `docs/screenshots/` | Скриншоти стенда (openHAB, Grafana, журнали) |

## Запуск (коротко)

1. Скопіювати `secrets.h.example` у `secrets.h` і заповнити (Wi-Fi, брокер, сертифікат CA), зібрати та прошити скетч (плата `esp32:esp32:esp32`).
2. Підняти Mosquitto з `infra/mosquitto`, створити сертифікати та користувачів.
3. Скопіювати каталоги `openhab/*` у конфігурацію openHAB, замінити всі `YOUR_*` на справжні значення.
4. Виконати `infra/influxdb/setup_influxdb.sh`, підключити Grafana provisioning.

## Що перевірено

Перевірено статично: скетч компілюється (arduino-cli, ядро esp32:esp32 4.0.0, плата ESP32 Dev Module, без попереджень); JSON/YAML/Bash-файли проходять синтаксичну перевірку; усі items із правил і sitemap існують, усі канали items описані в `.things`.

Перевірено запуском (19.12.2026, Windows без Docker, портативні Mosquitto 2.1.4, openHAB 5.2.5, InfluxDB 2.7.11, Grafana 11.3.0): конфігурацію openHAB завантажено на реальній платформі, прогнано 10 сценаріїв із розділу 7 звіту (вузол ESP32 емулювався скриптом `stand/run_scenarios.py`), зроблено скриншоти (`docs/screenshots/`). Результат: сценарій 10 (резервна копія й відновлення) пройдено, решту пройдено частково (перевірено бік брокера, openHAB, InfluxDB, Grafana; прошивку запущено у Wokwi), сценаріїв «не пройдено» немає. Деталі й таблиці кроків: `stand/results.md`, звіт, розділ 7.

Помилки, виявлені запуском і виправлені в цьому репозиторії: `greenhouse.rules` рядок 199 (змінна `end` - зарезервоване слово, перейменована на `endTime`), `influxdb.persist` рядок 5 (вилучено `default = everyChange`), ключі `influxdb.cfg` (`db`/`retentionPolicy` замість `organization`/`bucket`), теги items, одиниця VPD, перевірка Telegram-дій на `null`, `Weather_RainProb` (завжди NULL: у Thing погоди немає каналу ймовірності опадів, замінено на `Weather_Rain03..12` - прогноз у мм, правило поливу сумує їх за 12 год, поріг 1 мм), `now.millis` у правилі аномалій (не підтримується в openHAB 5, замінено на `now.toInstant.toEpochMilli`).

Перевірено у симуляторі Wokwi (20.12.2026, каталог `wokwi/`, скриншоти `PR02_14`, `PR02_15`): прошивка запускається, виконує самодіагностику й калібрування (нуль датчика струму, прогрів MQ-135, межі датчика ґрунту), підключається до Wi-Fi і до публічного MQTT-брокера без TLS (у Wokwi немає локального брокера, тому `MQTT_USE_TLS=0`). У симуляції DS18B20 знайдено, BH1750 - ні: Wokwi не має такої деталі (помилка «Board not found board-bh1750»), тому BH1750 перевірено лише компіляцією, а прошивка коректно повідомляє «НЕ ЗНАЙДЕНО» і продовжує роботу. Повну збірку з TLS (`MQTT_USE_TLS=1`, `secrets.h.example`) скомпільовано: 85% flash.

Перевірено на стенді (20.12.2026): Telegram-бот підключено до openHAB (Thing ONLINE), аварійні повідомлення з правил приходять у чат (`docs/screenshots/PR02_16_telegram.png`; рядок з «�����» у знімку - тест із помилковим кодуванням команди, не помилка правила). Під час перевірки знайдено й виправлено помилку: `sendTelegram` обробляє текст як `String.format`, тож `%` у повідомленні ламав правило; тепер текст передається як аргумент `"%s"`.

Email-звіт (`scripts/email_report.py`, потрібен `pip install matplotlib`): статистика з InfluxDB за період (мін/макс/середнє по шести показниках, кількість аварій) і графік у HTML-листі через SMTP (дані доступу в `.env.smtp`, поза git). Лист отримано, знімок `docs/screenshots/PR02_17_email_report.png`. Лист містить графік показників; графік будувався з тестових даних стенду (емульований вузол), лічильник аварій 0, бо `Greenhouse_Alarm` не зберігається в InfluxDB.

Перевірено на стенді (21.12.2026): Telegram-команди (логіка правила - оновленням item `Telegram_LastMessage`: `/status`, `/phase` з аргументом, українські назви, `/phase_seedling|vegetative|flowering`, `@імя_бота`, помилкова фаза ігнорується; крім того користувач вручну відправив `/status` і `/phase` у реальний Telegram, відповіді бота отримано), правило детекції аномалій (CO2 900 ppm дало `Аномалія ... z=4,1` у журналі), `scripts/export_csv.sh` (CSV на 24 рядки), Network binding (Thing `pingdevice:esp32` вказує на `127.0.0.1` - емулятор на тому ж ПК, ONLINE), прогнозований полив (cron виконується без помилок; уночі не поливає за дизайном).

Перевірено на стенді: OpenWeatherMap (Thing ONLINE, `Weather_Temp` і `Weather_Rain03..12` приходять у openHAB) і HABPanel (`openhab/habpanel/`, чотири екрани для різних операторів, скриншоти `docs/screenshots/PR02_habpanel_*.png`).

## Декларація використання ШІ

Відповідно до принципів академічної доброчесності зазначаю, що під час виконання роботи використовувався ШІ-асистент Claude (Anthropic) для: генерації й налагодження конфігурації openHAB, скриптів стенда й експорту, прошивки для емулятора Wokwi та оформлення звіту.

- Інструмент: Claude (Claude Code, Anthropic).
- Мета: генерація й налагодження конфігурації openHAB (.things, .items, .rules, .sitemap), скриптів стенда й експорту, прошивки для емулятора Wokwi, оформлення й скорочення звіту.
- Фрагменти, що увійшли до роботи: правила openHAB, описи items і things, sitemap, скрипти стенда й експорту, прошивка для Wokwi, текст звіту й README.
