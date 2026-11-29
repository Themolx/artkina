"""Divadla, projekce mimo kina a výstavy z GoOut (goout.net) přes jejich interní JSON API.

Endpoint /services/entities/v1/schedules volá web goout.net sám, odpovídá bez přihlášení.
Není to veřejné API, takže se může kdykoli změnit: všechno tu selhává potichu do prázdna.
"""

import math
import re
import time
import unicodedata
from datetime import date, timedelta

import requests

API = "https://goout.net/services/entities/v1/schedules"
PRAHA_CITY_ID = 101748113
PAGE = 500
MAX_PAGES = 20
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

PLAY_GENRES = {
    "drama": "činohra", "play_drama": "činohra", "comedy": "komedie", "play_performance": "performance",
    "play_puppets": "loutky", "play_new_circus": "nový cirkus", "play_alternative": "alternativa",
    "play_dance": "tanec", "play_physical": "fyzické divadlo", "play_black": "černé divadlo",
    "play_improvisation": "improvizace", "play_cabaret": "kabaret", "play_scenic_reading": "scénické čtení",
    "stand_up_comedy": "stand-up", "interactive_theatre": "interaktivní", "fairy_tale": "pohádka",
    "play_musical": "muzikál", "play_opera": "opera", "play_ballet": "balet",
}
EXHIBITION_TAGS = {
    "exhibitions_paintings": "malba", "exhibitions_contemporary": "současné umění", "exhibitions_installations": "instalace",
    "exhibitions_photography": "fotografie", "exhibitions_graphics": "grafika", "exhibitions_performance": "performance",
    "exhibitions_new_media": "nová média", "exhibitions_design": "design", "drawings": "kresba",
    "architecture": "architektura", "exhibitions_history": "historie", "exhibitions_classic": "klasické umění",
    "exhibition_objects": "objekty", "exhibitions_sculpture": "socha",
}
ONE_DAY_HINT = re.compile(r"komentovan|komentovka|prohlídk|workshop|dílna|přednášk|vernis|křest|performance|setkání|s kurátor|s umělc|zblízka|klub přátel|lates|očima kurátor|na hodinku|\bdjs?\b", re.I)
DROP = re.compile(r"^vstup(enka)?\b|^členství|^voucher|se všemi výstavami|vstupné", re.I)
SAME_GALLERY_M = 120
EXHIBITION_VENUES = {"gallery", "museum", "cultural_centre", "library", "sight", "castle"}
NOT_A_PLACE = re.compile(r"různá místa|online", re.I)
MAX_REPEATS = 8

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "cs"})


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def slugify(t: str) -> str:
    return norm(t).replace(" ", "-")[:60] or "x"


VENUE_NOISE = {"kino", "bio", "komorni", "divadlo", "praha", "the", "klub", "boutique", "cinema", "filmhub"}


def venue_key(name: str) -> frozenset:
    return frozenset(w for w in norm(name).split() if w not in VENUE_NOISE) or frozenset(norm(name).split())


def same_venue(a: str, b: str) -> bool:
    ka, kb = venue_key(a), venue_key(b)
    return bool(ka and kb) and (ka <= kb or kb <= ka)


def iso(d: str, end_of_day: bool = False) -> str:
    return f"{d}T{'23:59:59' if end_of_day else '00:00:00'}+01:00"


def fetch(category: str, start: str, end: str) -> list:
    """All schedules of one category overlapping [start, end], with their event, venue, images and performers."""
    rows, scroll = [], None
    for _ in range(MAX_PAGES):
        params = [("languages[]", "cs"), ("cityIds[]", PRAHA_CITY_ID), ("categories[]", category),
                  ("include", "events,venues,images,performers"), ("limit", PAGE),
                  ("after", iso(start)), ("before", iso(end, True))]
        if scroll:
            params.append(("scrollId", scroll))
        r = session.get(API, params=params, timeout=30)
        r.raise_for_status()
        d = r.json()
        inc = d.get("included") or {}
        events = {e["id"]: e for e in inc.get("events") or []}
        venues = {v["id"]: v for v in inc.get("venues") or []}
        images = {i["id"]: i for i in inc.get("images") or []}
        performers = {p["id"]: p for p in inc.get("performers") or []}
        for s in d.get("schedules") or []:
            rel = s.get("relationships") or {}
            e = events.get((rel.get("event") or {}).get("id"))
            v = venues.get((rel.get("venue") or {}).get("id"))
            if not e or not v:
                continue
            erel = e.get("relationships") or {}
            img = next((images[i["id"]] for i in erel.get("images") or [] if i["id"] in images), None)
            perf = [performers[p["id"]] for p in erel.get("performers") or [] if p["id"] in performers]
            rows.append({"s": s, "e": e, "v": v, "image": ((img or {}).get("attributes") or {}).get("url", ""),
                         "performers": [loc(p, "name") for p in perf if loc(p, "name")]})
        scroll = (d.get("meta") or {}).get("nextScrollId")
        if not d.get("schedules") or not scroll:
            break
        time.sleep(0.5)
    return rows


