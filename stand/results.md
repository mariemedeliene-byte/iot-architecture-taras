# Результати сценаріїв ПР2

Дата: 2026-12-19 19:00:37. Брокер: 127.0.0.1:1883, openHAB: http://127.0.0.1:8081.
Примітка: вузол ESP32 емулюється скриптом `run_scenarios.py`; перевіряється реакція Mosquitto/openHAB, а не прошивка.

## S1. Режим день/ніч - PASS

Вузол передає денні й нічні показники; перевіряється прийом у openHAB, розрахункові items і (за --wait-cron) реакція cron-правил.

| Крок | Очікувано | Фактично | Результат |
| :--- | :--- | :--- | :---: |
| Прочитати висоту Сонця (Astro) | значення доступне (інформаційно) | Astro_SunElevation = -27.402582498270164 ° (ніч) | PASS |
| День: публікація light=25000, air_temperature=26.0 | Greenhouse_Light == 25000  | Greenhouse_Light = 25000 lx | PASS |
| День: перевірка температури повітря | Greenhouse_AirTemp == 26.0  | Greenhouse_AirTemp = 26 °C | PASS |
| День: правило 'точка роси та VPD' | Greenhouse_DewPoint має числове значення | Greenhouse_DewPoint = 17.632036709740795 °C | PASS |
| Ніч: публікація light=5, air_temperature=17.5 | Greenhouse_Light == 5  | Greenhouse_Light = 5 lx | PASS |
| Ніч: перевірка температури повітря | Greenhouse_AirTemp == 17.5  | Greenhouse_AirTemp = 17.5 °C | PASS |
| Очікування cron-правил (адаптивний клімат, освітлення за фазою) | openHAB надсилає команди в actuators/fan/set та actuators/growlight/set | fan/set: ['15']; growlight/set: ['50'] | PASS |

## S2. Відсутність води - PASS

Насос працює, тиск нижче 0.8 бар: вузол (емульований) вимикає насос і публікує EMERGENCY; перевіряється реакція openHAB.

| Крок | Очікувано | Фактично | Результат |
| :--- | :--- | :--- | :---: |
| Вузол повідомляє: насос ON | Greenhouse_Pump: ON | Greenhouse_Pump = ON | PASS |
| Публікація тиску 0.30 бар | Greenhouse_PumpPressure <= 0.8  | Greenhouse_PumpPressure = 0.30 | PASS |
| Публікація аварії в greenhouse/gh01/alarm | Greenhouse_Alarm: починається з EMERGENCY | Greenhouse_Alarm = EMERGENCY: немає води (тиск 0.30 бар) | PASS |
| Насос вимкнено | Greenhouse_Pump: OFF | Greenhouse_Pump = OFF | PASS |
| Правило блокує автоматику openHAB | Greenhouse_AutoEnabled: OFF (правило блокує автоматику) | Greenhouse_AutoEnabled = OFF | PASS |
| Вимкнення насоса логікою ESP32 (PUMP_MIN_PRESSURE_BAR=0.8) | прошивка сама вимикає насос | емуляція: перевіряється лише бік openHAB; прошивку перевіряє Wokwi/ESP32 | не перевірено |
| Скидання аварії: автоматика знову дозволена | Greenhouse_AutoEnabled: ON | Greenhouse_AutoEnabled = ON | PASS |

## S3. Перегрів - PASS

Температура повітря >= 38 C: вузол (емульований) переходить в аварію, вмикає вентилятор і вікно на 100 %, вимикає нагрівач.

