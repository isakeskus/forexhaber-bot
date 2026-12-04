"""Forex Factory haber botu -> Telegram.

Forex Factory'nin resmi takvim beslemesini (nfs.faireconomy.media) okur ve
- haberden ONCE (varsayilan 15 dk ve 2 dk) uyari gonderir,
- beklentiye (forecast) ve onceki degere (previous) gore beklenen yonu yazar.

Not: Resmi besleme "actual" (aciklanan) degeri vermiyor; forexfactory.com sitesi de
otomatik erisimi engelliyor. Bu yuzden yon, beklenti/onceki karsilastirmasina gore.
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

BASE = Path(__file__).parent
FEED = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
SENT_FILE = BASE / "sent.json"


def load_env():
    env = BASE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()
TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
IMPACTS = set(os.environ.get("IMPACTS", "High,Medium").split(","))
CURRENCIES = set(filter(None, os.environ.get("CURRENCIES", "").split(",")))  # bos = hepsi
REMIND_MIN = [int(x) for x in os.environ.get("REMIND_MINUTES", "15,2").split(",")]
TR = timezone(timedelta(hours=3))

# Dusuk cikmasi para birimi icin OLUMLU olan gostergeler
INVERSE = ("unemployment", "jobless", "claims", "claimant", "trade deficit", "budget deficit")
IMPACT_ICON = {"High": "🔴", "Medium": "🟠", "Low": "🟡"}


def num(s):
    """'2.5%' / '-1.2K' / '150B' -> float, yoksa None."""
    if not s:
        return None
    s = s.strip().replace(",", "").replace("%", "")
    mult = 1.0
    if s and s[-1] in "KMBT":
        mult = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}[s[-1]]
        s = s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return None


def direction(ev):
    f, p = num(ev["forecast"]), num(ev["previous"])
    cur = ev["country"]
    if f is None or p is None:
        return "↔️ Yon belirsiz (beklenti yok / konusma / karar). Volatilite bekle."
    if f == p:
        return f"↔️ Beklenti onceki ile ayni. Sapma olursa {cur} sert hareket edebilir."
    better = f > p
    if any(w in ev["title"].lower() for w in INVERSE):
        better = not better
    if better:
        return f"🟢 Beklenti {cur} icin OLUMLU (onceki {ev['previous']} → beklenti {ev['forecast']})"
    return f"🔴 Beklenti {cur} icin OLUMSUZ (onceki {ev['previous']} → beklenti {ev['forecast']})"


def bias(ev):
    """+1 para birimi icin olumlu beklenti, -1 olumsuz, 0 belirsiz."""
    f, p = num(ev["forecast"]), num(ev["previous"])
    if f is None or p is None or f == p:
        return 0
    better = f > p
    if any(w in ev["title"].lower() for w in INVERSE):
        better = not better
    return 1 if better else -1


def eurusd(ev):
    """Haberin EURUSD uzerindeki beklenen yonu ve gucu."""
    cur = ev["country"]
    if cur not in ("USD", "EUR"):
        return "💱 EURUSD: Dogrudan etkisi yok / zayif."
    f, p = num(ev["forecast"]), num(ev["previous"])
    b = bias(ev)
    # Guc: haber etkisi + beklenti ile onceki arasindaki farkin buyuklugu
    score = {"High": 2, "Medium": 1}.get(ev["impact"], 0)
    if f is not None and p is not None and p != 0 and abs(f - p) / abs(p) >= 0.10:
        score += 1
    strength = "GUCLU" if score >= 3 else "ORTA" if score == 2 else "ZAYIF"
    if b == 0:
        vol = "yuksek" if ev["impact"] == "High" else "orta"
        return f"💱 EURUSD: Yon belirsiz, {vol} oynaklik bekle (iki yone de sert olabilir)."
    # USD olumlu -> EURUSD asagi; EUR olumlu -> EURUSD yukari
    up = (b > 0) == (cur == "EUR")
    arrow = "⬆️ YUKARI" if up else "⬇️ ASAGI"
    return f"💱 EURUSD beklentisi: {arrow} – {strength}"


def send(text):
    r = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        json={"chat_id": CHAT_ID, "text": text},
        timeout=15,
    )
    if not r.ok:
        print("Telegram hatasi:", r.text)


def fetch():
    r = requests.get(FEED, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    r.raise_for_status()
    return r.json()


def message(ev, mins):
    t = datetime.fromisoformat(ev["date"]).astimezone(TR)
    head = "⚡ SIMDI" if mins <= 0 else f"⏰ {mins} dk sonra"
    return (
        f"{head} {IMPACT_ICON.get(ev['impact'], '')} {ev['impact']}\n"
        f"{ev['country']} – {ev['title']}\n"
        f"Saat: {t:%d.%m %H:%M} (TR)\n"
        f"Beklenti: {ev['forecast'] or '-'} | Onceki: {ev['previous'] or '-'}\n"
        f"{direction(ev)}\n"
        f"{eurusd(ev)}\n"
        f"ℹ️ Beklentiye gore; aciklanan rakam beklentiden saparsa ters yone gidebilir."
    )


def get_chat_id():
    r = requests.get(f"https://api.telegram.org/bot{TOKEN}/getUpdates", timeout=15).json()
    ids = {u["message"]["chat"]["id"] for u in r.get("result", []) if "message" in u}
    print("Chat ID:", ids or "Bulunamadi - once bota Telegram'dan bir mesaj at.")


def daily_summary(events):
    today = datetime.now(TR).date()
    rows = [
        e for e in events
        if datetime.fromisoformat(e["date"]).astimezone(TR).date() == today
    ]
    if not rows:
        return "📅 Bugun takip edilen haber yok."
    lines = ["📅 Bugunun haberleri (TR saati):"]
    for e in rows:
        t = datetime.fromisoformat(e["date"]).astimezone(TR)
        lines.append(f"{t:%H:%M} {IMPACT_ICON.get(e['impact'], '')} {e['country']} {e['title']}")
        if e["country"] in ("USD", "EUR"):
            lines.append("      " + eurusd(e).replace("💱 ", ""))
    return "\n".join(lines)


def run_once():
    """GitHub Actions icin: tek calisma. Zamanlama kayabildigi icin pencereli calisir:
    20 dk icindeki haber icin bir kez on uyari, gunde bir kez ozet."""
    sent = set(json.loads(SENT_FILE.read_text())) if SENT_FILE.exists() else set()
    now = datetime.now(timezone.utc)
    events = [
        e for e in fetch()
        if e["impact"] in IMPACTS and (not CURRENCIES or e["country"] in CURRENCIES)
    ]
    day = now.astimezone(TR).date().isoformat()
    if now.astimezone(TR).hour >= 8 and f"summary|{day}" not in sent:
        send(daily_summary(events))
        sent.add(f"summary|{day}")
    for ev in events:
        left = (datetime.fromisoformat(ev["date"]) - now).total_seconds() / 60
        key = f"{ev['date']}|{ev['country']}|{ev['title']}|pre"
        if key not in sent and -5 < left <= 20:
            send(message(ev, max(0, round(left))))
            sent.add(key)
    # 8 gunden eski kayitlari temizle
    cutoff = (now - timedelta(days=8)).date().isoformat()
    def key_day(k):
        parts = k.split("|")
        return parts[1] if parts[0] == "summary" else parts[0][:10]

    sent = {k for k in sent if key_day(k) >= cutoff}
    SENT_FILE.write_text(json.dumps(sorted(sent), indent=0))


def main():
    if not TOKEN:
        sys.exit("TELEGRAM_TOKEN .env dosyasinda yok.")
    if "chatid" in sys.argv:
        return get_chat_id()
    if not CHAT_ID:
        sys.exit("TELEGRAM_CHAT_ID yok. Once: python bot.py chatid")
    if "once" in sys.argv:
        return run_once()

    sent = set(json.loads(SENT_FILE.read_text())) if SENT_FILE.exists() else set()
    events, last_fetch, summary_day = [], 0, None
    send("✅ Forex haber botu basladi.")

    while True:
        now = datetime.now(timezone.utc)
        if time.time() - last_fetch > 30 * 60 or not events:
            try:
                events = [
                    e for e in fetch()
                    if e["impact"] in IMPACTS and (not CURRENCIES or e["country"] in CURRENCIES)
                ]
                last_fetch = time.time()
            except Exception as ex:
                print("Besleme hatasi:", ex)

        if summary_day != now.astimezone(TR).date() and now.astimezone(TR).hour >= 8:
            summary_day = now.astimezone(TR).date()
            send(daily_summary(events))

        for ev in events:
            t = datetime.fromisoformat(ev["date"])
            left = (t - now).total_seconds() / 60
            for m in REMIND_MIN + [0]:
                key = f"{ev['date']}|{ev['country']}|{ev['title']}|{m}"
                if key not in sent and m - 1 < left <= m:
                    send(message(ev, m))
                    sent.add(key)
                    SENT_FILE.write_text(json.dumps(sorted(sent)))
        time.sleep(30)


if __name__ == "__main__":
    main()
