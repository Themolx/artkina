"""Doplnění projekcí z veřejných dat kinokinokino.cz (ceny, přímé odkazy, ENG, kategorie, chybějící projekce)."""

import re
import unicodedata

import requests

URL = "https://www.kinokinokino.cz/data/praha/data.json"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

LOCATIONS = {
    "Světozor": "kino-svetozor", "Bio Oko": "bio-oko", "Aero": "kino-aero", "Kino Pilotů": "kino-pilotu",
    "Lucerna": "kino-lucerna", "Kino Lucerna": "kino-lucerna", "Kino Atlas": "kino-atlas", "Edison": "edison-filmhub",
    "Přítomnost": "pritomnost-boutique-cinema", "Kino Přítomnost": "pritomnost-boutique-cinema", "Kino MAT": "kino-mat",
    "Evald": "komorni-kino-evald", "Dlabačov": "dlabacov", "Kino Dlabačov": "dlabacov", "Modřanský biograf": "modransky-biograf",
    "Kino 35": "kino-35", "Ponrepo": "kino-ponrepo", "Kino Ponrepo": "kino-ponrepo", "Kino Kavalírka": "kino-kavalirka",
    "Městská knihovna": "mestska-knihovna", "Kino Radotín": "kino-radotin", "Kino Svépomoc": "kino-svepomoc",
}
# venues with a dedicated scraper of ours: only enrich, never add (kinokinokino may keep cancelled shows or branches)
ENRICH_ONLY = {"mestska-knihovna", "kino-svepomoc"}
TIME_TOLERANCE = 15


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = re.sub(r"\b(predpremiera|premiera|projekce|vecer)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def mins(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def fetch() -> list:
    try:
        r = requests.get(URL, headers={"User-Agent": UA}, timeout=30)
        r.raise_for_status()
        data = r.json()
        return data if isinstance(data, list) else []
    except Exception as e:  # noqa: BLE001
        print(f"  kinokinokino: data nedostupná ({e})")
        return []


def enrich_screening(s: dict, k: dict) -> None:
    if k.get("price") and not s.get("price"):
        s["price"] = k["price"].strip()
    if k.get("link") and not s.get("ticket"):
        s["ticket"] = k["link"]
    eng = k.get("english_friendly")
    if eng in ("true", "likely") and not s.get("eng"):
        s["eng"] = True if eng == "true" else "likely"
    cats = [c for c in (k.get("categories") or "").split("|") if c]
    if cats:
        s["cats"] = sorted(set(s.get("cats", [])) | set(cats))
    if k.get("location2") and not s.get("hall"):
        s["hall"] = k["location2"]


def merge(records: list, cinemas: dict, films: dict, screenings: list, start: str, end: str):
    """Enrich matching screenings in place, append missing ones. Returns (new_csfd_titles, own_films, stats)."""
    slug2id = {c["slug"]: cid for cid, c in cinemas.items()}
    by_day = {}
    for s in screenings:
        by_day.setdefault((s["cinema"], s["date"]), []).append(s)

    def title_of(fid):
        f = films.get(fid)
        return norm(f["title"]) if f else ""

    new_csfd, own_films = {}, {}
    stats = {"enriched": 0, "added": 0, "skipped": 0, "unknown_venue": set()}
    for k in records:
        try:
            d, m, y = k["program_day"].split("-")
            date = f"{y}-{m}-{d}"
            time = k["show_time"][:5].zfill(5)
        except (KeyError, ValueError):
            stats["skipped"] += 1
            continue
        if not (start <= date <= end):
            continue
        slug = LOCATIONS.get(k.get("location", ""))
        cid = slug2id.get(slug)
        if not cid:
            stats["unknown_venue"].add(k.get("location", "?"))
            continue
        md = k.get("movieDetails") or {}
        fid = str(md.get("id") or "")
        name = norm(k.get("movie_name", ""))
        day = by_day.get((cid, date), [])

        same_film = [s for s in day if (fid and s["film"] == fid) or (name and title_of(s["film"]) == name)]
        near = [s for s in same_film if abs(mins(s["time"]) - mins(time)) <= TIME_TOLERANCE]
        exact_slot = [s for s in day if s["time"] == time]
        if near:
            for s in near[:1]:
                enrich_screening(s, k)
            stats["enriched"] += 1
            continue
        if exact_slot:
            # a pásmo listed as one named programme, or our own scraper's film with a different id
            for s in exact_slot:
                enrich_screening(s, k)
                if len(exact_slot) > 1 and k.get("movie_name"):
                    s["program"] = k["movie_name"].strip()
            stats["enriched"] += 1
            continue
        if slug in ENRICH_ONLY:
            stats["skipped"] += 1
            continue

        if fid:
            if fid not in films:
                new_csfd[fid] = (k.get("movie_name") or md.get("title") or "?", md.get("url") or f"https://www.csfd.cz/film/{fid}/prehled/")
        else:
            fid = "kkk-" + (re.sub(r"\s+", "-", name)[:60] or k.get("projection_id", "x"))
            if fid not in own_films:
                cats = [c for c in (k.get("categories") or "").split("|") if c]
                own_films[fid] = {
                    "id": fid, "title": k.get("movie_name", "").strip(), "url": k.get("link", ""), "originalTitle": "",
                    "year": str(k.get("production_year") or ""), "duration": None, "genres": [], "countries": [],
                    "directors": [], "actors": [], "rating": None, "ratingCount": None, "poster": "", "plot": "",
                    **({"type": "event"} if "divadlo-v-kine" in cats else {}),
                }
        s = {"cinema": cid, "film": fid, "date": date, "time": time, "lang": "", "is3d": False, "hall": "",
             "ticket": "", "color": "", "src": "kinokinokino"}
        enrich_screening(s, k)
        screenings.append(s)
        by_day.setdefault((cid, date), []).append(s)
        stats["added"] += 1
    return new_csfd, own_films, stats
