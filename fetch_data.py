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
import base64, hashlib, hmac, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from html.parser import HTMLParser
from datetime import date, datetime, timedelta, timezone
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


# Fler värden för detaljvyn (nyckel -> parameterId). Sparas under "nibe" i data.json.
NIBE_EXTRA = {
    "retur": "10", "vv_laddning": "12", "kondensor": "15", "utblas": "16", "avluft": "23",
    "ute_snitt": "54", "komp_hz": "5927", "term_effekt": "24982", "grad_min": "781", "fan": "5952",
    "tot_prod": "28392", "tot_forb": "28393", "prod_vv": "25134", "forb_vv": "25138",
    "prod_vme": "25133", "forb_vme": "25137", "komp_timmar": "1961", "tillsats_timmar": "1755",
    "tryck_hog": "6994", "tryck_lag": "94", "larm": "3375", "vv_start": "10894",
}


def nibe():
    allpts = nibe_points()
    pts = {str(p["parameterId"]): p for p in allpts}
    out = {}
    for key, pid in NIBE_MAP.items():
        v = pts.get(pid, {}).get("value")
        if isinstance(v, (int, float)):
            out[key] = round(v, 1)
    extra = {}
    for key, pid in NIBE_EXTRA.items():
        v = pts.get(pid, {}).get("value")
        if isinstance(v, (int, float)) and v > -30000:   # -32768 = givare saknas
            extra[key] = round(v, 2)
    out["nibe"] = extra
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
         "currentSubscription { priceInfo { current { total energy tax level startsAt } "
         "today { total startsAt level } tomorrow { total startsAt level } } } "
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
    pi = ((h.get("currentSubscription") or {}).get("priceInfo")) or {}
    cur = pi.get("current") or {}
    if cur.get("total") is not None:
        out["pris_nu"] = round(cur["total"] * 100, 1)  # öre/kWh inkl. skatt och moms
    out["pris_niva"] = cur.get("level")
    for nyckel, lista in (("pris_idag", "today"), ("pris_imorgon", "tomorrow")):
        out[nyckel] = [{"t": x["startsAt"], "v": round(x["total"] * 100, 1), "n": x.get("level")}
                       for x in (pi.get(lista) or []) if x.get("total") is not None]
    from zoneinfo import ZoneInfo
    idag = datetime.now(ZoneInfo("Europe/Stockholm")).date().isoformat()
    nodes = [n for n in (((h.get("consumption") or {}).get("nodes")) or []) if str(n.get("from", ""))[:10] == idag]
    allnodes = ((h.get("consumption") or {}).get("nodes")) or []
    out["forb_timmar"] = [{"t": n["from"], "kwh": round(n["consumption"], 3),
                           "kr": (round(n["cost"], 2) if n.get("cost") is not None else None)}
                          for n in allnodes if n.get("consumption") is not None]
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
            for e in recurring_ical_events.of(cal).between(start, start + timedelta(days=90)):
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
    return {"kalender_handelser": out[:300], "kalendrar": namn_ok}


# ---------------- Skolmat (Montessoriskolan) ----------------
MATSEDEL_URL = "https://www.montessoriskolan.nu/matsedel/"
DAGNAMN = ["måndag", "tisdag", "onsdag", "torsdag", "fredag"]


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            t = " ".join(data.split())
            if t:
                self.chunks.append(t)


def vecka_datum(vecka, dagindex, idag):
    """Måndag=0. Väljer det år där datumet ligger närmast idag (hanterar årsskiftet)."""
    kand = []
    for y in (idag.year - 1, idag.year, idag.year + 1):
        try:
            kand.append(date.fromisocalendar(y, vecka, dagindex + 1))
        except ValueError:
            pass
    return min(kand, key=lambda d: abs((d - idag).days))


def tolka_matsedel(chunks, idag):
    veckor, cur = [], None
    dag_re = re.compile(r"^(måndag|tisdag|onsdag|torsdag|fredag)\b\s*[:\-–—]?\s*(.*)$", re.I)
    vecka_re = re.compile(r"matsedel\s+v(?:ecka|\.)?\s*(\d{1,2})", re.I)
    i = 0
    while i < len(chunks):
        c = chunks[i]
        m = vecka_re.search(c)
        if m:
            cur = {"vecka": int(m.group(1)), "dagar": []}
            veckor.append(cur)
        elif cur is not None:
            d = dag_re.match(c)
            if d:
                rest = d.group(2).strip()
                if not rest and i + 1 < len(chunks) and not dag_re.match(chunks[i + 1]) and not vecka_re.search(chunks[i + 1]):
                    i += 1
                    rest = chunks[i]
                idx = DAGNAMN.index(d.group(1).lower())
                cur["dagar"].append({"dag": d.group(1).capitalize(), "idx": idx, "ratt": rest})
        i += 1
    out = []
    for v in veckor:
        if len(v["dagar"]) >= 3:
            for x in v["dagar"]:
                x["datum"] = vecka_datum(v["vecka"], x.pop("idx"), idag).isoformat()
            out.append(v)
    if not out:
        raise RuntimeError("hittade ingen matsedel på sidan")
    return out


def matsedel():
    req = urllib.request.Request(MATSEDEL_URL, headers={"User-Agent": UA})
    p = _Text()
    p.feed(urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace"))
    from zoneinfo import ZoneInfo
    return {"matsedel": tolka_matsedel(p.chunks, datetime.now(ZoneInfo("Europe/Stockholm")).date())}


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

    ok_nu = set()
    for name, needs, fn in (
        ("Nibe", ("MYUPLINK_CLIENT_ID", "MYUPLINK_CLIENT_SECRET"), nibe),
        ("Solis", ("SOLIS_KEY_ID", "SOLIS_KEY_SECRET"), solis),
        ("Tibber", ("TIBBER_TOKEN",), tibber),
        ("Kalender", ("ICAL_URL",), kalender),
        ("Matsedel", (), matsedel),
    ):
        if not all(os.environ.get(k) for k in needs):
            print(f"{name}: nycklar saknas, hoppar över")
            continue
        try:
            data.update(fn())
            ok_nu.add(name)
            data[f"{name.lower()}_ok"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            print(f"{name}: OK")
        except Exception as e:  # behåll senast kända värden
            print(f"{name}: misslyckades ({type(e).__name__}: {e}) – behåller gamla värden")

    # Historik för små kurvor: en punkt per körning, senaste ~26 timmarna
    nu = int(time.time())
    hist = data.setdefault("hist", {})
    for nyckel, kalla in (("ute_varme", "Nibe"), ("framledning", "Nibe"), ("varmvatten", "Nibe"),
                          ("inne", "Nibe"), ("vp_effekt", "Nibe"), ("pris_nu", "Tibber")):
        v = data.get(nyckel)
        if kalla in ok_nu and isinstance(v, (int, float)):
            hist.setdefault(nyckel, []).append([nu, v])
    for nyckel in list(hist):
        hist[nyckel] = [p for p in hist[nyckel] if p[0] > nu - 26 * 3600][-200:]

    data["uppdaterad"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    json.dump(data, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
