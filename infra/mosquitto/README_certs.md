# Генерація сертифікатів для Mosquitto (виконується на сервері, ключі не комітяться)

```bash
# 1. Власний центр сертифікації
openssl genrsa -out ca.key 4096
openssl req -x509 -new -key ca.key -sha256 -days 825 -subj "/CN=Greenhouse CA" -out ca.crt
# 2. Сертифікат брокера (CN має збігатися з host у .things і secrets.h)
openssl genrsa -out server.key 2048
openssl req -new -key server.key -subj "/CN=mosquitto.local" -out server.csr
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 825 -sha256 \
  -extfile <(printf "subjectAltName=DNS:mosquitto.local") -out server.crt
# 3. Користувачі
mosquitto_passwd -c passwd greenhouse
# 4. Довіра openHAB до CA (truststore JVM openHAB)
keytool -importcert -alias greenhouse-ca -file ca.crt -keystore $OPENHAB_USERDATA/etc/truststore.jks
```

Вміст `ca.crt` вставляється у `MQTT_CA_CERT` у `secrets.h` (лише публічний сертифікат CA).
