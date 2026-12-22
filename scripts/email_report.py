#!/usr/bin/env python3
"""Email-звіт розумної теплиці: статистика з InfluxDB + графік (PNG) у HTML-листі.

Використання:
    python email_report.py [--hours 24] [--dry-run] [--out report.html]

Налаштування (змінні середовища або файли з секретами, які не входять у git):
    .env.smtp   - SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, MAIL_TO
    INFLUX_URL  (за замовчуванням http://127.0.0.1:8086), INFLUX_ORG (college),
    INFLUX_BUCKET (greenhouse), INFLUX_TOKEN

Залежності: стандартна бібліотека; для графіка потрібен matplotlib (pip install matplotlib).
Без matplotlib лист надсилається без картинки.
Фото рослин у проєкті немає (камери в теплиці немає), тому замість нього - графік показників.
"""
import argparse, base64, csv, html as html_mod, io, json, os, smtplib, ssl, sys, urllib.request
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (measurement, назва, одиниця)
METRICS = [
    ("Greenhouse_AirTemp", "Температура повітря", "°C"),
    ("Greenhouse_AirHum", "Вологість повітря", "%"),
    ("Greenhouse_SoilMoisture", "Вологість ґрунту", "%"),
    ("Greenhouse_SoilTemp", "Температура ґрунту", "°C"),
    ("Greenhouse_Light", "Освітленість", "lx"),
    ("Greenhouse_AirQ", "Якість повітря (CO2)", "ppm"),
]


def load_env(path):
    d = {}
    if os.path.exists(path):
        for line in io.open(path, encoding="utf-8-sig"):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                d[k.strip()] = v.strip().strip("\"'")
    return d


def flux(url, org, token, query):
    req = urllib.request.Request(
        "%s/api/v2/query?org=%s" % (url, org),
        data=json.dumps({"query": query, "type": "flux"}).encode(),
        headers={"Authorization": "Token " + token, "Content-Type": "application/json",
                 "Accept": "application/csv"})
    text = urllib.request.urlopen(req, timeout=60).read().decode("utf-8")
    rows = [r for r in csv.reader(io.StringIO(text)) if r and not r[0].startswith("#")]
    out, head = [], None
    for r in rows:
        if r[0] == "" and "_value" in r:
            head = r
        elif head and len(r) == len(head) and r[0] == "":
            out.append(dict(zip(head, r)))
    return out


def series(url, org, bucket, token, meas, hours):
    q = ('from(bucket:"%s") |> range(start:-%dh) |> filter(fn:(r)=>r._measurement=="%s" and r._field=="value")'
         ' |> aggregateWindow(every:%s, fn:mean, createEmpty:false)' % (bucket, hours, meas, "1m" if hours <= 3 else "10m"))
    pts = []
    for r in flux(url, org, token, q):
        try:
            pts.append((datetime.fromisoformat(r["_time"].replace("Z", "+00:00")).astimezone().replace(tzinfo=None), float(r["_value"])))
        except (ValueError, KeyError):
            pass
    return pts


