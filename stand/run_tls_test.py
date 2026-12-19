# -*- coding: utf-8 -*-
"""S6: перевірка TLS-конфігурації брокера ПР2 (infra/mosquitto/mosquitto.conf + acl) на окремому екземплярі Mosquitto.

Піднімає власний Mosquitto на 127.0.0.1:8883 з тимчасовими сертифікатами (openssl) і випадковим паролем,
перевіряє TLS, автентифікацію й ACL клієнтом paho, потім зупиняє ЛИШЕ свій процес за PID.
Перевіряється брокер, а не ESP32 і не TLS-truststore openHAB.
"""
import os
import random
import shutil
import socket
import ssl
import string
import subprocess
import tempfile
import threading
import time

import paho.mqtt.client as mqtt

from run_scenarios import Sc, make_client

MOSQ = os.environ.get("MOSQ_DIR", r"D:\tools\mosquitto")
OPENSSL = os.environ.get("OPENSSL", r"C:\Program Files\Git\usr\bin\openssl.exe")
HERE = os.path.dirname(os.path.abspath(__file__))
INFRA = os.path.normpath(os.path.join(HERE, "..", "infra", "mosquitto"))
PORT = 8883
TOPIC = "greenhouse/gh01/tls_test"


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def try_connect(cafile, user, pw, plain=False, host="127.0.0.1"):
    """Повертає (rc або виняток, текст)."""
    res = {}
    done = threading.Event()
    c = make_client("pr02-tls-" + "".join(random.choices(string.ascii_lowercase, k=5)))
    if user:
        c.username_pw_set(user, pw)
    if not plain:
        c.tls_set(ca_certs=cafile, tls_version=ssl.PROTOCOL_TLS_CLIENT) if cafile else c.tls_set(tls_version=ssl.PROTOCOL_TLS_CLIENT)
    def on_connect(cl, ud, flags, rc, *a):
        res["rc"] = getattr(rc, "value", rc)
        done.set()
    c.on_connect = on_connect
    try:
        c.connect(host, PORT, 5)
    except Exception as e:  # noqa: BLE001
        return None, "%s: %s" % (type(e).__name__, str(e)[:120]), None
    c.loop_start()
    done.wait(6)
    return res.get("rc"), "", c


