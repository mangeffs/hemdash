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
    alla, meta = {}, {}
    for p in allpts:
        v = p.get("value")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > -30000:
            pid = str(p["parameterId"])
            alla[pid] = round(v, 2)
            meta[pid] = [p.get("parameterName"), p.get("parameterUnit", "")]
    out["_arkiv_nibe"], out["_arkiv_nibe_meta"] = alla, meta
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


def _num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def _forst(d, *namn):
    """Första numeriska värdet bland möjliga fältnamn."""
    for n in namn:
        v = _num(d.get(n)) if isinstance(d, dict) else None
        if v is not None:
            return v
    return None


def _enhet_kwh(d, falt, enhetsfalt=None):
    """Energi i kWh; Solis anger ibland MWh/GWh i ett separat enhetsfält."""
    v = _num(d.get(falt))
    if v is None:
        return None
    u = str(d.get(enhetsfalt or falt + "Str") or d.get(falt + "Unit") or "").lower()
    if u.startswith("mwh"):
        v *= 1000
    elif u.startswith("gwh"):
        v *= 1e6
    return v


_IDRE = re.compile(r"([a-z](Id|Sn)$)|(^(id|sn|lat|lon|latitude|longitude|phone|zip)$)|((?i:time|stamp|date))")


def _siffror(d):
    """Numeriska fält utan identifierare/tider (för arkivet och loggen)."""
    return {k: v for k, v in d.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and not _IDRE.search(k)}


def _diag(namn, obj):
    """Skriv bara ut numeriska fält (inga serienummer, namn eller adresser) – loggen är offentlig."""
    try:
        if isinstance(obj, list):
            print(f"  [Solis diag] {namn}: lista med {len(obj)} poster")
            obj = obj[0] if obj else {}
        if isinstance(obj, dict):
            tal = {k: v for k, v in obj.items() if isinstance(v, (int, float)) and not isinstance(v, bool)
                   and not re.search(r"([a-z](Id|Sn)$)|(^(id|sn|lat|lon|latitude|longitude|phone|zip)$)|((?i:time|stamp))", k)}
            enh = {k: v for k, v in obj.items() if isinstance(v, str) and re.fullmatch(r"(?i)(k?w|k?wh|mwh|gwh|v|a|%|°c|℃|hz)", v.strip())}
            print(f"  [Solis diag] {namn}: {json.dumps({**tal, **enh}, ensure_ascii=False)[:1500]}")
    except Exception as e:
        print(f"  [Solis diag] {namn}: kunde inte skrivas ({e})")


def _lista(j):
    """Plocka ut listan med poster ur ett Solis-svar oavsett nivå."""
    d = j.get("data") if isinstance(j, dict) else None
    if isinstance(d, list):
        return d
    if isinstance(d, dict):
        for k in ("records", "page", "list", "data"):
            v = d.get(k)
            if isinstance(v, list):
                return v
            if isinstance(v, dict) and isinstance(v.get("records"), list):
                return v["records"]
    return []


def _kw(v, enhet=""):
    v = _num(v)
    if v is None:
        return None
    return v / 1000 if str(enhet).lower() == "w" else v