def loc(entity: dict, key: str) -> str:
    locales = entity.get("locales") or {}
    val = (locales.get("cs") or {}).get(key) or next((l.get(key) for l in locales.values() if l.get(key)), "")
    return (val or "").strip()


def short(text: str, limit: int = 600) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def venue_record(v: dict, kind: str, prefix: str = "goout") -> dict:
    a = v.get("attributes") or {}
    name = loc(v, "name")
    lat, lng = a.get("latitude"), a.get("longitude")
    street = ", ".join(x for x in [a.get("address"), a.get("city")] if x)
    return {
        "id": f"{prefix}-{v['id']}",
        "slug": f"{prefix}-{slugify(name)}",
        "name": name,
        "kind": kind,
        "address": street,
        "maps": f"https://www.google.com/maps/search/?api=1&query={lat},{lng}" if lat and lng else "",
        "web": a.get("sourceUrl") or "",
        "csfd": "",
        "goout": v.get("url") or "",
        "lat": lat,
        "lng": lng,
    }


def day_time(ts: str):
    m = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})", ts or "")
    return (m.group(1), m.group(2)) if m else ("", "")


def price_of(a: dict) -> str:
    p = (a.get("pricing") or "").strip()
    if not p or p in ("0", "0–0"):
        return "zdarma" if p else ""
    cur = (a.get("currency") or "CZK").upper()
    return f"{p} {'Kč' if cur == 'CZK' else cur}"


def csfd_id(url: str) -> str:
    m = re.search(r"csfd\.cz/film/(\d+)", url or "")
    return m.group(1) if m else ""


def program(start: str, end: str, cinemas: dict) -> dict:
    """Divadlo (category play) and film screenings outside cinemas, in data/program.json schema.

    Returns {"cinemas", "films", "screenings", "csfd": {fid: (title, url)}, "stats"}.
    """
    stage_names = [c["name"] for c in cinemas.values() if c["kind"] == "stage"]
    cinema_names = [c["name"] for c in cinemas.values() if c["kind"] != "stage"]
    out = {"cinemas": {}, "films": {}, "screenings": [], "csfd": {}, "stats": {"play": 0, "film": 0, "skipped": 0}}
    seen = set()

    for category in ("play", "film"):
        try:
            rows = fetch(category, start, end)
        except Exception as e:  # noqa: BLE001
            print(f"  goout: {category} nedostupné ({e})")
            continue
        for r in rows:
            s, e, v = r["s"], r["e"], r["v"]
            a, ea, va = s.get("attributes") or {}, e.get("attributes") or {}, v.get("attributes") or {}
            vname = loc(v, "name")
            d, t = day_time(a.get("startAt"))
            end_d, _ = day_time(a.get("endAt"))
            if not d or not (start <= d <= end) or not a.get("hasTime") or (end_d and end_d > (date.fromisoformat(d) + timedelta(days=1)).isoformat()):
                out["stats"]["skipped"] += 1  # festival passes, all-day items, out of range
                continue
            if category == "play":
                # our own scrapers already cover these; play at a cinema is a broadcast that ČSFD lists
                if va.get("mainCategory") == "cinema" or any(same_venue(vname, n) for n in stage_names + cinema_names):
                    out["stats"]["skipped"] += 1
                    continue
                cin = venue_record(v, "stage")
            else:
                if va.get("mainCategory") == "cinema" or any(same_venue(vname, n) for n in cinema_names):
                    out["stats"]["skipped"] += 1
                    continue
                cin = venue_record(v, "club", "goout-film")
            key = (cin["id"], e["id"], d, t)
            if key in seen:
                continue
            seen.add(key)
            out["cinemas"].setdefault(cin["id"], cin)

            title = loc(e, "name")
            meta = ea.get("filmMeta") or {}
            fid = csfd_id(meta.get("csfd")) if category == "film" else ""
            if fid:
                out["csfd"].setdefault(fid, (title, meta["csfd"]))
            else:
                fid = f"goout-{e['id']}"
                if fid not in out["films"]:
                    tags = ea.get("tags") or []
                    if category == "play":
                        genres = list(dict.fromkeys(PLAY_GENRES[g] for g in tags if g in PLAY_GENRES)) or ["divadlo"]
                        if "for_children" in (ea.get("categories") or []):
                            genres.append("pro děti")
                    else:
                        genres = ["film"]
                    out["films"][fid] = {
                        "id": fid, "title": title, "url": e.get("url") or "", "originalTitle": meta.get("originalName") or "",
                        "year": str(meta.get("released") or ""), "duration": int(meta["length"]) if str(meta.get("length") or "").isdigit() else None,
                        "genres": genres[:3], "countries": [], "directors": r["performers"][:4] if category == "play" else [x for x in [meta.get("director")] if x],
                        "actors": (ea.get("minorPerformers") or [])[:5], "rating": None, "ratingCount": None,
                        "poster": r["image"], "plot": short(loc(e, "description")),
                        **({"type": "event"} if category == "play" else {}),
                    }
            sl = s.get("locales") or {}
            state = a.get("ticketingState") or ""
            out["screenings"].append({
                "cinema": cin["id"], "film": fid, "date": d, "time": t, "lang": "", "is3d": False,
                "hall": ((sl.get("cs") or {}).get("stage") or "").strip(),
                "ticket": a.get("externalTicketsUrl") or (sl.get("cs") or {}).get("siteUrl") or e.get("url") or "",
                "color": "", "price": price_of(a), "soldOut": state == "sold_out", "src": "goout",
                **({"cats": ["deti-rodina"]} if "for_children" in (ea.get("categories") or []) else {}),
            })
            out["stats"][category] += 1
    out["screenings"].sort(key=lambda x: (x["date"], x["time"]))
    return out