def sc_tls():
    s = Sc("S6", "TLS-з'єднання з брокером", "Окремий екземпляр Mosquitto із конфігом репозиторію (TLS 1.2, пароль, ACL) на 127.0.0.1:8883 і тимчасовими сертифікатами; клієнт paho перевіряє TLS, автентифікацію й ACL.")
    work = tempfile.mkdtemp(prefix="pr02_tls_")
    proc = None
    try:
        w = lambda f: os.path.join(work, f)
        run([OPENSSL, "genrsa", "-out", w("ca.key"), "2048"])
        run([OPENSSL, "req", "-x509", "-new", "-key", w("ca.key"), "-sha256", "-days", "30", "-subj", "/CN=Greenhouse CA", "-out", w("ca.crt")])
        run([OPENSSL, "genrsa", "-out", w("server.key"), "2048"])
        run([OPENSSL, "req", "-new", "-key", w("server.key"), "-subj", "/CN=mosquitto.local", "-out", w("server.csr")])
        open(w("ext.cnf"), "w").write("subjectAltName=DNS:mosquitto.local,DNS:localhost,IP:127.0.0.1\n")
        r = run([OPENSSL, "x509", "-req", "-in", w("server.csr"), "-CA", w("ca.crt"), "-CAkey", w("ca.key"), "-CAcreateserial", "-days", "30", "-sha256", "-extfile", w("ext.cnf"), "-out", w("server.crt")])
        run([OPENSSL, "genrsa", "-out", w("other.key"), "2048"])
        run([OPENSSL, "req", "-x509", "-new", "-key", w("other.key"), "-sha256", "-days", "30", "-subj", "/CN=Other CA", "-out", w("other.crt")])
        ok = all(os.path.exists(w(f)) for f in ("ca.crt", "server.crt", "server.key"))
        s.step("Генерація CA і сертифіката брокера (openssl, CN=mosquitto.local, SAN DNS/IP)", "файли ca.crt, server.crt, server.key створено", "PASS" if ok else "FAIL", "створено" if ok else r.stderr[:150])
        pw = "".join(random.choices(string.ascii_letters + string.digits, k=14))
        run([os.path.join(MOSQ, "mosquitto_passwd.exe"), "-b", "-c", w("passwd"), "greenhouse", pw])
        shutil.copy(os.path.join(INFRA, "acl"), w("acl"))
        open(w("acl"), "a").write("\nuser probe\ntopic readwrite probe/#\n")
        run([os.path.join(MOSQ, "mosquitto_passwd.exe"), "-b", w("passwd"), "probe", pw])
        conf = open(os.path.join(INFRA, "mosquitto.conf"), encoding="utf-8").read()
        fw = lambda f: w(f).replace("\\", "/")
        conf = (conf.replace("listener 8883", "listener 8883 127.0.0.1").replace("/mosquitto/certs/ca.crt", fw("ca.crt")).replace("/mosquitto/certs/server.crt", fw("server.crt"))
                .replace("/mosquitto/certs/server.key", fw("server.key")).replace("/mosquitto/config/passwd", fw("passwd")).replace("/mosquitto/config/acl", fw("acl"))
                .replace("persistence true", "persistence false").replace("persistence_location /mosquitto/data/", "").replace("log_dest stdout", "log_dest file " + fw("mosq.log")))
        open(w("mosquitto.conf"), "w", encoding="utf-8").write(conf)
        proc = subprocess.Popen([os.path.join(MOSQ, "mosquitto.exe"), "-c", w("mosquitto.conf")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        up = False
        while time.time() - t0 < 15:
            try:
                socket.create_connection(("127.0.0.1", PORT), 1).close()
                up = True
                break
            except OSError:
                time.sleep(0.5)
        s.step("Запуск Mosquitto із конфігом репозиторію (TLS 1.2, allow_anonymous false, acl)", "порт 8883 відкрито", "PASS" if up else "FAIL", "слухає 127.0.0.1:8883" if up else "не запустився")
        if not up:
            return s.finish()
        rc, err, c = try_connect(w("ca.crt"), "greenhouse", pw)
        s.step("TLS + правильний логін/пароль + перевірка сертифіката CA і імені (SAN)", "CONNACK 0 (підключено)", "PASS" if rc == 0 else "FAIL", "rc = %s %s" % (rc, err))
        if rc == 0:
            got = []
            c.on_message = lambda cl, ud, m: got.append(m.payload.decode())
            c.subscribe(TOPIC, 1)
            time.sleep(1)
            c.publish(TOPIC, "tls-ok", 1)
            t = time.time()
            while not got and time.time() - t < 5:
                time.sleep(0.2)
            s.step("Публікація й отримання в дозволеній гілці greenhouse/gh01/#", "повідомлення повернулося через брокер", "PASS" if got == ["tls-ok"] else "FAIL", "отримано: %s" % got)
            # ACL: користувач probe має лише probe/#; greenhouse не повинен туди писати
            rc2, err2, p = try_connect(w("ca.crt"), "probe", pw)
            if rc2 == 0:
                recv = []
                p.on_message = lambda cl, ud, m: recv.append(m.payload.decode())
                p.subscribe("probe/#", 1)
                time.sleep(1)
                c.publish("probe/x", "from-greenhouse", 1)
                time.sleep(3)
                denied = "from-greenhouse" not in recv
                p.publish("probe/x", "control", 1)
                t1 = time.time()
                while "control" not in recv and time.time() - t1 < 5:
                    time.sleep(0.2)
                s.step("ACL: greenhouse публікує в чужу гілку probe/x (контроль: власник probe публікує туди сам)", "повідомлення greenhouse не доставлено, контрольне доставлено",
                       "PASS" if denied and "control" in recv else "FAIL", "отримано проб-клієнтом: %s" % recv)
                p.loop_stop()
                p.disconnect()
            else:
                s.step("ACL: перевірка запису в чужу гілку", "потрібен другий користувач", "NOT_CHECKED", "користувач probe не підключився: %s %s" % (rc2, err2))
            c.loop_stop()
            c.disconnect()
        rc, err, c2 = try_connect(w("ca.crt"), None, None)
        s.step("Підключення без логіна/пароля", "відмова (CONNACK 5 / код 135 у MQTT 5: не авторизовано)", "PASS" if rc in (5, 135) else "FAIL", "rc = %s %s" % (rc, err))
        rc, err, c2 = try_connect(w("ca.crt"), "greenhouse", pw + "x")
        s.step("Неправильний пароль", "відмова (CONNACK 4/5)", "PASS" if rc in (4, 5, 134, 135) else "FAIL", "rc = %s %s" % (rc, err))
        rc, err, c2 = try_connect(w("other.crt"), "greenhouse", pw)
        s.step("Сертифікат брокера не від довіреного CA", "помилка перевірки сертифіката", "PASS" if rc is None and "erif" in err else "FAIL", "rc = %s %s" % (rc, err))
        rc, err, c2 = try_connect(None, "greenhouse", pw, plain=True)
        s.step("Незашифроване MQTT на порт 8883", "з'єднання не встановлюється", "PASS" if rc != 0 else "FAIL", "rc = %s %s" % (rc, err))
        s.step("TLS на боці ESP32 (WiFiClientSecure.setCACert) і довіра truststore openHAB до CA", "Thing mqtt:broker ONLINE за TLS", "NOT_CHECKED", "не перевірено: потрібні ESP32/Wokwi і truststore.jks; стенд openHAB працює з брокером без TLS")
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except Exception:  # noqa: BLE001
                proc.kill()
        shutil.rmtree(work, ignore_errors=True)
    return s.finish()