| Крок | Очікувано | Фактично | Результат |
| :--- | :--- | :--- | :---: |
| Публікація air_temperature=38.5 | Greenhouse_AirTemp >= 38.0  | Greenhouse_AirTemp = 38.5 °C | PASS |
| Публікація аварії | Greenhouse_Alarm: EMERGENCY: перегрів ... | Greenhouse_Alarm = EMERGENCY: перегрів повітря 38.5 C | PASS |
| Стан вентилятора 100 % | Greenhouse_Fan >= 100  | Greenhouse_Fan = 100 | PASS |
| Стан вікна 100 % | Greenhouse_Window >= 100  | Greenhouse_Window = 100 | PASS |
| Нагрівач вимкнено | Greenhouse_Heater: OFF | Greenhouse_Heater = OFF | PASS |
| Правило блокує автоматику | Greenhouse_AutoEnabled: OFF | Greenhouse_AutoEnabled = OFF | PASS |
| Поріг OVERHEAT_AIR_C=38 і аварійні дії в прошивці | прошивка сама виконує аварію | емуляція: перевіряється лише бік openHAB | не перевірено |

## S4. Обрив MQTT - PASS

Вузол з LWT втрачає з'єднання без DISCONNECT: брокер публікує offline; перевіряється статус вузла й Thing, потім відновлення.

| Крок | Очікувано | Фактично | Результат |
| :--- | :--- | :--- | :---: |
| Вузол підключився, status=online | Greenhouse_NodeStatus: online | Greenhouse_NodeStatus = online | PASS |
| Статус Thing climate | ONLINE | status = ONLINE | PASS |
| Брокер публікує LWT | Greenhouse_NodeStatus: offline (LWT від брокера) | Greenhouse_NodeStatus = offline | PASS |
| Статус Thing climate після обриву | OFFLINE (availabilityTopic) | status = OFFLINE | PASS |
| Локальний резервний режим ESP32 (>30 C: вентилятор і вікно 100 %, <26 C: 20 % і 0) | прошивка працює автономно | перевіряється лише на ESP32/Wokwi | не перевірено |
| Відновлення зв'язку | Greenhouse_NodeStatus: online | Greenhouse_NodeStatus = online | PASS |

## S5. Перевантаження по струму - PASS

Сумарний струм > 4 А: вузол (емульований) вимикає всі навантаження й фіксує аварію; перевіряється реакція openHAB.

| Крок | Очікувано | Фактично | Результат |
| :--- | :--- | :--- | :---: |
| Публікація feedback/current = 4.60 А | Greenhouse_Current >= 4.0  | Greenhouse_Current = 4.6 A | PASS |
| Публікація аварії | Greenhouse_Alarm: EMERGENCY: перевантаження по струму | Greenhouse_Alarm = EMERGENCY: перевантаження по струму (4.60 А) | PASS |
| Насос вимкнено | Greenhouse_Pump: OFF | Greenhouse_Pump = OFF | PASS |
| Нагрівач вимкнено | Greenhouse_Heater: OFF | Greenhouse_Heater = OFF | PASS |
| Вентилятор 0 % | Greenhouse_Fan <= 0  | Greenhouse_Fan = 0 | PASS |
| Фітолампа 0 % | Greenhouse_GrowLight <= 0  | Greenhouse_GrowLight = 0 | PASS |
| Правило блокує автоматику | Greenhouse_AutoEnabled: OFF | Greenhouse_AutoEnabled = OFF | PASS |
| Поріг 4 А і вимкнення навантажень у прошивці | прошивка сама виконує аварію | емуляція: перевіряється лише бік openHAB | не перевірено |

## S6. TLS-з'єднання з брокером - PASS

Окремий екземпляр Mosquitto із конфігом репозиторію (TLS 1.2, пароль, ACL) на 127.0.0.1:8883 і тимчасовими сертифікатами; клієнт paho перевіряє TLS, автентифікацію й ACL.

