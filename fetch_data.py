#!/usr/bin/env python3
"""Hämtar data från Nibe (myUplink) och Solis (SolisCloud) och skriver data.json.

Nycklar läses från miljövariabler (aldrig från koden):
  MYUPLINK_CLIENT_ID, MYUPLINK_CLIENT_SECRET
  SOLIS_KEY_ID, SOLIS_KEY_SECRET
  TIBBER_TOKEN   (personlig token från developer.tibber.com)
  ICAL_URL       (Google Kalenders "hemliga adress i iCal-format")

Kör lokalt:      python fetch_data.py
Lista Nibe-data: python fetch_data.py --list
"""
import base64, hashlib, hmac, json, os, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import formatdate

OUT = os.environ.get("DATA_FILE", "data.json")

# Nibe-parametrar (myUplink parameterId -> ruta i dashboarden).
# ID:n hämtade från er S735 (se loggen vid första körningen). Kör `--list` för alla.
NIBE_MAP = {
    "ute_varme":   "4",      # utetemperatur (BT1)
    "framledning": "8",      # framledning (BT2)
    "varmvatten":  "11",     # varmvatten topp (BT7)
    "inne":        "25123",  # medeltemperatur inomhus
    "vp_effekt":   "25165",  # värmepumpens effekt just nu (kW)
    "franluft":    "22",     # frånluft (BT20)
}


UA = "hem-dashboard/1.0 (+https://github.com)"


def http(url, data=None, headers=None, method=None, timeout=20):
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300].replace("\n", " ")
        raise RuntimeError(f"HTTP {e.code} från {url.split('?')[0]} – {body}") from None


# ---------------- Nibe / myUplink ----------------
def nibe_points():
    cid, sec = os.environ["MYUPLINK_CLIENT_ID"], os.environ["MYUPLINK_CLIENT_SECRET"]
    basic = base64.b64encode(f"{cid}:{sec}".encode()).decode()
    tok = http(
        "https://api.myuplink.com/oauth/token",
        data=urllib.parse.urlencode({"grant_type": "client_credentials", "scope": "READSYSTEM"}).encode(),
        headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
    )["access_token"]
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/json"}
    systems = http("https://api.myuplink.com/v2/systems/me", headers=h)["systems"]
    dev = systems[0]["devices"][0]["id"]
    return http(f"https://api.myuplink.com/v2/devices/{dev}/points", headers=h)


def nibe():
    allpts = nibe_points()
    pts = {str(p["parameterId"]): p for p in allpts}
    out = {}
    for key, pid in NIBE_MAP.items():
        v = pts.get(pid, {}).get("value")
        if isinstance(v, (int, float)):
            out[key] = round(v, 1)
    missing = [k for k in NIBE_MAP if k not in out]
    if missing:
        print(f"Nibe: hittade inte {', '.join(missing)}. Pumpen rapporterar:")
        for p in allpts:
            print("  ", p["parameterId"], p.get("parameterName"), p.get("value"), p.get("parameterUnit", ""))
    return out


# ---------------- Solis / SolisCloud ----------------
SOLIS_HOST = "https://www.soliscloud.com:13333"


def solis_sign(secret, verb, md5, ctype, date, path):
    msg = f"{verb}\n{md5}\n{ctype}\n{date}\n{path}"
    return base64.b64encode(hmac.new(secret.encode(), msg.encode(), hashlib.sha1).digest()).decode()


def solis_post(path, body):
    key, sec = os.environ["SOLIS_KEY_ID"], os.environ["SOLIS_KEY_SECRET"]
    raw = json.dumps(body, separators=(",", ":"))
    md5 = base64.b64encode(hashlib.md5(raw.encode()).digest()).decode()
    ctype = "application/json"
    date = formatdate(usegmt=True)
    sig = solis_sign(sec, "POST", md5, ctype, date, path)
    return http(
        SOLIS_HOST + path, data=raw.encode(), method="POST",
        headers={"Content-Type": ctype, "Content-MD5": md5, "Date": date, "Authorization": f"API {key}:{sig}"},
    )


def solis():
    j = solis_post("/v1/api/userStationList", {"pageNo": 1, "pageSize": 10})
    st = j["data"]["page"]["records"][0]
    out = {}
    if st.get("power") is not None:
        out["sol_nu"] = round(float(st["power"]), 2)   # kW
    if st.get("dayEnergy") is not None:
        out["sol_idag"] = round(float(st["dayEnergy"]), 1)  # kWh
    return out


