# -*- coding: utf-8 -*-
"""Сценарії тестування ПР2 (розумна теплиця): день/ніч, відсутність води, перегрів, обрив MQTT.

Скрипт грає роль вузла ESP32 (публікує ті самі теми, що й sketch.ino) і перевіряє
реакцію openHAB через REST (стани items та статус Thing). Нічого не вигадує:
якщо перевірку неможливо виконати, крок отримує статус NOT_CHECKED з причиною.
Результати: results.json і results.md поруч зі скриптом (розділ 7 звіту).

Запуск (стенд має бути піднятий, див. stand/README.md):
  python run_scenarios.py --oh http://127.0.0.1:8081 --oh-token <токен API openHAB або змінна OH_TOKEN>
  ... --wait-cron   також чекати реакції cron-правил (до ~5.5 хв на сценарій)
"""
import argparse
import base64
import datetime as dt
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import paho.mqtt.client as mqtt

ROOT = "greenhouse/gh01"
HERE = os.path.dirname(os.path.abspath(__file__))
THING_CLIMATE = "mqtt:topic:mosq:climate"


# ---------------------------------------------------------------- MQTT
def make_client(cid, **kw):
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, **kw)
    except AttributeError:  # paho 1.x
        return mqtt.Client(client_id=cid, **kw)


class Node:
    """Емулятор вузла ESP32 + пасивний слухач усіх тем вузла."""

    def __init__(self, host, port):
        self.host, self.port = host, port
        self.log = []  # (час, тема, payload)
        self.lock = threading.Lock()
        self.c = make_client("pr02-scenarios")
        self.c.on_message = self._on_msg
        self.c.connect(host, port, 30)
        self.c.subscribe(ROOT + "/#", 1)
        self.c.loop_start()

    def _on_msg(self, c, u, m):
        with self.lock:
            self.log.append((time.time(), m.topic, m.payload.decode("utf-8", "replace")))

    def pub(self, sub_topic, payload, retain=False):
        r = self.c.publish(ROOT + "/" + sub_topic, str(payload), qos=1, retain=retain)
        r.wait_for_publish(5)

    def seen(self, sub_topic, since):
        t = ROOT + "/" + sub_topic
        with self.lock:
            return [(ts, p) for ts, tp, p in self.log if tp == t and ts >= since]

    def close(self):
        self.c.loop_stop()
        self.c.disconnect()


# ---------------------------------------------------------------- openHAB REST
class OH:
    def __init__(self, base, token):
        self.base, self.token = base.rstrip("/"), token

    def _get(self, path):
        req = urllib.request.Request(self.base + path)
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.read().decode("utf-8")

    def state(self, item):
        try:
            return self._get("/rest/items/%s/state" % urllib.parse.quote(item)).strip()
        except Exception as e:  # noqa: BLE001
            return "ERR:%s" % e

    def thing_status(self, uid):
        try:
            return json.loads(self._get("/rest/things/%s/status" % urllib.parse.quote(uid, safe=":"))).get("status")
        except Exception as e:  # noqa: BLE001
            return "ERR:%s" % e

    def command(self, item, value):
        req = urllib.request.Request(self.base + "/rest/items/%s" % urllib.parse.quote(item), data=value.encode("utf-8"), method="POST")
        req.add_header("Content-Type", "text/plain")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        urllib.request.urlopen(req, timeout=5).read()

    def alive(self):
        try:
            self._get("/rest/")
            return True
        except Exception:  # noqa: BLE001
            return False


def num(s):
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)", s or "")
    return float(m.group(1)) if m else None


def wait_for(fn, timeout=12.0, step=0.5):
    """Повертає (ok, останнє значення)."""
    end, val = time.time() + timeout, None
    while True:
        val = fn()
        if val[0]:
            return True, val[1]
        if time.time() > end:
            return False, val[1]
        time.sleep(step)


