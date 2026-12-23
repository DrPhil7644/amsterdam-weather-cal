#!/usr/bin/env python3
"""Fetch weeronline forecasts for all cities, merge with past events, write ICS files.

Trips: trips.json lists holiday destinations that get an extra daily event
("✈️ Marbella: …") in one city's calendar, only for the trip dates. Weeronline
forecasts 14 days ahead, so trip events appear about two weeks before departure.
"""
import sys, os, re, json
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
from api.weather import CITIES, _fetch_forecast, _fetch_pollen, _build_ics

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
    blocks = re.findall(r"BEGIN:VEVENT.*?END:VEVENT", ics, re.DOTALL)
    return [b.replace("SUMMARY:", f"SUMMARY:✈️ {trip['name']}: ", 1) for b in blocks]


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
