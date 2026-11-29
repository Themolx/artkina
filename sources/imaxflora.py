"""IMAX v Cinema City Flora jako samostatné místo (JSON API cinemacity.cz).

Multiplexy bereme jen z ČSFD a v UI jsou ve výchozím stavu vypnuté. IMAX ve Floře je výjimka:
`scrape` stáhne IMAX projekce z API Cinema City (program tam bývá i několik týdnů dopředu)
a `merge` je spojí s daty z ČSFD tak, aby žádná projekce nebyla dvakrát.
"""

import re
import time
import unicodedata
from datetime import date, timedelta

import requests

API = "https://www.cinemacity.cz/cz/data-api-service/v1/quickbook/10101"
CC_CINEMA = "1052"  # Praha Flora, OC FLORA
CSFD_SLUG = "cinema-city-flora"
TICKET = "https://tickets.cinemacity.cz/order/{}?lang=cs"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PAUSE = 1.0  # s mezi requesty, jeden request na den programu
TIME_TOLERANCE = 10  # min, párování s ČSFD podle filmu a času
ID = "imax-flora"
CINEMA = {
    "id": ID, "slug": ID, "name": "IMAX Flora", "kind": "local",
    "address": "OC Flora, Vinohradská 151, Praha 3",
    "maps": "https://www.google.com/maps/search/?api=1&query=Cinema+City+Flora+IMAX+Vinohradsk%C3%A1+151+Praha",
    "web": "https://www.cinemacity.cz/cinemas/flora", "csfd": "",
}


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"\b(imax|2d|3d|4dx)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def mins(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def get(session: requests.Session, path: str) -> dict:
    r = session.get(f"{API}/{path}", params={"attr": "", "lang": "cs_CZ"}, timeout=30)
    r.raise_for_status()
    return r.json().get("body") or {}


def is_imax(e: dict) -> bool:
    return "imax" in e.get("attributeIds", []) or "imax" in (e.get("auditorium") or "").lower()


def lang_of(e: dict) -> str:
    attrs, langs = e.get("attributeIds", []), e.get("languages") or {}
    if "dubbed" in attrs or langs.get("dubbed"):
        return "D"
    if "subbed" in attrs or langs.get("subtitles"):
        return "T"
    return ""


def scrape(start: str, end: str) -> dict:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept": "application/json", "Accept-Language": "cs"})
    days = [d for d in get(s, f"dates/in-cinema/{CC_CINEMA}/until/{end}").get("dates", []) if start <= d <= end]
    films, screenings = {}, []
    for day in days:
        time.sleep(PAUSE)
        try:
            body = get(s, f"film-events/in-cinema/{CC_CINEMA}/at-date/{day}")
        except Exception as e:  # noqa: BLE001
            print(f"  imaxflora: {day} přeskočen ({e})")
            continue
        by_id = {f["id"]: f for f in body.get("films", [])}
        for e in body.get("events", []):
            f = by_id.get(e.get("filmId"))
            if not f or not is_imax(e):
                continue
            fid = "imaxflora-" + f["id"]
            films.setdefault(fid, {
                "id": fid, "title": f.get("name", "").strip(), "url": f.get("link", ""), "originalTitle": "",
                "year": f.get("releaseYear", "") or "", "duration": f.get("length") or None, "genres": [],
                "countries": [], "directors": [], "actors": [], "rating": None, "ratingCount": None,
                "poster": f.get("posterLink", ""), "plot": "",
            })
            screenings.append({
                "cinema": ID, "film": fid, "date": e["businessDay"], "time": e["eventDateTime"][11:16],
                "lang": lang_of(e), "is3d": "3d" in e.get("attributeIds", []), "hall": "IMAX",
                "ticket": TICKET.format(e["id"]), "color": "", "soldOut": bool(e.get("soldOut")),
                "availability": round(e["availabilityRatio"], 3) if e.get("availabilityRatio") is not None else None,
                "src": "imaxflora", "ccEvent": e["id"],
            })
    screenings.sort(key=lambda x: (x["date"], x["time"]))
    return {"cinema": CINEMA, "films": films, "screenings": screenings}