# ---------------------------------------------------------------- сценарії
class Sc:
    def __init__(self, sid, name, desc):
        self.d = {"id": sid, "name": name, "description": desc, "steps": [], "verdict": None}

    def step(self, action, expected, status, actual):
        assert status in ("PASS", "FAIL", "NOT_CHECKED")
        self.d["steps"].append({"action": action, "expected": expected, "actual": actual, "status": status})

    def check_num(self, oh, item, op, ref, action, timeout=12):
        ops = {">=": lambda a: a >= ref, "<=": lambda a: a <= ref, "==": lambda a: abs(a - ref) < 0.6}
        ok, v = wait_for(lambda: (num(oh.state(item)) is not None and ops[op](num(oh.state(item))), oh.state(item)))
        self.step(action, "%s %s %s %s" % (item, op, ref, ""), "PASS" if ok else "FAIL", "%s = %s" % (item, v))

    def check_text(self, oh, item, pred, descr, action, timeout=12):
        ok, v = wait_for(lambda: (pred(oh.state(item)), oh.state(item)), timeout)
        self.step(action, "%s: %s" % (item, descr), "PASS" if ok else "FAIL", "%s = %s" % (item, v))

    def finish(self):
        st = [s["status"] for s in self.d["steps"]]
        self.d["verdict"] = "FAIL" if "FAIL" in st else ("PASS" if "PASS" in st else "NOT_CHECKED")
        return self.d


def sensors(n, t, h, lux, soil, co2=450, soil_t=20.0):
    n.pub("sensors/air_temperature", t)
    n.pub("sensors/air_humidity", h)
    n.pub("sensors/light", lux)
    n.pub("sensors/soil_moisture", soil)
    n.pub("sensors/air_quality", co2)
    n.pub("sensors/soil_temperature", soil_t)


def reset_alarm(n, oh):
    n.pub("cmd/reset", "RESET")
    n.pub("alarm", "OK: аварію скинуто", retain=True)
    wait_for(lambda: (oh.state("Greenhouse_AutoEnabled") == "ON", None), 8)


def sc_day_night(n, oh, wait_cron):
    s = Sc("S1", "Режим день/ніч", "Вузол передає денні й нічні показники; перевіряється прийом у openHAB, розрахункові items і (за --wait-cron) реакція cron-правил.")
    n.pub("status", "online", retain=True)
    elev = oh.state("Astro_SunElevation")
    s.step("Прочитати висоту Сонця (Astro)", "значення доступне (інформаційно)", "PASS" if num(elev) is not None else "NOT_CHECKED",
           "Astro_SunElevation = %s (%s)" % (elev, "день" if (num(elev) or 0) > 0 else "ніч" if num(elev) is not None else "невідомо"))
    since = time.time()
    sensors(n, 26.0, 60, 25000, 55)
    s.check_num(oh, "Greenhouse_Light", "==", 25000, "День: публікація light=25000, air_temperature=26.0")
    s.check_num(oh, "Greenhouse_AirTemp", "==", 26.0, "День: перевірка температури повітря")
    ok, v = wait_for(lambda: (num(oh.state("Greenhouse_DewPoint")) is not None, oh.state("Greenhouse_DewPoint")), 10)
    s.step("День: правило 'точка роси та VPD'", "Greenhouse_DewPoint має числове значення", "PASS" if ok else "FAIL", "Greenhouse_DewPoint = %s" % v)
    sensors(n, 17.5, 70, 5, 55)
    s.check_num(oh, "Greenhouse_Light", "==", 5, "Ніч: публікація light=5, air_temperature=17.5")
    s.check_num(oh, "Greenhouse_AirTemp", "==", 17.5, "Ніч: перевірка температури повітря")
    if wait_cron:
        print("S1: чекаю cron-правила до 330 с ...", flush=True)
        end = time.time() + 330
        while time.time() < end and not (n.seen("actuators/fan/set", since) and n.seen("actuators/growlight/set", since)):
            time.sleep(2)
        fan, gl = n.seen("actuators/fan/set", since), n.seen("actuators/growlight/set", since)
        s.step("Очікування cron-правил (адаптивний клімат, освітлення за фазою)", "openHAB надсилає команди в actuators/fan/set та actuators/growlight/set",
               "PASS" if fan and gl else "FAIL", "fan/set: %s; growlight/set: %s" % ([p for _, p in fan][-3:], [p for _, p in gl][-3:]))
    else:
        s.step("Реакція cron-правил (вентилятор, фітолампа)", "команди в actuators/fan/set і growlight/set", "NOT_CHECKED", "не запитано (потрібен --wait-cron, правила виконуються раз на 5 хв)")
    return s.finish()


