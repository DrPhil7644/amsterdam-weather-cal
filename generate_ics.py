#!/usr/bin/env python3
"""Fetch weeronline forecasts for all cities, merge with past events, write ICS files.

Trips: trips.json lists holiday destinations that get an extra daily event
("✈️ Marbella: …") in one city's calendar, only for the trip dates. Weeronline
forecasts 14 days ahead, so trip events appear about two weeks before departure.
"""
import sys, os, re, json
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
from api.weather import (CITIES, _fetch_forecast, _fetch_pollen, _build_ics,
                         _escape, _icon_emoji)

ROOT  = os.path.dirname(os.path.abspath(__file__))
DOCS  = os.path.join(ROOT, "docs")
TRIPS = os.path.join(ROOT, "trips.json")


def _read_events(path):
    """Return a list of (date, unfolded VEVENT block) from an ICS file."""
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    content = re.sub(r"\r\n[ \t]", "", content)
    out = []
    for block in re.findall(r"BEGIN:VEVENT.*?END:VEVENT", content, re.DOTALL):
        m = re.search(r"DTSTART;VALUE=DATE:(\d{8})", block)
        if m:
            out.append((m.group(1), block.strip()))
    return out


def _load_trips():
    if not os.path.exists(TRIPS):
        return []
    with open(TRIPS, "r", encoding="utf-8") as f:
        return json.load(f)


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _num(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _uv_label(uv):
    if uv >= 11: return "extreem"
    if uv >= 8:  return "zeer hoog"
    if uv >= 6:  return "hoog"
    if uv >= 3:  return "matig"
    return "laag"


def _trip_tips(d, emoji):
    """Practical tips from the combination of temperature, feels-like,
    humidity, UV, rain and wind."""
    tx    = _num(d.get("TXTX"), 20)
    tn    = _num(d.get("TNTN"), tx)
    feels = _num(d.get("FEELS_LIKE"), tx)
    hum   = _num(d.get("HUMIDITY"))
    uv    = _num(d.get("UVINDEX"), 0)
    rainp = _num(d.get("RRRK"), 0)
    bft   = _num(d.get("FFFF_BFT"), 0)
    tips  = []

    # sun
    if uv >= 8:
        tips.append("🧴 Zonnebrand SPF 50+: 20 min vóór de zon smeren, elke 2 uur "
                    "opnieuw en direct na zwemmen of zweten")
        tips.append("⛱️ Zoek tussen 12 en 16 uur de schaduw op")
    elif uv >= 6:
        tips.append("🧴 Zonnebrand SPF 30–50: elke 2 uur opnieuw smeren en na zwemmen")
    elif uv >= 3:
        tips.append("🧴 Zonnebrand SPF 30 's ochtends, opnieuw na zwemmen of zweten")
    if uv >= 6 or feels >= 28:
        tips.append("🧢 Pet of zonnehoed en een zonnebril")

    # heat + hydration
    if feels >= 38:
        tips.append("🥵 Hittestress: zware inspanning tussen 11 en 17 uur vermijden")
    elif feels >= 32:
        tips.append("🏃 Sporten of wandelen: vroeg in de ochtend of na 17 uur")
    if feels >= 35 or (tx >= 32 and hum is not None and hum >= 60):
        tips.append("💧 Drink ruim 3 liter water, en bij veel zweten iets zouts of ORS")
    elif feels >= 30:
        tips.append("💧 Drink 2,5–3 liter water verspreid over de dag")
    elif feels >= 26:
        tips.append("💧 Neem altijd een fles water mee")

    # humidity
    if hum is not None:
        if hum >= 75 and tx >= 27:
            tips.append("😓 Benauwd: zweet verdampt slecht, dus luchtige katoenen of "
                        "linnen kleding")
        elif hum <= 35 and tx >= 25:
            tips.append("🫧 Droge lucht: extra drinken en lippenbalsem")

    # rain / thunder
    if emoji == "⛈️":
        tips.append("⛈️ Kans op onweer: bij onweer uit het water en binnen schuilen")
    if rainp >= 60:
        tips.append("☔ Paraplu of regenjas mee")
    elif rainp >= 30:
        tips.append("🌂 Kans op een bui: compacte paraplu in de tas")

    # wind / cool
    if bft >= 6:
        tips.append("🌬️ Harde wind: let op hoge golven en de vlag aan het strand")
    if tn <= 12:
        tips.append(f"🧥 Koel in de ochtend en avond (min {tn:.0f}°C): vest of jas mee")
    return tips


def _trip_text(trip, d):
    """Summary and description for one trip day."""
    emoji = d.get("EMOJI") or _icon_emoji(d.get("WXCO_WOL", ""))
    tx, tn = d.get("TXTX", "?"), d.get("TNTN", "?")
    feels  = d.get("FEELS_LIKE", tx)
    wx     = d.get("WXCO_TEXT", "")
    hum    = d.get("HUMIDITY")
    uv     = _num(d.get("UVINDEX"), 0)
    rain, rainp = d.get("RRRR") or 0, d.get("RRRK") or 0

    feel_txt = ""
    if _num(feels) is not None and _num(tx) is not None and abs(_num(feels) - _num(tx)) >= 2:
        feel_txt = f" (voelt {feels}°C)"
    summary = f"✈️ {trip['name']}: {emoji} {tx}°C{feel_txt} · {wx}"

    lines = [wx, "",
             f"🌡️ {tn}–{tx}°C · gevoelstemperatuur {feels}°C"]
    if hum is not None:
        lines.append(f"💧 Luchtvochtigheid: {hum}%")
    lines.append(f"💨 Wind: {d.get('DDDD', '')} {d.get('FFFF_BFT', 0)} bft")
    if rainp > 0:
        lines.append(f"🌧️ Neerslag: {rain:.1f}mm ({rainp}%)" if rain > 0
                     else f"🌦️ Neerslagkans: {rainp}%")
    if uv:
        lines.append(f"☀️ UV-index: {uv:.0f} ({_uv_label(uv)})")
    tips = _trip_tips(d, emoji)
    if tips:
        lines += ["", "Tips:"] + tips
    lines.append("📍 weeronline.nl")
    return summary, "\n".join(lines)


def _trip_events(trip, city):
    """Unfolded VEVENT blocks for the trip days currently in the forecast."""
    key = f"{city}-trip-{_slug(trip['name'])}"
    CITIES[key] = {"name": trip["name"], "url_base": trip["url_base"]}
    try:
        days = [d for d in _fetch_forecast(key)
                if trip["from"] <= d["ValidDay"] <= trip["to"]]
        if not days:
            return []
        ics = _build_ics(days, {}, city=key)
    finally:
        del CITIES[key]
    ics = re.sub(r"\r\n[ \t]", "", ics)
    by_date = {d["ValidDay"].replace("-", ""): d for d in days}
    out = []
    for b in re.findall(r"BEGIN:VEVENT.*?END:VEVENT", ics, re.DOTALL):
        date = re.search(r"DTSTART;VALUE=DATE:(\d{8})", b).group(1)
        summary, desc = _trip_text(trip, by_date[date])
        b = re.sub(r"^SUMMARY:.*$", lambda m: "SUMMARY:" + _escape(summary),
                   b, count=1, flags=re.M)
        b = re.sub(r"^DESCRIPTION:.*$", lambda m: "DESCRIPTION:" + _escape(desc),
                   b, count=1, flags=re.M)
        out.append(b)
    return out


today = datetime.now().strftime("%Y%m%d")
trips = _load_trips()

# Drop trips that ended before today (i.e. from the day after the last day).
# Their days stay in the calendar as normal past events.
iso_today = datetime.now().strftime("%Y-%m-%d")
active = [t for t in trips if t["to"] >= iso_today]
if len(active) != len(trips):
    for t in trips:
        if t not in active:
            print(f"trip {t['name']} ended {t['to']}: removed from trips.json",
                  file=sys.stderr)
    with open(TRIPS, "w", encoding="utf-8") as f:
        json.dump(active, f, ensure_ascii=False, indent=2)
        f.write("\n")
    trips = active

for city in CITIES:
    out      = os.path.join(DOCS, f"{city}-weather.ics")
    existing = _read_events(out)
    past     = [b for d, b in existing if d < today]

    extra = []
    for trip in trips:
        if trip.get("calendar") != city:
            continue
        try:
            evs = _trip_events(trip, city)
        except Exception as exc:
            # keep the trip's upcoming days from the last good run
            tag = f"-{city}-trip-{_slug(trip['name'])}-weeronline@cal"
            evs = [b for d, b in existing if d >= today and tag in b]
            print(f"{city}: trip {trip['name']} fetch failed ({exc}); "
                  f"kept {len(evs)} earlier events", file=sys.stderr)
        extra += evs

    ics = _build_ics(_fetch_forecast(city), _fetch_pollen(city),
                     past_events=past + extra, city=city)

    with open(out, "w", encoding="utf-8") as f:
        f.write(ics)

    total   = len(re.findall(r"BEGIN:VEVENT", ics))
    current = total - len(past) - len(extra)
    print(f"{city}: {total} events ({len(past)} past + {current} new"
          f" + {len(extra)} trip) → {out}", file=sys.stderr)