def build_chart(data, hours):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    shown = [(n, u, p) for (_, n, u), p in data if p]
    if not shown:
        return None
    fig, axes = plt.subplots(len(shown), 1, figsize=(8, 1.9 * len(shown)), sharex=True)
    if len(shown) == 1:
        axes = [axes]
    for ax, (name, unit, pts) in zip(axes, shown):
        ax.plot([t for t, _ in pts], [v for _, v in pts], color="#2e7d32", linewidth=1.6)
        ax.set_ylabel(unit)
        ax.set_title(name, fontsize=9, loc="left")
        ax.grid(alpha=.3)
    fig.suptitle("Розумна теплиця: показники за %d год" % hours, fontsize=11)
    fig.autofmt_xdate()
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110)
    return buf.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--dry-run", action="store_true", help="не надсилати, лише зберегти HTML")
    ap.add_argument("--out", default="report.html")
    a = ap.parse_args()

    smtp = load_env(os.path.join(ROOT, ".env.smtp"))
    url = os.environ.get("INFLUX_URL", "http://127.0.0.1:8086")
    org = os.environ.get("INFLUX_ORG", "college")
    bucket = os.environ.get("INFLUX_BUCKET", "greenhouse")
    token = os.environ.get("INFLUX_TOKEN", "")
    if not token:
        sys.exit("Не задано INFLUX_TOKEN")

    data = [(m, series(url, org, bucket, token, m[0], a.hours)) for m in METRICS]
    rows = []
    for (meas, name, unit), pts in data:
        if pts:
            vals = [v for _, v in pts]
            rows.append("<tr><td>%s</td><td>%.1f</td><td>%.1f</td><td>%.1f</td><td>%s</td></tr>"
                        % (name, min(vals), max(vals), sum(vals) / len(vals), unit))
        else:
            rows.append("<tr><td>%s</td><td colspan=4>немає даних за період</td></tr>" % name)

    # аварії за період: лише повідомлення EMERGENCY (WARNING та OK аваріями не рахуються)
    alarms = flux(url, org, token,
                  'from(bucket:"%s") |> range(start:-%dh) |> filter(fn:(r)=>r._measurement=="Greenhouse_Alarm" and r._field=="value")'
                  ' |> filter(fn:(r)=>r._value =~ /^EMERGENCY/)' % (bucket, a.hours))
    alarms.sort(key=lambda r: r["_time"])
    n_alarm = len(alarms)
    alarm_list = "".join(
        "<li>%s: %s</li>" % (datetime.fromisoformat(r["_time"].replace("Z", "+00:00")).astimezone().strftime("%d.%m %H:%M:%S"),
                            html_mod.escape(r["_value"])) for r in alarms[-5:])

    chart = build_chart(data, a.hours)
    cid = make_msgid(domain="greenhouse")
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    html = ("<html><body style='font-family:Arial'><h2>Звіт розумної теплиці</h2>"
            "<p>Період (годин до моменту формування): %d. Сформовано %s.</p>"
            "<table border=1 cellpadding=5 cellspacing=0><tr><th>Показник</th><th>Мін</th><th>Макс</th><th>Середнє</th><th>Од.</th></tr>%s</table>"
            "<p>Аварійних повідомлень за період: <b>%d</b>.</p><ul>%s</ul>%s"
            "<p style='color:#777;font-size:12px'>Фото рослин не додано: камери в теплиці немає, замість нього показано графік показників.</p>"
            "</body></html>") % (a.hours, now, "".join(rows), n_alarm, alarm_list,
                                 "<img src='cid:%s' width='640'>" % cid[1:-1] if chart else "")
    # у збереженому файлі графік вбудовано як data URI (cid: працює лише всередині листа)
    preview = html.replace("cid:" + cid[1:-1], "data:image/png;base64," + base64.b64encode(chart).decode()) if chart else html
    io.open(a.out, "w", encoding="utf-8").write("<meta charset='utf-8'>" + preview)
    print("HTML збережено:", a.out, "| графік:", "є" if chart else "немає (встановіть matplotlib)")

    if a.dry_run:
        return
    for k in ("SMTP_USER", "SMTP_PASS", "MAIL_TO"):
        if not smtp.get(k):
            sys.exit("У .env.smtp не задано " + k)
    m = EmailMessage()
    m["From"], m["To"] = smtp["SMTP_USER"], smtp["MAIL_TO"]
    m["Subject"] = "Звіт розумної теплиці за %d год (%s)" % (a.hours, now)
    m.set_content("Звіт у форматі HTML. Відкрийте лист у поштовому клієнті з підтримкою HTML.")
    m.add_alternative(html, subtype="html")
    if chart:
        m.get_payload()[1].add_related(chart, "image", "png", cid=cid)
    s = smtplib.SMTP(smtp.get("SMTP_HOST", "smtp.gmail.com"), int(smtp.get("SMTP_PORT", 587)), timeout=30)
    s.starttls(context=ssl.create_default_context())
    s.login(smtp["SMTP_USER"], smtp["SMTP_PASS"].replace(" ", ""))
    s.send_message(m)
    s.quit()
    print("Лист надіслано")


if __name__ == "__main__":
    main()