def sc_no_water(n, oh):
    s = Sc("S2", "Відсутність води", "Насос працює, тиск нижче 0.8 бар: вузол (емульований) вимикає насос і публікує EMERGENCY; перевіряється реакція openHAB.")
    n.pub("status", "online", retain=True)
    reset_alarm(n, oh)
    n.pub("actuators/pump/state", "ON", retain=True)
    s.check_text(oh, "Greenhouse_Pump", lambda v: v == "ON", "ON", "Вузол повідомляє: насос ON")
    n.pub("feedback/pump_pressure", "0.30")
    n.pub("actuators/pump/state", "OFF", retain=True)
    n.pub("alarm", "EMERGENCY: немає води (тиск 0.30 бар)", retain=True)
    s.check_num(oh, "Greenhouse_PumpPressure", "<=", 0.8, "Публікація тиску 0.30 бар")
    s.check_text(oh, "Greenhouse_Alarm", lambda v: v.startswith("EMERGENCY"), "починається з EMERGENCY", "Публікація аварії в greenhouse/gh01/alarm")
    s.check_text(oh, "Greenhouse_Pump", lambda v: v == "OFF", "OFF", "Насос вимкнено")
    s.check_text(oh, "Greenhouse_AutoEnabled", lambda v: v == "OFF", "OFF (правило блокує автоматику)", "Правило блокує автоматику openHAB")
    s.step("Вимкнення насоса логікою ESP32 (PUMP_MIN_PRESSURE_BAR=0.8)", "прошивка сама вимикає насос", "NOT_CHECKED", "емуляція: перевіряється лише бік openHAB; прошивку перевіряє Wokwi/ESP32")
    reset_alarm(n, oh)
    s.check_text(oh, "Greenhouse_AutoEnabled", lambda v: v == "ON", "ON", "Скидання аварії: автоматика знову дозволена")
    return s.finish()


def sc_overheat(n, oh):
    s = Sc("S3", "Перегрів", "Температура повітря >= 38 C: вузол (емульований) переходить в аварію, вмикає вентилятор і вікно на 100 %, вимикає нагрівач.")
    n.pub("status", "online", retain=True)
    reset_alarm(n, oh)
    n.pub("actuators/heater/state", "ON", retain=True)
    n.pub("sensors/air_temperature", "38.5")
    n.pub("actuators/heater/state", "OFF", retain=True)
    n.pub("actuators/fan/state", "100", retain=True)
    n.pub("actuators/window/state", "100", retain=True)
    n.pub("alarm", "EMERGENCY: перегрів повітря 38.5 C", retain=True)
    s.check_num(oh, "Greenhouse_AirTemp", ">=", 38.0, "Публікація air_temperature=38.5")
    s.check_text(oh, "Greenhouse_Alarm", lambda v: "перегрів" in v and v.startswith("EMERGENCY"), "EMERGENCY: перегрів ...", "Публікація аварії")
    s.check_num(oh, "Greenhouse_Fan", ">=", 100, "Стан вентилятора 100 %")
    s.check_num(oh, "Greenhouse_Window", ">=", 100, "Стан вікна 100 %")
    s.check_text(oh, "Greenhouse_Heater", lambda v: v == "OFF", "OFF", "Нагрівач вимкнено")
    s.check_text(oh, "Greenhouse_AutoEnabled", lambda v: v == "OFF", "OFF", "Правило блокує автоматику")
    s.step("Поріг OVERHEAT_AIR_C=38 і аварійні дії в прошивці", "прошивка сама виконує аварію", "NOT_CHECKED", "емуляція: перевіряється лише бік openHAB")
    n.pub("sensors/air_temperature", "24.0")
    reset_alarm(n, oh)
    return s.finish()


