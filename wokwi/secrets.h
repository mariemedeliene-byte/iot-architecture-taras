// secrets.h для симулятора Wokwi. НЕ для бойового запуску.
// У Wokwi немає доступу до локального брокера, тому використано публічний брокер без TLS і без паролів.
#pragma once
#define MQTT_USE_TLS     0
#define WIFI_SSID        "Wokwi-GUEST"
#define WIFI_PASSWORD    ""
#define MQTT_HOST        "broker.hivemq.com"
#define MQTT_PORT        1883
#define MQTT_USER        ""
#define MQTT_PASSWORD    ""
#define NODE_ID          "gh01-alk43-taras"
static const char MQTT_CA_CERT[] PROGMEM = "";