def solis():
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Stockholm")
    nu = datetime.now(tz)
    try:
        prev = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        prev = {}
    out = {}

    def anrop(path, body):
        time.sleep(1.2)  # Solis begränsar till ~2 anrop/s
        return solis_post(path, body)

    # 1) Anläggning: effekt nu och energisummor
    j = solis_post("/v1/api/userStationList", {"pageNo": 1, "pageSize": 10})
    st = j["data"]["page"]["records"][0]
    _diag("station", st)
    out["_arkiv_sol_st"] = {k: v for k, v in _siffror(st).items() if v != 0}
    sid = st.get("id")
    kw = _kw(st.get("power"), st.get("powerStr") or "kW")
    if kw is not None:
        out["sol_nu"] = round(kw, 2)
    v = _enhet_kwh(st, "dayEnergy")
    if v is not None:
        out["sol_idag"] = round(v, 1)
    for fält, namn in (("monthEnergy", "sol_manad"), ("yearEnergy", "sol_ar"), ("allEnergy", "sol_tot")):
        v = _enhet_kwh(st, fält)
        if v is not None:
            out[namn] = round(v, 1)
    kap = _kw(st.get("capacity"), st.get("capacityStr") or "kW")
    if kap:
        out["sol_kap"] = round(kap, 2)
    for fält, namn in (("dayIncome", "sol_inkomst_idag"), ("allIncome", "sol_inkomst_tot")):
        v = _num(st.get(fält))
        if v is not None:
            out[namn] = round(v, 1)

    # 2) Växelriktare: batteri, nät, husets last, temperatur …
    try:
        ij = anrop("/v1/api/inverterList", {"pageNo": 1, "pageSize": 10, "stationId": sid})
        inv = (_lista(ij) or [{}])[0]
        _diag("inverterList", inv)
        iid, isn = inv.get("id"), inv.get("sn")
        det = anrop("/v1/api/inverterDetail", {"id": iid, "sn": isn}).get("data") or {}
        _diag("inverterDetail", det)
        x = {}
        for namn, fält in (
            ("batt_soc", ("batteryCapacitySoc", "batterySoc", "soc")),
            ("batt_kw", ("batteryPower", "storageBatteryPower")),
            ("nat_kw", ("psum", "gridPower", "meterPower")),
            ("hus_kw", ("familyLoadPower", "homeLoadPower", "loadPower")),
            ("temp", ("inverterTemperature", "temperature", "inverterTemp")),
            ("dc_kw", ("pac", "dcPac")),
            ("kopt_idag", ("gridPurchasedTodayEnergy", "gridBuyTodayEnergy")),
            ("salt_idag", ("gridSellTodayEnergy", "gridSoldTodayEnergy")),
            ("hus_idag", ("homeLoadEnergy", "homeLoadTodayEnergy")),
            ("kopt_tot", ("gridPurchasedTotalEnergy",)),
            ("salt_tot", ("gridSellTotalEnergy",)),
            ("hus_tot", ("homeLoadTotalEnergy",)),
            ("batt_laddn_idag", ("batteryTodayChargeEnergy",)),
            ("batt_urladdn_idag", ("batteryTodayDischargeEnergy",)),
        ):
            v = _forst(det, *fält)
            if v is not None:
                x[namn] = round(v, 2)
        # strängar (spänning/ström per panelsträng)
        strangar = []
        for i in range(1, 9):
            u, a = _forst(det, f"uPv{i}"), _forst(det, f"iPv{i}")
            if u and u > 0:
                strangar.append([i, round(u, 0), round(a or 0, 1)])
        # Utan batteri/elmätare rapporterar Solis nollor – visa dem inte
        har_batt = (_num(st.get("batteryCapacityEnergy")) or 0) > 0 or (_num(st.get("batteryTotalChargeEnergy")) or 0) > 0
        for n in list(x):
            if n.startswith("batt_") and not har_batt:
                del x[n]
            elif n in ("nat_kw", "hus_kw", "kopt_idag", "salt_idag", "hus_idag", "kopt_tot", "salt_tot", "hus_tot") and not x[n]:
                del x[n]
        if strangar:
            x["strangar"] = strangar
        if x.get("dc_kw") is not None and str(det.get("pacStr") or det.get("pacUnit") or "").lower() == "w":
            x["dc_kw"] = round(x["dc_kw"] / 1000, 2)
        out["_arkiv_sol_inv"] = {k: v for k, v in _siffror(det).items() if v != 0}
        if x:
            out["sol_inv"] = x
        # fel/varningar (bara antal – inga detaljer i offentlig logg)
        st_txt = det.get("state")
        if _num(st_txt) is not None:
            out["sol_status"] = int(_num(st_txt))
    except Exception as e:
        print(f"  Solis växelriktare: hoppar över ({type(e).__name__}: {e})")
        isn = iid = None

    # 3) Dagens kurva (och gårdagens, sparad från föregående dag)
    try:
        idag = nu.strftime("%Y-%m-%d")
        tzh = int(nu.utcoffset().total_seconds() // 3600)
        body = {"id": sid, "money": "SEK", "time": idag, "timeZone": tzh}
        dj = anrop("/v1/api/stationDay", body)
        rader = _lista(dj)
        if rader:
            _diag("stationDay", rader)
        kurva = []
        for r in rader:
            ts = _num(r.get("dataTimestamp") or r.get("time") or r.get("dateTime"))
            pw = _kw(r.get("power") if r.get("power") is not None else r.get("pac"), r.get("powerStr") or r.get("unit") or "kW")
            if ts is None or pw is None:
                continue
            if ts > 1e11:
                ts /= 1000
            d = datetime.fromtimestamp(ts, tz)
            if d.strftime("%Y-%m-%d") != idag:
                continue
            kurva.append([d.hour * 60 + d.minute, round(pw, 2)])
        kurva.sort()
        if prev.get("sol_kurva_datum") and prev["sol_kurva_datum"] != idag and prev.get("sol_kurva"):
            out["sol_kurva_igar"] = prev["sol_kurva"]
        elif prev.get("sol_kurva_igar"):
            out["sol_kurva_igar"] = prev["sol_kurva_igar"]
        if kurva:
            out["sol_kurva"] = kurva
            out["sol_kurva_datum"] = idag
            out["sol_topp"] = max(p[1] for p in kurva)
    except Exception as e:
        print(f"  Solis dagskurva: hoppar över ({type(e).__name__}: {e})")

    # 4) Månad/år/total – ändras långsamt, hämtas högst var 3:e timme
    try:
        senast = datetime.fromisoformat(prev["sol_lang_ok"]).timestamp()
    except Exception:
        senast = 0
    if time.time() - senast > 3 * 3600 or not prev.get("sol_dagar"):
        try:
            mj = anrop("/v1/api/stationMonth", {"id": sid, "money": "SEK", "month": nu.strftime("%Y-%m")})
            rader = _lista(mj)
            if rader:
                _diag("stationMonth", rader)
            dagar = {}
            for r in rader:
                e = _enhet_kwh(r, "energy")
                ts = _num(r.get("date"))
                lbl = str(r.get("dateStr") or r.get("date") or "")
                m = re.search(r"(\d{4})-(\d{2})-(\d{2})", lbl)
                if m and e is not None:
                    dagar[m.group(0)] = round(e, 1)
                elif e is not None and ts and ts > 1e11:
                    dagar[datetime.fromtimestamp(ts / 1000, tz).strftime("%Y-%m-%d")] = round(e, 1)
            if dagar:
                gamla = prev.get("sol_dagar") or {}
                gamla.update(dagar)
                out["sol_dagar"] = {k: gamla[k] for k in sorted(gamla)[-120:]}
        except Exception as e:
            print(f"  Solis månad: hoppar över ({type(e).__name__}: {e})")
        try:
            yj = anrop("/v1/api/stationYear", {"id": sid, "money": "SEK", "year": nu.strftime("%Y")})
            rader = _lista(yj)
            if rader:
                _diag("stationYear", rader)
            man = {}
            for r in rader:
                e = _enhet_kwh(r, "energy")
                lbl = str(r.get("dateStr") or r.get("date") or "")
                m = re.search(r"(\d{4})-(\d{2})", lbl)
                if m and e is not None:
                    man[m.group(0)] = round(e, 0)
            if man:
                gamla = prev.get("sol_manader") or {}
                gamla.update(man)
                out["sol_manader"] = {k: gamla[k] for k in sorted(gamla)[-36:]}
        except Exception as e:
            print(f"  Solis år: hoppar över ({type(e).__name__}: {e})")
        out["sol_lang_ok"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return out


# ---------------- Tibber ----------------
def tibber():
    url = os.environ.get("TIBBER_URL", "https://api.tibber.com/v1-beta/gql")
    q = ("{ viewer { websocketSubscriptionUrl homes { id features { realTimeConsumptionEnabled } "
         "currentSubscription { priceInfo { current { total energy tax level startsAt } "
         "today { total startsAt level } tomorrow { total startsAt level } } } "
         "consumption(resolution: HOURLY, last: 768) { nodes { from to consumption cost unitPrice } } } } }")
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
    tz = ZoneInfo("Europe/Stockholm")
    nu = datetime.now(tz)
    allnodes = ((h.get("consumption") or {}).get("nodes")) or []

    def lokal(n):
        return datetime.fromisoformat(str(n["from"])).astimezone(tz)

    # Pris per timme (kr/kWh): unitPrice, annars kostnad/förbrukning
    prishour, rader = {}, []
    for n in allnodes:
        try:
            t = lokal(n)
        except Exception:
            continue
        kwh, kr = n.get("consumption"), n.get("cost")
        p = n.get("unitPrice")
        if p is None and kwh and kr is not None:
            p = kr / kwh
        if p is not None:
            prishour[t.strftime("%Y-%m-%dT%H")] = p
        rader.append((t, kwh, kr))
    for x in out.get("pris_idag", []):
        try:
            prishour[datetime.fromisoformat(x["t"]).astimezone(tz).strftime("%Y-%m-%dT%H")] = x["v"] / 100
        except Exception:
            pass
    out["_prishour"] = prishour
    # Såld el (om elmätaren rapporterar export): kWh och säljpris per timme
    try:
        qp = ("{ viewer { homes { id production(resolution: HOURLY, last: 768) "
              "{ nodes { from to production profit unitPrice } } } } }")
        jp = http(url, data=json.dumps({"query": qp}).encode(), headers={
            "Authorization": "Bearer " + os.environ["TIBBER_TOKEN"], "Content-Type": "application/json"})
        ph = next((x for x in jp["data"]["viewer"]["homes"] if x["id"] == h["id"]), None)
        exp = {}
        for n in ((ph or {}).get("production") or {}).get("nodes") or []:
            if n.get("production") is None:
                continue
            sp = n.get("unitPrice")
            if sp is None and n.get("profit") is not None and n["production"]:
                sp = n["profit"] / n["production"]
            exp[lokal(n).strftime("%Y-%m-%dT%H")] = (n["production"], sp)
        out["_exphour"] = exp
        print(f"  Tibber export: {len(exp)} timmar, summa {round(sum(v[0] for v in exp.values()), 1)} kWh")
    except Exception as e:
        print(f"  Tibber export: saknas ({type(e).__name__}: {e})")

    # Förbrukning/kostnad: idag, denna vecka (från måndag), denna månad
    idag = nu.date()
    gr = {"idag": idag, "vecka": idag - timedelta(days=idag.weekday()), "manad": idag.replace(day=1)}
    sam = {k: {"kwh": 0.0, "kr": 0.0} for k in gr}
    for t, kwh, kr in rader:
        for k, fran in gr.items():
            if t.date() >= fran and kwh is not None:
                sam[k]["kwh"] += kwh
                sam[k]["kr"] += kr or 0
    out["kostnad"] = {k: {"kwh": round(v["kwh"], 2), "kr": round(v["kr"], 1), "fran": gr[k].isoformat()}
                      for k, v in sam.items()}
    out["forb_idag"] = out["kostnad"]["idag"]["kwh"]
    out["kost_idag"] = out["kostnad"]["idag"]["kr"]
    out["forb_timmar"] = [{"t": n["from"], "kwh": round(n["consumption"], 3),
                           "kr": (round(n["cost"], 2) if n.get("cost") is not None else None)}
                          for n in allnodes if n.get("consumption") is not None
                          and lokal(n) >= nu - timedelta(hours=60)]

    # Snittpris per dygn de senaste 30 dagarna (utan idag) som referens
    perdag = {}
    for k, p in prishour.items():
        perdag.setdefault(k[:10], []).append(p)
    dagar = []
    for i in range(1, 31):
        d = (idag - timedelta(days=i)).isoformat()
        if len(perdag.get(d, [])) >= 20:
            dagar.append({"d": d, "snitt": round(sum(perdag[d]) / len(perdag[d]) * 100, 1)})
    if dagar:
        out["pris_30d"] = {"snitt": round(sum(x["snitt"] for x in dagar) / len(dagar), 1),
                           "dagar": dagar, "antal": len(dagar)}
    return out


# ---------------- Tibber: långtidshistorik (dag/månad/år) ----------------
def tibber_historik():
    url = os.environ.get("TIBBER_URL", "https://api.tibber.com/v1-beta/gql")
    hdr = {"Authorization": "Bearer " + os.environ["TIBBER_TOKEN"], "Content-Type": "application/json"}

    def sida(upplosning, antal, fore):
        pek = (', before: "%s"' % fore) if fore else ""
        q = ("{ viewer { homes { id features { realTimeConsumptionEnabled } consumption(resolution: %s, last: %d%s) "
             "{ pageInfo { startCursor hasPreviousPage } nodes { from consumption cost } } } } }" % (upplosning, antal, pek))
        j = http(url, data=json.dumps({"query": q}).encode(), headers=hdr, timeout=40)
        if j.get("errors"):
            raise RuntimeError(str(j["errors"][0].get("message")))
        homes = j["data"]["viewer"]["homes"]
        h = next((x for x in homes if (x.get("features") or {}).get("realTimeConsumptionEnabled")), homes[0])
        c = h.get("consumption") or {}
        pi = c.get("pageInfo") or {}
        ut = [[str(n["from"]), round(n["consumption"], 2), round(n.get("cost") or 0, 2)]
              for n in (c.get("nodes") or []) if n.get("consumption") is not None]
        return ut, (pi.get("startCursor") if pi.get("hasPreviousPage") else None)

    def fraga(upplosning, antal, max_sidor):
        alla, fore = {}, None
        for _ in range(max_sidor):
            ut, fore = sida(upplosning, antal, fore)
            for r in ut:
                alla[r[0]] = r
            if not fore or not ut:
                break
        return [alla[k] for k in sorted(alla)]

    out = {}
    for namn, upp, antal, sidor, klipp in (("dag", "DAILY", 100, 4, 10), ("manad", "MONTHLY", 24, 3, 7), ("ar", "ANNUAL", 10, 1, 4)):
        try:
            out[namn] = [[r[0][:klipp], r[1], r[2]] for r in fraga(upp, antal, sidor)]
        except Exception as e:
            print(f"  Historik {namn}: misslyckades ({type(e).__name__}: {e})")
    if not out.get("manad"):
        raise RuntimeError("ingen historik kunde hämtas")
    return {"hist_el": out}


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


# ---------------- Familjebilder (delade Google Drive-mappar) ----------------
def drive_mappar():
    """DRIVE_MAPP: en mapp per rad, 'Namn=länk' eller bara länken/id:t.
    Mapparna måste vara delade som 'Alla med länken'. Bilder direkt i mappen räknas (inte undermappar)."""
    mappar = []
    for rad in os.environ["DRIVE_MAPP"].replace("\r", "").split("\n"):
        rad = rad.strip()
        if not rad:
            continue
        if re.match(r"^https?://", rad) or re.match(r"^[\w-]{20,}$", rad) or "=" not in rad:
            namn, lank = "", rad
        else:
            namn, lank = [x.strip() for x in rad.split("=", 1)]
        mappar.append((namn or f"Mapp {len(mappar) + 1}", lank))
    return mappar


def _datum_fran_filnamn(namn):
    """IMG_20190614_153012.jpg, PXL_20210614_..., 2019-06-14 15.30.12.jpg …"""
    m = re.search(r"(?<!\d)((?:19|20)\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)", namn)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def _plats(lat, lon, cache, budget):
    """Ortnamn för koordinater via BigDataCloud (gratis, ingen nyckel). Cachas på ~1 km."""
    nyckel = f"{lat:.2f},{lon:.2f}"
    if nyckel in cache:
        return cache[nyckel]
    if budget[0] <= 0:
        return None
    budget[0] -= 1
    try:
        j = http("https://api.bigdatacloud.net/data/reverse-geocode-client?latitude=%s&longitude=%s&localityLanguage=sv" % (lat, lon))
        ort = j.get("locality") or j.get("city") or j.get("principalSubdivision") or ""
        land = j.get("countryName") or ""
        if land.lower().startswith("sverige") or land.lower() == "sweden":
            land = ""
        txt = ", ".join(x for x in (ort, land) if x)
    except Exception as e:
        print(f"  Ortnamn: misslyckades ({type(e).__name__})")
        return None
    cache[nyckel] = txt
    return txt


def drive_bilder_en(lank, cache, budget):
    import random
    m = re.search(r"folders/([\w-]+)", lank) or re.search(r"[?&]id=([\w-]+)", lank)
    mapp = m.group(1) if m else lank
    nyckel = os.environ.get("GOOGLE_API_KEY", "").strip()
    filer = []   # (id, namn, datum, lat, lon)
    if nyckel:   # Drive API: ger även EXIF (datum, GPS) – kräver API-nyckel
        try:
            token = ""
            for _ in range(10):
                q = urllib.parse.urlencode({
                    "q": f"'{mapp}' in parents and mimeType contains 'image/' and trashed=false",
                    "fields": "nextPageToken,files(id,name,imageMediaMetadata(time,location))",
                    "pageSize": 1000, "key": nyckel, **({"pageToken": token} if token else {})})
                j = http("https://www.googleapis.com/drive/v3/files?" + q)
                for f in j.get("files", []):
                    im = f.get("imageMediaMetadata") or {}
                    t = str(im.get("time") or "")
                    dm = re.match(r"(\d{4}):(\d{2}):(\d{2})", t)
                    datum = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}" if dm else _datum_fran_filnamn(f.get("name", ""))
                    loc = im.get("location") or {}
                    filer.append((f["id"], f.get("name", ""), datum, loc.get("latitude"), loc.get("longitude")))
                token = j.get("nextPageToken")
                if not token:
                    break
        except Exception as e:
            print(f"  Drive API misslyckades ({type(e).__name__}: {e}) – provar utan nyckel")
            filer = []
    if not filer:
        req = urllib.request.Request("https://drive.google.com/embeddedfolderview?id=" + mapp,
                                     headers={"User-Agent": "Mozilla/5.0 " + UA})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
        sedda = set()
        for fid, titel in re.findall(r'id="entry-([\w-]+)".{0,800}?flip-entry-title">([^<]+)<', html, re.S):
            if re.search(r"\.(jpe?g|png|webp|heic)$", titel.strip(), re.I) and fid not in sedda:
                sedda.add(fid)
                filer.append((fid, titel.strip(), _datum_fran_filnamn(titel), None, None))
    if not filer:
        raise RuntimeError("hittade inga bilder (är mappen delad som 'Alla med länken'?)")
    if len(filer) > 150:   # stora album: slumpat urval vid varje körning
        filer = random.sample(filer, 150)
    urls, info = [], {}
    for fid, namn, datum, lat, lon in filer:
        urls.append("https://lh3.googleusercontent.com/d/" + fid + "=w1600")
        rad = {}
        if datum:
            rad["d"] = datum
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            ort = _plats(lat, lon, cache, budget)
            if ort:
                rad["p"] = ort
        if rad:
            info[fid] = rad
    return urls, info


def drive_bilder():
    try:
        prev = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        prev = {}
    cache = dict(prev.get("plats_cache") or {})
    budget = [25]   # högst 25 nya ortnamnsuppslag per körning
    ut, info = [], {}
    for namn, lank in drive_mappar():
        try:
            urls, i = drive_bilder_en(lank, cache, budget)
            ut.append({"namn": namn, "bilder": urls})
            info.update(i)
        except Exception as e:
            print(f"  Bilder, mappen '{namn}': misslyckades ({type(e).__name__}: {e})")
    if not ut:
        raise RuntimeError("inga bilder kunde hämtas")
    print(f"  Bilder: {sum(len(x['bilder']) for x in ut)} st, {len(info)} med datum/plats, {sum(1 for v in info.values() if 'p' in v)} med plats")
    return {"bilder_mappar": ut, "bilder": [], "bilder_info": info, "plats_cache": cache}


# ---------------- Värmepumpens kostnad (uppskattad) ----------------
def vp_kostnad(data, prishour, nu_ts):
    """Integrerar vp_effekt (kW) över tid till kWh per timme, sparas i data['vp_timmar'].
    Kostnaden = kWh * timpris. Börjar spara först när den här koden körts."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Stockholm")
    kw, sen = data.get("vp_effekt"), data.get("vp_senast")
    vt = data.setdefault("vp_timmar", {})
    if isinstance(kw, (int, float)) and isinstance(sen, list) and 0 < nu_ts - sen[0] <= 1800:
        dt_h = (nu_ts - sen[0]) / 3600
        medel = (kw + sen[1]) / 2
        mitt = datetime.fromtimestamp((nu_ts + sen[0]) / 2, tz).strftime("%Y-%m-%dT%H")
        vt[mitt] = round(vt.get(mitt, 0) + max(medel, 0) * dt_h, 4)
    if isinstance(kw, (int, float)):
        data["vp_senast"] = [nu_ts, kw]
    grans = (datetime.fromtimestamp(nu_ts, tz) - timedelta(days=33)).strftime("%Y-%m-%dT%H")
    for k in [k for k in vt if k < grans]:
        del vt[k]
    if not vt:
        return
    idag = datetime.fromtimestamp(nu_ts, tz).date()
    fran = {"idag": idag, "vecka": idag - timedelta(days=idag.weekday()), "manad": idag.replace(day=1)}
    reserv = (data.get("pris_nu") or 0) / 100
    res = {}
    for namn, d0 in fran.items():
        kwh = kr = 0.0
        for k, v in vt.items():
            if k[:10] >= d0.isoformat():
                kwh += v
                kr += v * prishour.get(k, reserv)
        res[namn] = {"kwh": round(kwh, 2), "kr": round(kr, 1)}
    data["vp_kostnad"] = res
    data["vp_fran"] = min(vt)[:10]


def sol_varde(data, prishour, nu_ts, exp=None):
    """Värdet av solproduktionen till ditt faktiska Tibber-pris (timme för timme)."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Stockholm")
    kurva = data.get("sol_kurva") or []
    idag = datetime.fromtimestamp(nu_ts, tz).date()
    if data.get("sol_kurva_datum") != idag.isoformat() or len(kurva) < 2:
        return
    tim = data.get("sol_timmar") or {}
    for k in [k for k in tim if k[:10] == idag.isoformat()]:
        del tim[k]
    for (m0, kw), (m1, _) in zip(kurva, kurva[1:] + [[kurva[-1][0] + 5, 0]]):
        h = int(m0 // 60)
        tim[f"{idag.isoformat()}T{h:02d}"] = tim.get(f"{idag.isoformat()}T{h:02d}", 0) + kw * min(m1 - m0, 15) / 60
    # prisreserv från Tibbers timpriser (öre -> kr)
    pris = dict(prishour or {})
    for lst in (data.get("pris_idag") or [], data.get("pris_imorgon") or []):
        for p in lst:
            if p.get("v") is not None:
                pris.setdefault(p["t"][:13], p["v"] / 100)
    grans = (datetime.fromtimestamp(nu_ts, tz) - timedelta(days=33)).strftime("%Y-%m-%dT%H")
    tim = {k: round(v, 3) for k, v in tim.items() if k >= grans}
    data["sol_timmar"] = tim
    reserv = (data.get("pris_nu") or 0) / 100
    res = {}
    fran = {"idag": idag, "igar": idag - timedelta(days=1), "vecka": idag - timedelta(days=idag.weekday()), "manad": idag.replace(day=1)}
    for namn, d0 in fran.items():
        kwh = kr = eget = salt = kr_eget = kr_salt = 0.0
        for k, v in tim.items():
            if k[:10] >= d0.isoformat() and (namn != "igar" or k[:10] == d0.isoformat()):
                p = pris.get(k, reserv)
                e, sp = (exp or {}).get(k, (0.0, None))
                e = min(max(e or 0.0, 0.0), v)
                sp = sp if sp is not None else p
                kwh += v
                eget += v - e
                salt += e
                kr_eget += (v - e) * p
                kr_salt += e * sp
        res[namn] = {"kwh": round(kwh, 2), "kr": round(kr_eget + kr_salt, 1),
                     "eget": round(eget, 2), "salt": round(salt, 2),
                     "kr_eget": round(kr_eget, 1), "kr_salt": round(kr_salt, 1)}
    data["sol_varde_export"] = bool(exp)
    data["sol_varde"] = res
    data["sol_varde_fran"] = min(tim)[:10]


# ---------------- Långtidsarkiv (separat gren i repot) ----------------
def arkiv(data, ark, nu_ts):
    """En rad per timme med råvärden från Nibe/Solis/Tibber, för framtida funktioner.
    Skrivs till ARKIV_DIR/ÅÅÅÅ/MM/DD.jsonl (workflowet committar till grenen 'arkiv')."""
    rot = os.environ.get("ARKIV_DIR")
    if not rot or not ark:
        return
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Stockholm")
    d = datetime.fromtimestamp(nu_ts, tz)
    fil = os.path.join(rot, f"{d:%Y}", f"{d:%m}", f"{d:%d}.jsonl")
    os.makedirs(os.path.dirname(fil), exist_ok=True)
    forsta_pa_dagen = not os.path.exists(fil)
    timme = d.strftime("%Y-%m-%dT%H")
    if not forsta_pa_dagen:
        with open(fil, encoding="utf-8") as f:
            rader = f.read().strip().splitlines()
        if rader and json.loads(rader[-1]).get("h") == timme:
            return
    rad = {"h": timme, "t": datetime.fromtimestamp(nu_ts, timezone.utc).isoformat(timespec="seconds")}
    if ark.get("_arkiv_nibe"):
        rad["nibe"] = ark["_arkiv_nibe"]
    sol = {}
    if ark.get("_arkiv_sol_st"):
        sol["st"] = ark["_arkiv_sol_st"]
    if ark.get("_arkiv_sol_inv"):
        sol["inv"] = ark["_arkiv_sol_inv"]
    if sol:
        rad["sol"] = sol
    tib = {k: data[k] for k in ("pris_nu", "pris_niva") if data.get(k) is not None}
    if tib:
        rad["tibber"] = tib
    ute = data.get("ute_varme")
    if ute is not None:
        rad["ute"] = ute
    if forsta_pa_dagen and data.get("sol_kurva_igar"):   # gårdagens solkurva (5-min) sparas en gång
        rad["sol_kurva_igar"] = data["sol_kurva_igar"]
    with open(fil, "a", encoding="utf-8") as f:
        f.write(json.dumps(rad, ensure_ascii=False, separators=(",", ":")) + "\n")
    meta = ark.get("_arkiv_nibe_meta")
    if meta:
        mf = os.path.join(rot, "nibe_parametrar.json")
        try:
            gam = json.load(open(mf, encoding="utf-8"))
        except Exception:
            gam = {}
        if any(k not in gam for k in meta):
            gam.update({k: v for k, v in meta.items() if k not in gam})
            json.dump(gam, open(mf, "w", encoding="utf-8"), ensure_ascii=False, indent=0, sort_keys=True)
    print(f"Arkiv: rad sparad ({os.path.getsize(fil)} B i dagens fil)")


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

    ok_nu, prishour, exp_nu, ark = set(), {}, None, {}
    for name, needs, fn in (
        ("Nibe", ("MYUPLINK_CLIENT_ID", "MYUPLINK_CLIENT_SECRET"), nibe),
        ("Solis", ("SOLIS_KEY_ID", "SOLIS_KEY_SECRET"), solis),
        ("Tibber", ("TIBBER_TOKEN",), tibber),
        ("Historik", ("TIBBER_TOKEN",), tibber_historik),
        ("Kalender", ("ICAL_URL",), kalender),
        ("Matsedel", (), matsedel),
        ("Bilder", ("DRIVE_MAPP",), drive_bilder),
    ):
        if not all(os.environ.get(k) for k in needs):
            print(f"{name}: nycklar saknas, hoppar över")
            continue
        if name == "Historik":  # ändras sällan: hämta högst var 3:e timme
            try:
                if time.time() - datetime.fromisoformat(data["historik_ok"]).timestamp() < 3 * 3600 and data.get("hist_el"):
                    print("Historik: färsk, hoppar över")
                    continue
            except Exception:
                pass
        try:
            res = fn()
            prishour = res.pop("_prishour", None) or prishour
            for kk in [kk for kk in res if kk.startswith("_arkiv")]:
                ark[kk] = res.pop(kk)
            exphour = res.pop("_exphour", None)
            if exphour is not None:
                exp_nu = exphour
            data.update(res)
            ok_nu.add(name)
            data[f"{name.lower()}_ok"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            print(f"{name}: OK")
        except Exception as e:  # behåll senast kända värden
            print(f"{name}: misslyckades ({type(e).__name__}: {e}) – behåller gamla värden")

    nu = int(time.time())
    if "Nibe" in ok_nu:
        try:
            vp_kostnad(data, prishour, nu)
        except Exception as e:
            print(f"VP-kostnad: misslyckades ({type(e).__name__}: {e})")

    if "Solis" in ok_nu:
        try:
            sol_varde(data, prishour, nu, exp_nu)
        except Exception as e:
            print(f"Solvärde: misslyckades ({type(e).__name__}: {e})")

    # Historik för små kurvor: en punkt per körning, senaste ~26 timmarna
    hist = data.setdefault("hist", {})
    for nyckel, kalla in (("ute_varme", "Nibe"), ("framledning", "Nibe"), ("varmvatten", "Nibe"),
                          ("inne", "Nibe"), ("vp_effekt", "Nibe"), ("pris_nu", "Tibber")):
        v = data.get(nyckel)
        if kalla in ok_nu and isinstance(v, (int, float)):
            hist.setdefault(nyckel, []).append([nu, v])
    for nyckel in list(hist):
        hist[nyckel] = [p for p in hist[nyckel] if p[0] > nu - 26 * 3600][-200:]

    try:
        arkiv(data, ark, nu)
    except Exception as e:
        print(f"Arkiv: misslyckades ({type(e).__name__}: {e})")

    data["uppdaterad"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    json.dump(data, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