def sc_mqtt_loss(n, oh, host, port):
    s = Sc("S4", "Обрив MQTT", "Вузол з LWT втрачає з'єднання без DISCONNECT: брокер публікує offline; перевіряється статус вузла й Thing, потім відновлення.")
    will = make_client("pr02-node-lwt")
    will.will_set(ROOT + "/status", "offline", qos=1, retain=True)
    will.connect(host, port, 5)
    will.loop_start()
    will.publish(ROOT + "/status", "online", qos=1, retain=True).wait_for_publish(5)
    s.check_text(oh, "Greenhouse_NodeStatus", lambda v: v == "online", "online", "Вузол підключився, status=online")
    ok, v = wait_for(lambda: (oh.thing_status(THING_CLIMATE) == "ONLINE", oh.thing_status(THING_CLIMATE)), 10)
    s.step("Статус Thing climate", "ONLINE", "PASS" if ok else ("NOT_CHECKED" if str(v).startswith("ERR") else "FAIL"), "status = %s" % v)
    # аварійний обрив: закрити сокет без DISCONNECT
    will.loop_stop()
    try:
        will._sock.shutdown(socket.SHUT_RDWR)
        will._sock.close()
    except Exception as e:  # noqa: BLE001
        s.step("Обрив TCP без DISCONNECT", "сокет закрито", "FAIL", "помилка: %s" % e)
    s.check_text(oh, "Greenhouse_NodeStatus", lambda v: v == "offline", "offline (LWT від брокера)", "Брокер публікує LWT", timeout=15)
    ok, v = wait_for(lambda: (oh.thing_status(THING_CLIMATE) == "OFFLINE", oh.thing_status(THING_CLIMATE)), 15)
    s.step("Статус Thing climate після обриву", "OFFLINE (availabilityTopic)", "PASS" if ok else ("NOT_CHECKED" if str(v).startswith("ERR") else "FAIL"), "status = %s" % v)
    s.step("Локальний резервний режим ESP32 (>30 C: вентилятор і вікно 100 %, <26 C: 20 % і 0)", "прошивка працює автономно", "NOT_CHECKED", "перевіряється лише на ESP32/Wokwi")
    n.pub("status", "online", retain=True)
    s.check_text(oh, "Greenhouse_NodeStatus", lambda v: v == "online", "online", "Відновлення зв'язку")
    return s.finish()



def sc_overload(n, oh):
    s = Sc("S5", "Перевантаження по струму", "Сумарний струм > 4 А: вузол (емульований) вимикає всі навантаження й фіксує аварію; перевіряється реакція openHAB.")
    n.pub("status", "online", retain=True)
    reset_alarm(n, oh)
    for t, v in (("pump", "ON"), ("heater", "ON"), ("fan", "80"), ("growlight", "70")):
        n.pub("actuators/%s/state" % t, v, retain=True)
    n.pub("feedback/current", "4.60")
    s.check_num(oh, "Greenhouse_Current", ">=", 4.0, "Публікація feedback/current = 4.60 А")
    for t, v in (("pump", "OFF"), ("heater", "OFF"), ("fan", "0"), ("growlight", "0")):
        n.pub("actuators/%s/state" % t, v, retain=True)
    n.pub("alarm", "EMERGENCY: перевантаження по струму (4.60 А)", retain=True)
    s.check_text(oh, "Greenhouse_Alarm", lambda v: v.startswith("EMERGENCY") and "струм" in v, "EMERGENCY: перевантаження по струму", "Публікація аварії")
    s.check_text(oh, "Greenhouse_Pump", lambda v: v == "OFF", "OFF", "Насос вимкнено")
    s.check_text(oh, "Greenhouse_Heater", lambda v: v == "OFF", "OFF", "Нагрівач вимкнено")
    s.check_num(oh, "Greenhouse_Fan", "<=", 0, "Вентилятор 0 %")
    s.check_num(oh, "Greenhouse_GrowLight", "<=", 0, "Фітолампа 0 %")
    s.check_text(oh, "Greenhouse_AutoEnabled", lambda v: v == "OFF", "OFF", "Правило блокує автоматику")
    s.step("Поріг 4 А і вимкнення навантажень у прошивці", "прошивка сама виконує аварію", "NOT_CHECKED", "емуляція: перевіряється лише бік openHAB")
    n.pub("feedback/current", "0.40")
    reset_alarm(n, oh)
    return s.finish()


