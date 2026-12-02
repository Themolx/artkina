"""Resident Advisor (ra.co) koncerty v Praze přes interní GraphQL endpoint.

RA pokrývá elektroniku, experiment a klubovou scénu (Roxy, Ankali, Cross, Punctum, Bike Jesus, Kasárna Karlín,
Bukanyr, Fuchs2, Café V Lese atd.). Endpoint eventListings s filtrem listingDate vrací budoucí akce
pro danou oblast. Stránkování po 50 položkách, max 3 stránky (150 eventů).
"""

import re
import time
from datetime import date, timedelta

import requests

from sources.goout import norm, same_venue, short

GRAPHQL = "https://ra.co/graphql"
AREA_PRAGUE = 451
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

QUERY = """
{
  eventListings(
    filters: {
      areas: { eq: %d }
      listingDate: { gte: "%s", lte: "%s" }
    }
    pageSize: %d
    page: %d
  ) {
    data {
      id
      event {
        id title date startTime endTime contentUrl cost attending
        venue { id name address website contentUrl location { latitude longitude } }
        artists { name }
        genres { name }
        flyerFront
      }
    }
    totalResults
  }
}
"""

PAGE_SIZE = 50
MAX_PAGES = 3

session = requests.Session()
session.headers.update({
    "User-Agent": UA,
    "Content-Type": "application/json",
    "Referer": "https://ra.co/events/cz/prague",
})

GENRE_MAP = {
    "drum & bass": "drum & bass", "drum n bass": "drum & bass",
    "techno": "techno", "tech house": "tech house", "house": "house",
    "deep house": "deep house", "progressive house": "progressive house",
    "electro": "electro", "electronica": "elektronika",
    "ambient": "ambient", "experimental": "experiment",
    "acid": "acid", "breakbeat": "breakbeat",
    "bass": "bass", "uk funky": "UK funky", "garage": "garage",
    "hardcore": "hardcore", "industrial": "industrial",
    "minimal": "minimal", "dub": "dub", "downtempo": "downtempo",
    "noise": "noise", "idm": "IDM", "psychedelic": "psychedelie",
    "ghetto tech": "ghetto tech",
    "disco": "disco", "funk / soul": "funk",
    "hip-hop": "hip-hop", "club": "club",
    "jungle": "jungle", "psytrance": "psytrance",
}


def _genres(raw: list) -> list:
    out = []
    for g in raw:
        name = (g.get("name") or "").strip()
        mapped = GENRE_MAP.get(name.lower(), name)
        if mapped and mapped not in out:
            out.append(mapped)
    return out[:3] or ["elektronika"]


def _day_time(ts: str) -> tuple:
    """'2026-11-28T23:00:00.000' -> ('2026-11-28', '23:00')"""
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", ts or "")
    return (m.group(1), m.group(2)) if m else ("", "")


def fetch(start: str, end: str) -> list:
    """Stáhne pražské eventy z RA v daném období. Vrací surový seznam eventů."""
    all_events = []
    for page in range(1, MAX_PAGES + 1):
        q = QUERY % (AREA_PRAGUE, start, end, PAGE_SIZE, page)
        r = session.post(GRAPHQL, json={"query": q}, timeout=30)
        r.raise_for_status()
        data = r.json()
        if "errors" in data:
            raise RuntimeError(f"RA GraphQL: {data['errors'][0].get('message', data['errors'])}")
        listings = (data.get("data") or {}).get("eventListings") or {}
        items = listings.get("data") or []
        total = listings.get("totalResults") or 0
        for item in items:
            ev = item.get("event")
            if ev:
                all_events.append(ev)
        if page * PAGE_SIZE >= total:
            break
        time.sleep(0.3)
    return all_events


def venue_record(v: dict) -> dict:
    loc = v.get("location") or {}
    lat = loc.get("latitude") or 0
    lng = loc.get("longitude") or 0
    name = (v.get("name") or "").strip()
    addr = (v.get("address") or "").strip()
    return {
        "id": f"ra-{v['id']}",
        "slug": f"ra-{norm(name).replace(' ', '-')[:40] or 'x'}",
        "name": name,
        "kind": "music",
        "address": addr,
        "maps": f"https://www.google.com/maps/search/?api=1&query={lat},{lng}" if lat and lng and lat != 0 else "",
        "web": v.get("website") or "",
        "csfd": "",
        "ra": f"https://ra.co{v.get('contentUrl') or ''}",
    }


def scrape(start: str, end: str, cinemas: dict, music_venues: list, known) -> dict:
    """Vrací {"cinemas", "films", "screenings", "stats"} ve formátu program.json.

    `cinemas`, `music_venues` a `known` (Known instance z koncerty.py) slouží k deduplikaci.
    """
    out = {"cinemas": {}, "films": {}, "screenings": [], "stats": {"ra": 0, "known": 0}}
    events = fetch(start, end)
    seen = set()
    for e in events:
        day, hhmm = _day_time(e.get("startTime"))
        if not day or not hhmm:
            continue
        v = e.get("venue") or {}
        vname = (v.get("name") or "").strip()
        if not vname:
            continue
        if known.has(vname, day, hhmm):
            out["stats"]["known"] += 1
            continue
        cin = next((c for c in music_venues if same_venue(c["name"], vname)), None)
        if not cin:
            cin = venue_record(v)
        eid = str(e["id"])
        if (cin["id"], eid, day, hhmm) in seen:
            continue
        seen.add((cin["id"], eid, day, hhmm))
        if cin["id"] not in cinemas:
            out["cinemas"].setdefault(cin["id"], cin)
            if cin not in music_venues:
                music_venues.append(cin)
        known.add(vname, day, hhmm)

        fid = f"ra-{eid}"
        artists = [a["name"] for a in (e.get("artists") or []) if a.get("name")]
        title = (e.get("title") or "").strip()
        if fid not in out["films"]:
            flyer = e.get("flyerFront") or ""
            out["films"][fid] = {
                "id": fid,
                "title": title,
                "url": f"https://ra.co{e.get('contentUrl') or ''}",
                "originalTitle": "",
                "year": "",
                "duration": None,
                "genres": _genres(e.get("genres") or []),
                "countries": [],
                "directors": [],
                "actors": artists[:6],
                "rating": None,
                "ratingCount": None,
                "poster": flyer,
                "plot": "",
                "type": "event",
            }
        cost = (e.get("cost") or "").strip()
        if cost and re.match(r"^\d+$", cost):
            cost = f"{cost} Kč"
        out["screenings"].append({
            "cinema": cin["id"],
            "film": fid,
            "date": day,
            "time": hhmm,
            "lang": "",
            "is3d": False,
            "hall": "",
            "ticket": f"https://ra.co{e.get('contentUrl') or ''}",
            "color": "",
            "price": cost,
            "src": "ra",
        })
        out["stats"]["ra"] += 1
    out["screenings"].sort(key=lambda x: (x["date"], x["time"]))
    return out