# ---------------- Tibber ----------------
def tibber():
    url = os.environ.get("TIBBER_URL", "https://api.tibber.com/v1-beta/gql")
    q = ("{ viewer { websocketSubscriptionUrl homes { id features { realTimeConsumptionEnabled } "
         "currentSubscription { priceInfo { current { total energy tax level startsAt } } } "
         "consumption(resolution: HOURLY, last: 48) { nodes { from to consumption cost } } } } }")
    j = http(url, data=json.dumps({"query": q}).encode(), headers={
        "Authorization": "Bearer " + os.environ["TIBBER_TOKEN"], "Content-Type": "application/json"})
    if j.get("errors"):
        raise RuntimeError(str(j["errors"][0].get("message")))
    v = j["data"]["viewer"]
    homes = v["homes"]
    h = next((x for x in homes if (x.get("features") or {}).get("realTimeConsumptionEnabled")), homes[0])
    out = {"tibber_hem": h["id"], "tibber_ws": v.get("websocketSubscriptionUrl"),
           "tibber_realtid": bool((h.get("features") or {}).get("realTimeConsumptionEnabled"))}
    cur = (((h.get("currentSubscription") or {}).get("priceInfo") or {}).get("current")) or {}
    if cur.get("total") is not None:
        out["pris_nu"] = round(cur["total"] * 100, 1)  # öre/kWh inkl. skatt och moms
    from zoneinfo import ZoneInfo
    idag = datetime.now(ZoneInfo("Europe/Stockholm")).date().isoformat()
    nodes = [n for n in (((h.get("consumption") or {}).get("nodes")) or []) if str(n.get("from", ""))[:10] == idag]
    out["forb_idag"] = round(sum(n.get("consumption") or 0 for n in nodes), 2)
    out["kost_idag"] = round(sum(n.get("cost") or 0 for n in nodes), 1)
    return out


# ---------------- Kalender (iCal) ----------------
def kalla_lista():
    """ICAL_URL: en eller flera rader. Format: 'Namn=https://...ics' eller bara 'https://...ics'."""
    out = []
    for i, rad in enumerate(x.strip() for x in os.environ["ICAL_URL"].splitlines() if x.strip()):
        namn, url = (rad.split("=", 1) if not rad.startswith("http") and "=" in rad else (f"Kalender {i+1}", rad))
        out.append((namn.strip(), url.strip()))
    return out


def kalender():
    import icalendar, recurring_ical_events
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Stockholm")
    start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    out, namn_ok = [], []
    for namn, url in kalla_lista():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            cal = icalendar.Calendar.from_ical(urllib.request.urlopen(req, timeout=30).read())
            for e in recurring_ical_events.of(cal).between(start, start + timedelta(days=8)):
                s = e["DTSTART"].dt
                en = e["DTEND"].dt if e.get("DTEND") else s
                heldag = not isinstance(s, datetime)
                if not heldag:
                    s = s.astimezone(tz) if s.tzinfo else s.replace(tzinfo=tz)
                    en = en.astimezone(tz) if en.tzinfo else en.replace(tzinfo=tz)
                out.append({"start": s.isoformat(), "slut": en.isoformat(), "heldag": heldag,
                            "titel": str(e.get("SUMMARY", "(utan titel)")), "kalla": namn})
            namn_ok.append(namn)
        except Exception as ex:  # skriv aldrig ut adressen
            print(f"  Kalender '{namn}': misslyckades ({type(ex).__name__})")
    if not namn_ok:
        raise RuntimeError("ingen kalender kunde hämtas")
    out.sort(key=lambda x: (x["start"], x["titel"]))
    return {"kalender_handelser": out[:80], "kalendrar": namn_ok}


# ---------------- Huvudprogram ----------------
def main():
    if "--list" in sys.argv:
        for p in nibe_points():
            print(p["parameterId"], p.get("parameterName"), p.get("value"), p.get("parameterUnit", ""))
        return

    try:
        data = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        data = {}

    for name, needs, fn in (
        ("Nibe", ("MYUPLINK_CLIENT_ID", "MYUPLINK_CLIENT_SECRET"), nibe),
        ("Solis", ("SOLIS_KEY_ID", "SOLIS_KEY_SECRET"), solis),
        ("Tibber", ("TIBBER_TOKEN",), tibber),
        ("Kalender", ("ICAL_URL",), kalender),
    ):
        if not all(os.environ.get(k) for k in needs):
            print(f"{name}: nycklar saknas, hoppar över")
            continue
        try:
            data.update(fn())
            data[f"{name.lower()}_ok"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            print(f"{name}: OK")
        except Exception as e:  # behåll senast kända värden
            print(f"{name}: misslyckades ({type(e).__name__}: {e}) – behåller gamla värden")

    data["uppdaterad"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    json.dump(data, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