def sc_phase(n, oh, wait_cron):
    s = Sc("S7", "Сезонна зміна фази росту", "Фаза Flowering (замість команди Telegram /phase flowering - пряма зміна item): цільова температура й фотоперіод мають змінитися за cron-правилами (поріг поливу цим сценарієм не перевіряється).")
    n.pub("status", "online", retain=True)
    reset_alarm(n, oh)
    sensors(n, 21.0, 60, 12000, 30)
    before = oh.state("Greenhouse_PhotoHours")
    s.step("Початкове значення Greenhouse_PhotoHours (фаза Vegetative)", "інформаційно", "PASS", "Greenhouse_PhotoHours = %s; Greenhouse_Phase = %s" % (before, oh.state("Greenhouse_Phase")))
    oh.command("Greenhouse_Phase", "Flowering")
    s.check_text(oh, "Greenhouse_Phase", lambda v: v == "Flowering", "Flowering", "Зміна фази на Flowering (REST-команда)")
    s.step("Команда Telegram /phase flowering", "Telegram-бот змінює фазу", "NOT_CHECKED", "бот не налаштовано (немає токена)")
    if wait_cron:
        print("S7: чекаю cron-правила до 330 с ...", flush=True)
        end = time.time() + 330
        while time.time() < end and num(oh.state("Greenhouse_PhotoHours")) != 12:
            time.sleep(3)
        ph = oh.state("Greenhouse_PhotoHours")
        s.step("Правило освітлення за фазою (cron раз на 5 хв)", "Greenhouse_PhotoHours = 12 (Flowering)", "PASS" if num(ph) == 12 else "FAIL", "Greenhouse_PhotoHours = %s" % ph)
        tgt = oh.state("Greenhouse_ClimateTarget")
        t = num(tgt)
        elev = oh.state("Astro_SunElevation")
        day = (num(elev) or 0) > 0
        exp = 22.0 if day else 17.0
        ok = t is not None and abs(t - exp) <= 2.0
        s.step("Правило адаптивного клімату: цільова температура для Flowering (%s: базово %.0f C, корекція не більше +-2)" % ("день" if day else "ніч", exp),
               "Greenhouse_ClimateTarget у межах %.0f +- 2" % exp, "PASS" if ok else "FAIL", "Greenhouse_ClimateTarget = %s; Astro_SunElevation = %s" % (tgt, elev))
    else:
        s.step("Реакція cron-правил на нову фазу", "PhotoHours = 12", "NOT_CHECKED", "не запитано (--wait-cron)")
    oh.command("Greenhouse_Phase", "Vegetative")
    s.check_text(oh, "Greenhouse_Phase", lambda v: v == "Vegetative", "Vegetative", "Повернення фази Vegetative")
    return s.finish()