| Крок | Очікувано | Фактично | Результат |
| :--- | :--- | :--- | :---: |
| Генерація CA і сертифіката брокера (openssl, CN=mosquitto.local, SAN DNS/IP) | файли ca.crt, server.crt, server.key створено | створено | PASS |
| Запуск Mosquitto із конфігом репозиторію (TLS 1.2, allow_anonymous false, acl) | порт 8883 відкрито | слухає 127.0.0.1:8883 | PASS |
| TLS + правильний логін/пароль + перевірка сертифіката CA і імені (SAN) | CONNACK 0 (підключено) | rc = 0  | PASS |
| Публікація й отримання в дозволеній гілці greenhouse/gh01/# | повідомлення повернулося через брокер | отримано: ['tls-ok'] | PASS |
| ACL: greenhouse публікує в чужу гілку probe/x (контроль: власник probe публікує туди сам) | повідомлення greenhouse не доставлено, контрольне доставлено | отримано проб-клієнтом: ['control'] | PASS |
| Підключення без логіна/пароля | відмова (CONNACK 5 / код 135 у MQTT 5: не авторизовано) | rc = 135  | PASS |
| Неправильний пароль | відмова (CONNACK 4/5) | rc = 135  | PASS |
| Сертифікат брокера не від довіреного CA | помилка перевірки сертифіката | rc = None SSLCertVerificationError: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate in certificate chain (_ssl.c:1006) | PASS |
| Незашифроване MQTT на порт 8883 | з'єднання не встановлюється | rc = None  | PASS |
| TLS на боці ESP32 (WiFiClientSecure.setCACert) і довіра truststore openHAB до CA | Thing mqtt:broker ONLINE за TLS | не перевірено: потрібні ESP32/Wokwi і truststore.jks; стенд openHAB працює з брокером без TLS | не перевірено |

## S7. Сезонна зміна фази росту - PASS

Фаза Flowering (замість команди Telegram /phase flowering - пряма зміна item): цільова температура й фотоперіод мають змінитися за cron-правилами (поріг поливу цим сценарієм не перевіряється).

| Крок | Очікувано | Фактично | Результат |
| :--- | :--- | :--- | :---: |
| Початкове значення Greenhouse_PhotoHours (фаза Vegetative) | інформаційно | Greenhouse_PhotoHours = 16; Greenhouse_Phase = Vegetative | PASS |
| Зміна фази на Flowering (REST-команда) | Greenhouse_Phase: Flowering | Greenhouse_Phase = Flowering | PASS |
| Команда Telegram /phase flowering | Telegram-бот змінює фазу | бот не налаштовано (немає токена) | не перевірено |
| Правило освітлення за фазою (cron раз на 5 хв) | Greenhouse_PhotoHours = 12 (Flowering) | Greenhouse_PhotoHours = 12 | PASS |
| Правило адаптивного клімату: цільова температура для Flowering (ніч: базово 17 C, корекція не більше +-2) | Greenhouse_ClimateTarget у межах 17 +- 2 | Greenhouse_ClimateTarget = 16.095826830469292 °C; Astro_SunElevation = -28.99115844276185 ° | PASS |
| Повернення фази Vegetative | Greenhouse_Phase: Vegetative | Greenhouse_Phase = Vegetative | PASS |

## S8. Резервна копія й відновлення - PASS

scripts/backup_restore.sh backup створює tar.gz конфігурації openHAB; restore розгортає його в порожній тестовий каталог; вміст порівнюється з оригіналом.

| Крок | Очікувано | Фактично | Результат |
| :--- | :--- | :--- | :---: |
| backup_restore.sh backup | код 0, створено архів tar.gz | код 0; Резервну копію створено: <tmp>/arch/greenhouse-config-20261219-191002.tar.gz | PASS |
| Розмір архіву | > 0 | 11774 байт | PASS |
| backup_restore.sh restore у порожній каталог | код 0 | код 0; Конфігурацію відновлено з <tmp>/arch/greenhouse-config-20261219-191002.tar.gz. Перезапустіть openHAB: systemctl restart openhab | PASS |
| Порівняння 19 файлів оригіналу й відновленого каталогу | усі файли збігаються байт у байт | розбіжності: немає | PASS |
| Неіснуючий архів | restore відхиляє відсутній архів (код != 0) | restore неіснуючого файлу завершився помилкою | PASS |