def distance_m(a: dict, b: dict) -> float:
    if not all(isinstance(x.get(k), (int, float)) for x in (a, b) for k in ("lat", "lng")):
        return math.inf
    dy = (a["lat"] - b["lat"]) * 111_320
    dx = (a["lng"] - b["lng"]) * 111_320 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)


def words(t: str) -> set:
    return {w for w in norm(t).split() if len(w) >= 3}


def title_match(a: str, b: str, same_place: bool = False) -> bool:
    """Same exhibition under a reordered or extended title ("X: Y" vs "Y – X", "Y and Z" vs "Y, Z")."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    wa, wb = words(a), words(b)
    small = min(len(wa), len(wb))
    if not small:
        return False
    overlap = len(wa & wb) / small
    return overlap >= 0.6 and small >= 2 if same_place else overlap >= 0.8 and small >= 3


def exhibitions(start: str, end: str, galleries: dict, exhibitions_list: list) -> dict:
    """Merge GoOut exhibitions into artmap's galleries/exhibitions in place.

    Multi-day exhibitions artmap doesn't have are added; one-day events (komentované prohlídky,
    vernisáže, workshopy) are attached to the matching exhibition or dropped.
    """
    stats = {"added": 0, "known": 0, "events": 0, "permanent": 0, "dropped": 0}
    # a fallback run may carry our own items from last time: start clean
    exhibitions_list[:] = [x for x in exhibitions_list if not x["id"].startswith("goout-")]
    for gid in [g for g in galleries if g.startswith("goout-")]:
        del galleries[gid]
    try:
        rows = fetch("exhibitions", start, end)
    except Exception as e:  # noqa: BLE001
        print(f"  goout: výstavy nedostupné ({e})")
        return stats

    # time-slotted exhibitions come as hundreds of schedules: fold them per (event, venue)
    items = {}
    for r in rows:
        a = r["s"].get("attributes") or {}
        s_d, s_t = day_time(a.get("startAt"))
        e_d, _ = day_time(a.get("endAt"))
        if not s_d:
            continue
        va = r["v"].get("attributes") or {}
        if (va.get("mainCategory") not in EXHIBITION_VENUES or not str(va.get("city") or "").startswith("Praha")
                or NOT_A_PLACE.search(loc(r["v"], "name"))):
            continue
        k = (r["e"]["id"], r["v"]["id"])
        it = items.setdefault(k, {**r, "start": s_d, "end": e_d or s_d, "time": s_t if a.get("hasTime") else "",
                                   "permanent": bool(a.get("isPermanent")), "slots": 0, "tickets": a.get("externalTicketsUrl") or "",
                                   "price": price_of(a), "dates": []})
        it["start"], it["end"] = min(it["start"], s_d), max(it["end"], e_d or s_d)
        it["slots"] += 1
        it["dates"].append((s_d, s_t if a.get("hasTime") else ""))

    def gallery_for(v: dict) -> dict:
        g = venue_record(v, "gallery")
        near = min(galleries.values(), key=lambda x: distance_m(x, g), default=None)
        if near and (distance_m(near, g) <= SAME_GALLERY_M or same_venue(near["name"], g["name"])):
            return near
        city = (v.get("attributes") or {}).get("city") or ""
        district = re.search(r"Praha\s*\d+", city)
        rec = {k: g[k] for k in ("id", "slug", "name", "address", "maps", "web", "lat", "lng")}
        rec["district"] = district.group(0) if district else city
        galleries.setdefault(rec["id"], rec)
        return galleries[rec["id"]]

    one_day = []
    for it in items.values():
        title = loc(it["e"], "name")
        if it["permanent"] or it["start"] <= "2016-01-01" or it["end"] >= "2035-01-01":
            stats["permanent"] += 1
            continue
        if DROP.search(title):
            stats["dropped"] += 1
            continue
        if ONE_DAY_HINT.search(title) or (it["start"] == it["end"] and it["slots"] == 1):
            one_day.append((it, title))
            continue
        g = gallery_for(it["v"])
        match = next((x for x in exhibitions_list if x["gallery"] == g["id"] and title_match(x["title"], title, True)), None) \
            or next((x for x in exhibitions_list if title_match(x["title"], title)), None)
        if match:
            stats["known"] += 1
            if not match.get("image") and it["image"]:
                match["image"] = it["image"]
            if not match.get("tickets") and it["tickets"]:
                match["tickets"] = it["tickets"]
            continue
        ea = it["e"].get("attributes") or {}
        curator = (ea.get("exhibitionMeta") or {}).get("curator")
        exhibitions_list.append({
            "id": f"goout-{it['e']['id']}",
            "title": title,
            "gallery": g["id"],
            "organiser": "",
            "start": it["start"],
            "end": it["end"],
            "artists": list(dict.fromkeys(it["performers"] + (ea.get("minorPerformers") or [])))[:12],
            "curators": [curator] if curator else [],
            "url": it["e"].get("url") or "",
            "image": it["image"],
            "text": short(loc(it["e"], "description")),
            "tags": list(dict.fromkeys(EXHIBITION_TAGS[t] for t in ea.get("tags") or [] if t in EXHIBITION_TAGS)),
            "opening": None,
            "events": [],
            "forKids": "for_children" in (ea.get("categories") or []),
            "fee": it["price"],
            "tickets": it["tickets"],
            "src": "goout",
        })
        stats["added"] += 1

    for it, title in one_day:
        g = gallery_for(it["v"])
        here = [x for x in exhibitions_list if x["gallery"] == g["id"]]
        # "Komentovaná prohlídka: Proti proudu…" → the exhibition whose title it mentions
        n = norm(title)
        target = next((x for x in here if len(norm(x["title"])) >= 6 and norm(x["title"]) in n), None) \
            or next((x for x in here if len(words(x["title"])) >= 2 and words(x["title"]) <= words(title)), None)
        if not target:
            stats["dropped"] += 1
            continue
        if re.search(r"vernis", title, re.I):
            if not target.get("opening"):
                target["opening"] = {"date": it["start"], "time": it["time"]}
                stats["events"] += 1
            continue
        for d, t in sorted(set(it["dates"]))[:MAX_REPEATS]:
            ev = {"date": d, "time": t, "title": title}
            if start <= d <= end and ev not in target["events"]:
                target["events"].append(ev)
                stats["events"] += 1
        target["events"].sort(key=lambda x: (x["date"], x["time"]))

    exhibitions_list.sort(key=lambda x: (x["start"] or "0000", x["title"]))
    return stats


if __name__ == "__main__":
    t0 = time.time()
    today = date.today()
    wk = (today + timedelta(days=6)).isoformat()
    res = program(today.isoformat(), wk, {})
    print(f"GoOut: {res['stats']}, {len(res['cinemas'])} míst, {len(res['csfd'])} filmů s ČSFD ({time.time() - t0:.0f} s)")
    for s in res["screenings"][:10]:
        f = res["films"].get(s["film"]) or {"title": res["csfd"].get(s["film"], ("?",))[0]}
        print(" ", s["date"], s["time"], "|", f["title"], "|", res["cinemas"][s["cinema"]]["name"], "|", s["price"] or "-")
    gal, ex = {}, []
    st = exhibitions(today.isoformat(), (today + timedelta(days=30)).isoformat(), gal, ex)
    print(f"výstavy: {st}, {len(ex)} výstav v {len(gal)} galeriích")
    for x in ex[:8]:
        print(" ", x["start"], "až", x["end"], "|", x["title"], "|", gal[x["gallery"]]["name"], "|", ", ".join(x["tags"][:3]))