def sc_backup(bash=r"C:\Program Files\Git\bin\bash.exe"):
    import subprocess, tempfile, filecmp, shutil
    s = Sc("S8", "Резервна копія й відновлення", "scripts/backup_restore.sh backup створює tar.gz конфігурації openHAB; restore розгортає його в порожній тестовий каталог; вміст порівнюється з оригіналом.")
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.normpath(os.path.join(here, "..", "scripts", "backup_restore.sh"))
    conf = os.environ.get("OH_CONF") or (r"D:\tools\oh_pr2\conf" if os.path.isdir(r"D:\tools\oh_pr2\conf") else os.path.normpath(os.path.join(here, "..", "openhab")))
    work = tempfile.mkdtemp(prefix="pr02_backup_")
    def posix(a):
        a = a.replace("\\", "/")
        return "/%s%s" % (a[0].lower(), a[2:]) if len(a) > 2 and a[1] == ":" else a
    def sh(*args):
        p = subprocess.run([bash, "-c", " ".join("'%s'" % posix(a) for a in args)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout + p.stderr).strip()
    rc, out = sh("bash", script, "backup", conf, work + "/arch")
    s.step("backup_restore.sh backup", "код 0, створено архів tar.gz", "PASS" if rc == 0 else "FAIL", "код %s; %s" % (rc, out.replace(posix(work), "<tmp>")))
    arch = [f for f in os.listdir(os.path.join(work, "arch"))] if os.path.isdir(os.path.join(work, "arch")) else []
    if arch:
        a = os.path.join(work, "arch", arch[0])
        s.step("Розмір архіву", "> 0", "PASS" if os.path.getsize(a) > 0 else "FAIL", "%d байт" % os.path.getsize(a))
        dst = os.path.join(work, "restored")
        os.makedirs(dst)
        rc, out = sh("bash", script, "restore", a, dst)
        s.step("backup_restore.sh restore у порожній каталог", "код 0", "PASS" if rc == 0 else "FAIL", "код %s; %s" % (rc, out.replace(posix(work), "<tmp>")))
        bad = []
        cnt = 0
        for d in ("things", "items", "rules", "sitemaps", "persistence", "services", "transform"):
            for root, _, files in os.walk(os.path.join(conf, d)):
                for fn in files:
                    src = os.path.join(root, fn)
                    rel = os.path.relpath(src, conf)
                    cnt += 1
                    if not filecmp.cmp(src, os.path.join(dst, rel), shallow=False):
                        bad.append(rel)
        s.step("Порівняння %d файлів оригіналу й відновленого каталогу" % cnt, "усі файли збігаються байт у байт", "PASS" if not bad and cnt else "FAIL", "розбіжності: %s" % (bad or "немає"))
        s.step("Неіснуючий архів", "restore відхиляє відсутній архів (код != 0)", "PASS" if sh("bash", script, "restore", work + "/nonexistent.tar.gz", dst)[0] != 0 else "FAIL", "restore неіснуючого файлу завершився помилкою")
    shutil.rmtree(work, ignore_errors=True)
    return s.finish()


# ---------------------------------------------------------------- звіти
ICON = {"PASS": "PASS", "FAIL": "FAIL", "NOT_CHECKED": "не перевірено"}


def write_reports(res, out_dir):
    with open(os.path.join(out_dir, "results.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    L = ["# Результати сценаріїв ПР2", "",
         "Дата: %s. Брокер: %s:%s, openHAB: %s." % (res["started"], res["mqtt_host"], res["mqtt_port"], res["openhab"]),
         "Примітка: вузол ESP32 емулюється скриптом `run_scenarios.py`; перевіряється реакція Mosquitto/openHAB, а не прошивка.", ""]
    for sc in res["scenarios"]:
        L += ["## %s. %s - %s" % (sc["id"], sc["name"], ICON[sc["verdict"]]), "", sc["description"], "",
              "| Крок | Очікувано | Фактично | Результат |", "| :--- | :--- | :--- | :---: |"]
        for st in sc["steps"]:
            esc = lambda x: str(x).replace("|", "\\|").replace("\n", " ")
            L.append("| %s | %s | %s | %s |" % (esc(st["action"]), esc(st["expected"]), esc(st["actual"]), ICON[st["status"]]))
        L.append("")
    with open(os.path.join(out_dir, "results.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mqtt-host", default="127.0.0.1")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--oh", default="http://127.0.0.1:8080")
    ap.add_argument("--oh-token", default=os.environ.get("OH_TOKEN", ""), help="API-токен openHAB (або змінна OH_TOKEN), якщо REST закритий")
    ap.add_argument("--only", default="", help="S1,S2,S3,S4,S5,S6,S7,S8 (за замовчуванням усі; S6 - TLS - у run_tls_test.py)")
    ap.add_argument("--wait-cron", action="store_true")
    ap.add_argument("--out", default=HERE)
    a = ap.parse_args()

    oh = OH(a.oh, a.oh_token)
    res = {"started": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "mqtt_host": a.mqtt_host, "mqtt_port": a.mqtt_port,
           "openhab": a.oh, "scenarios": []}
    if not oh.alive():
        print("openHAB REST недоступний: %s. Запустіть стенд (run_stand.ps1)." % a.oh, file=sys.stderr)
        return 2
    try:
        n = Node(a.mqtt_host, a.mqtt_port)
    except Exception as e:  # noqa: BLE001
        print("MQTT-брокер недоступний: %s" % e, file=sys.stderr)
        return 2
    want = [x.strip().upper() for x in a.only.split(",") if x.strip()]
    plan = [("S1", lambda: sc_day_night(n, oh, a.wait_cron)), ("S2", lambda: sc_no_water(n, oh)),
            ("S3", lambda: sc_overheat(n, oh)), ("S4", lambda: sc_mqtt_loss(n, oh, a.mqtt_host, a.mqtt_port)),
            ("S5", lambda: sc_overload(n, oh)), ("S6", lambda: __import__("run_tls_test").sc_tls()), ("S7", lambda: sc_phase(n, oh, a.wait_cron)), ("S8", lambda: sc_backup())]
    for sid, fn in plan:
        if want and sid not in want:
            continue
        print("Сценарій %s ..." % sid, flush=True)
        res["scenarios"].append(fn())
        time.sleep(1)
    n.close()
    write_reports(res, a.out)
    bad = [s["id"] for s in res["scenarios"] if s["verdict"] == "FAIL"]
    print("Готово: %s; FAIL: %s" % (os.path.join(a.out, "results.md"), bad or "немає"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