def merge(res, cinemas: dict, screenings: list, titles: dict) -> dict:
    """Spojí IMAX z Cinema City s ČSFD (in place) a vrátí filmy, které zůstaly pod vlastním ID.

    Pravidlo: projekce ČSFD ve Floře je IMAX, když má sál IMAX, nebo odkaz na stejnou objednávku
    jako IMAX projekce z Cinema City, nebo stejný film (podle názvu) ve stejný den ±10 min.
    Taková projekce se přesune z `cinema-city-flora` na `imax-flora` a doplní se z Cinema City.
    Spárovaná projekce z Cinema City se zahodí, nespárované se přidají. Filmy, které ČSFD zná,
    dostanou ČSFD ID, takže mají hodnocení a plakát a v UI nejsou dvakrát.
    `res` může být None (API nedostupné): pak se přesunou aspoň projekce, které ČSFD značí jako IMAX.
    """
    flora = {cid for cid, c in cinemas.items() if c.get("slug") == CSFD_SLUG}
    cc = list(res["screenings"]) if res else []
    cc_films = dict(res["films"]) if res else {}
    by_event = {s["ccEvent"]: s for s in cc}
    by_key = {}
    for s in cc:
        by_key.setdefault((norm(cc_films[s["film"]]["title"]), s["date"]), []).append(s)

    def order_id(url: str) -> str:
        m = re.search(r"/order/(\d+)", url or "")
        return m.group(1) if m else ""

    def match(s: dict):
        hit = by_event.get(order_id(s.get("ticket")))
        if hit:
            return hit
        cands = by_key.get((norm(titles.get(s["film"], ("",))[0]), s["date"]), [])
        near = [c for c in cands if abs(mins(c["time"]) - mins(s["time"])) <= TIME_TOLERANCE]
        return min(near, key=lambda c: abs(mins(c["time"]) - mins(s["time"]))) if near else None

    moved, used, to_csfd = 0, set(), {}
    for s in screenings:
        if s["cinema"] not in flora:
            continue
        hit = match(s)
        if hit is None and "imax" not in (s.get("hall") or "").lower():
            continue
        s["cinema"], s["hall"], s["src"] = ID, "IMAX", "imaxflora"
        if hit is not None and id(hit) not in used:
            used.add(id(hit))
            to_csfd[hit["film"]] = s["film"]
            s["ticket"] = s.get("ticket") or hit["ticket"]
            s["lang"] = s.get("lang") or hit["lang"]
            s["is3d"] = s.get("is3d") or hit["is3d"]
            s["soldOut"] = hit["soldOut"]
            if hit.get("availability") is not None:
                s["availability"] = hit["availability"]
            cc_title = cc_films[hit["film"]]["title"]
            if norm(cc_title) != norm(titles.get(s["film"], ("",))[0]) and not s.get("note"):
                s["note"] = cc_title  # např. maraton, který ČSFD vede pod prvním filmem
        moved += 1

    # zbylé filmy z Cinema City přemapovat na ČSFD ID podle názvu, kde to jde
    csfd_by_title = {norm(t): fid for fid, (t, _) in titles.items()}
    for fid, f in cc_films.items():
        if fid not in to_csfd and norm(f["title"]) in csfd_by_title:
            to_csfd[fid] = csfd_by_title[norm(f["title"])]
    color = {s["film"]: s["color"] for s in screenings if s.get("color")}

    added = 0
    for s in cc:
        if id(s) in used:
            continue
        s = {k: v for k, v in s.items() if k != "ccEvent"}
        cc_title = cc_films[s["film"]]["title"]
        s["film"] = to_csfd.get(s["film"], s["film"])
        if s["film"] in titles and norm(cc_title) != norm(titles[s["film"]][0]):
            s["note"] = cc_title
        s["color"] = color.get(s["film"], "")
        screenings.append(s)
        added += 1
    if moved or added:
        cinemas[ID] = CINEMA
    own = {fid: f for fid, f in cc_films.items() if fid not in to_csfd}
    return {"films": own, "moved": moved, "added": added, "dropped": len(used),
            "csfdFilms": len(set(to_csfd.values())), "ownFilms": len(own)}


if __name__ == "__main__":
    t = date.today()
    r = scrape(t.isoformat(), (t + timedelta(days=59)).isoformat())
    print(f"IMAX Flora: {len(r['films'])} filmů, {len(r['screenings'])} projekcí")
    for x in r["screenings"][:12]:
        print(x["date"], x["time"], r["films"][x["film"]]["title"], "|", x["lang"] or "-", "3D" if x["is3d"] else "", x["ticket"])
