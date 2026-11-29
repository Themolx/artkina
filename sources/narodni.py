"""Program Národního divadla (narodni-divadlo.cz): Národní divadlo, Stavovské, Státní opera, Nová scéna."""

import re
from datetime import date, timedelta
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.narodni-divadlo.cz"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
SCENES = {
    "Národní divadlo": ("nd-historicka", "Národní 2, Praha 1"),
    "Stavovské divadlo": ("nd-stavovske", "Železná 11, Praha 1"),
    "Státní opera": ("nd-statni-opera", "Wilsonova 4, Praha 1"),
    "Nová scéna": ("nd-nova-scena", "Národní 4, Praha 1"),
}


def cls(prefix):
    return lambda c: bool(c) and any(x.startswith(prefix) for x in (c if isinstance(c, list) else c.split()))


def venue(name):
    slug, addr = SCENES.get(name, ("nd-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"), ""))
    return {"id": slug, "slug": slug, "name": name if name != "Národní divadlo" else "Národní divadlo (historická budova)",
            "kind": "stage", "address": addr,
            "maps": "https://www.google.com/maps/search/?api=1&query=" + requests.utils.quote(f"{name} {addr} Praha"),
            "web": BASE, "csfd": ""}


def scrape(start: str, end: str) -> dict:
    r = requests.get(BASE + "/cs/program", headers={"User-Agent": UA, "Accept-Language": "cs"}, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    cinemas, films, screenings = {}, {}, []
    for item in soup.find_all(class_=cls("ProgrammeRowItem__Inner")):
        try:
            when = item.find(attrs={"itemprop": "startDate"})
            m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", (when or {}).get("content", ""))
            if not m or not (start <= m.group(1) <= end):
                continue
            place = item.find(class_=cls("ProgrammeRowItem__Place"))
            name = item.find(attrs={"itemprop": "name"})
            link = item.find("a", href=True)
            if not (place and name and link):
                continue
            v = venue(place.get_text(strip=True))
            cinemas.setdefault(v["id"], v)
            href = urljoin(BASE, link["href"].split("?")[0])
            fid = "nd-" + href.rstrip("/").rsplit("/", 1)[-1]
            cat = item.find(class_=cls("ProgrammeRowItem__CategoryLabel"))
            tags = [t.get_text(strip=True) for t in item.find_all(class_=cls("Tag__Wrapper"))]
            state = item.find(class_=cls("ProgrammeRowItem__StateLabel"))
            state = state.get_text(strip=True) if state else ""
            films.setdefault(fid, {
                "id": fid, "title": name.get_text(strip=True), "url": href, "originalTitle": "", "year": "",
                "duration": None, "genres": [cat.get_text(strip=True).lower()] if cat else ["divadlo"], "countries": [],
                "directors": [], "actors": [], "rating": None, "ratingCount": None, "poster": "", "plot": "",
                "type": "event",
            })
            screenings.append({
                "cinema": v["id"], "film": fid, "date": m.group(1), "time": m.group(2), "lang": "", "is3d": False,
                "hall": "", "ticket": href + "#tickets", "color": "", "soldOut": "vyprodáno" in state.lower(),
                "note": " · ".join(t for t in tags if t.lower() != (cat.get_text(strip=True).lower() if cat else "")),
                **({"eng": True} if any("anglické titulky" in t.lower() for t in tags) else {}),
            })
        except Exception as e:  # noqa: BLE001
            print(f"  narodni: přeskakuju položku ({e})")
    screenings.sort(key=lambda s: (s["date"], s["time"]))
    return {"cinemas": cinemas, "films": films, "screenings": screenings}


if __name__ == "__main__":
    t = date.today()
    res = scrape(t.isoformat(), (t + timedelta(days=7)).isoformat())
    print(f"ND: {len(res['cinemas'])} scén, {len(res['films'])} titulů, {len(res['screenings'])} termínů")
    for s in res["screenings"][:8]:
        print(s["date"], s["time"], res["films"][s["film"]]["title"], "|", res["cinemas"][s["cinema"]]["name"], "|", s["note"] or "-")
