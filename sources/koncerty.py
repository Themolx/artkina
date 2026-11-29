"""Artové koncerty: GoOut (kategorie concerts) přes filtr „artovosti“ a Punctum z vlastního JSON API.

Nebereme každý koncert v Praze, jen experimentální a soudobou hudbu, elektroniku, improvizaci a jazz mimo
mainstream. Filtr je pořadí pravidel ve `verdict()`, ladí se v seznamech míst a v regexech níž.
Pop, tribute bandy, revivaly, výroční koncerty, turistická klasika v kostelích a velké haly neprojdou.

Punctum nemá v API kategorie, typ akce se pozná z názvu a podtitulku: projekce jdou do Kina (místo kind club),
jóga, tančírny, přednášky a křty knih se vynechávají, zbytek jsou koncerty.
"""

import re
import time
from datetime import date, datetime, timedelta
from html import unescape
from zoneinfo import ZoneInfo

from sources import goout, ra
from sources.goout import loc, norm, same_venue, short

PRAGUE = ZoneInfo("Europe/Prague")
PUNCTUM_API = "https://punctum.cz/api/"
SAME_SLOT_MIN = 15

# --- filtr GoOut -------------------------------------------------------------------------------------------------
# art scény: projde všechno kromě čistého popu, rapu, rocku, metalu, folkloru, indie a alternativy
ART_VENUES = ["punctum", "meetfactory", "kampus hybernska", "kastan", "citarna unijazz", "bike jesus", "kasarna karlin",
              "dox", "vzlet", "archa", "divadlo x10", "studio hrdinu", "alfred ve dvore", "klub varsava",
              "galerie rudolfinum", "veletrzni palac", "cross club", "klubovna", "skautsky institut", "goethe institut",
              "rakouske kulturni forum", "studio martinek", "atelier pamet", "umeleckoprumyslove", "galerie lapidarium"]
# jazzové scény: jen jazz bez swingu, blues, funku a popu
JAZZ_VENUES = ["jazz dock", "divadlo dobeska", "palac akropolis", "kampus hybernska", "kastan"]
# kluby se smíšeným programem: jen elektronika nebo experiment
CLUBS = ["cafe v lese", "palac akropolis", "cargo gallery", "fuchs2", "futurum", "rock cafe", "roxy", "jazz dock",
         "chapeau rouge", "klub 007"]
# nikdy: velké haly, turistické koncerty v kostelích a palácích
BAD_VENUES = ["o2 arena", "o2 universum", "forum karlin", "sportovni hala", "velky sal lucerna", "sasazu", "royal theatre",
              "zrcadlova kaple", "kostel sv mikulase", "kostel sv jilji", "nejsvetejsiho salvatora", "kostel sv frantiska",
              "spanelska synagoga", "lobkowiczky palac", "reduta", "u stare pani", "art restaurant manes", "bastion",
              "barokni refektar", "na marjance", "divadlo hybernia", "nova spirala", "lucerna music bar"]
BLACKLIST = re.compile(
    r"tribute|revival|experience|pocta\b|the best of|very best|\bhity\b|hits\b|pecky|abba|beatles|queen|sinatra|"
    r"michael jackson|depeche|joy division|in concert|symphony of|muzikál|musical|classic spectacular|vivaldi|"
    r"four seasons|česká mše vánoční|koled|christmas concert|filharmoniště|karaoke|silvestr|jubilejní|superstar|"
    r"dixie|swing|revue|christmas|jazz to dance|gospel|tančírn|taneční večer|pro děti|dětem|benefiční koncert|vánoční koncert|předvánoční koncert", re.I)
ANNIVERSARY = re.compile(r"\b\d+ let\b|\d+\. narozeniny", re.I)
# soudobá hudba, improvizace a zvukové umění v názvu: projde kdekoli kromě černé listiny
CONTEMPORARY = re.compile(
    r"soudob|současn|contemporary|premiér|nov[áé] hudb|new music|kagel|john cage|feldman|reich|philip glass|pärt|"
    r"ligeti|xenakis|stockhausen|nono\b|scelsi|kurtág|haas\b|\bagon\b|ostravská banda|orchestr berg|opera diversa|"
    r"prague modern|hudební dialogy|klang systematiek|mařatka|coltrane|improvi|drone|sound art|zvukov|audiovizu|"
    r"\bav live\b|elektroakust|modulár|live coding", re.I)
MAINSTREAM = {"pop", "rap", "hip_hop", "trap", "r_n_b", "metal", "punk", "rock", "country", "reggae", "show", "folklore",
              "chanson", "gospel", "swing", "blues", "soul", "latin_american", "hardcore", "dance", "party_oldies",
              "indie", "concert_alternative", "folk"}
ART_TAGS = {"experimental", "electronic", "jazz", "jazz_blues_swing", "trip_hop", "psychedelic"}
NOT_MUSIC = {"in_city_literature", "play_slam_poetry", "play_stand_up_comedy", "drama", "for_children",
             "for_children_fun_experience", "under_age_3"}
OPEN_VENUES = {"cultural_centre", "gallery", "museum"}

GENRES = {"experimental": "experiment", "electronic": "elektronika", "jazz": "jazz", "jazz_blues_swing": "jazz",
          "trip_hop": "trip hop", "psychedelic": "psychedelie", "classical": "soudobá hudba", "folk": "folk",
          "concert_alternative": "alternativa", "indie": "indie", "festivals_music": "festival"}
TEXT_GENRES = [(re.compile(r"improvi", re.I), "improvizace"), (re.compile(r"drone", re.I), "drone"),
               (re.compile(r"noise|hluk", re.I), "noise"), (re.compile(r"elektron|electronic|synth|modulár", re.I), "elektronika"),
               (re.compile(r"\bjazz", re.I), "jazz"), (re.compile(r"audiovi|\bav\b", re.I), "audiovizuál"),
               (re.compile(r"soudob|contemporary|composer|skladatel", re.I), "soudobá hudba"),
               (re.compile(r"festival", re.I), "festival")]


def _has(name: str, venues: list) -> str:
    n = f" {norm(name)} "
    return next((v for v in venues if f" {norm(v)} " in n), "")


def verdict(title: str, venue: str, tags: list, venue_category: str) -> tuple:
    """(projde, důvod) pro jeden koncert z GoOut. Pořadí pravidel je důležité."""
    t = set(tags)
    party = {x for x in t if x.startswith("party_")}
    if _has(venue, BAD_VENUES):
        return False, "velká hala nebo turistický koncert"
    if t & NOT_MUSIC:
        return False, "není koncert nebo je pro děti"
    if BLACKLIST.search(title):
        return False, f"černá listina: {BLACKLIST.search(title).group(0)}"
    if ANNIVERSARY.search(title) and "experimental" not in t:
        return False, "výroční koncert"
    if party and venue_category not in OPEN_VENUES and "experimental" not in t:
        return False, "klubová párty"
    if "experimental" in t:
        return True, "experiment"
    if CONTEMPORARY.search(title):
        return True, f"soudobá hudba: {CONTEMPORARY.search(title).group(0)}"
    if _has(venue, JAZZ_VENUES) and t & {"jazz", "jazz_blues_swing"} and not t & (MAINSTREAM - {"concert_alternative"}):
        return True, "jazz"
    art = t & ART_TAGS and "pop" not in t
    if _has(venue, ART_VENUES):
        if not t:
            return True, "art scéna"
        if art:
            return True, "art scéna + " + "/".join(sorted(t & ART_TAGS))
        return False, "art scéna, ale " + "/".join(sorted(t))
    if _has(venue, CLUBS) and t & {"electronic"} and "pop" not in t and not party:
        return True, "elektronika v klubu"
    if "electronic" in t and "pop" not in t and not party and venue_category in OPEN_VENUES:
        return True, "elektronika v kulturním centru"
    return False, "mimo výběr"


def genres_of(tags: list, text: str) -> list:
    g = [GENRES[x] for x in tags if x in GENRES and not (x == "classical" and not CONTEMPORARY.search(text))]
    g += [label for rx, label in TEXT_GENRES if rx.search(text)]
    return list(dict.fromkeys(g))[:3] or ["koncert"]


# --- Punctum -----------------------------------------------------------------------------------------------------
PUNCTUM_VENUE = {"slug": "punctum", "name": "Punctum", "address": "Krásova 27, Praha 3",
                 "maps": "https://www.google.com/maps/search/?api=1&query=Punctum+Kr%C3%A1sova+27+Praha",
                 "web": "https://punctum.cz/", "csfd": "", "lat": 50.0838, "lng": 14.4489}
PUNCTUM_FILM = re.compile(r"\bfilm\b|16 ?mm|film club|projekce|screening|\bkino\b|\(\d{4}\)", re.I)
PUNCTUM_SKIP = re.compile(r"yoga|jóga|tančírn|dancero|nájemnic|komunitn|workshop|dílna|křest knihy|přednáš|diskus|"
                          r"debat|autorské čtení|reading|^\W*(přesunuto|zrušeno|odloženo)\b", re.I)


def _get(url: str):
    r = goout.session.get(url, timeout=20)
    r.raise_for_status()
    return r.json()


def _local(ts: str):
    if not ts:
        return "", ""
    d = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(PRAGUE)
    return d.date().isoformat(), d.strftime("%H:%M")


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html or ""))).strip()


def punctum(start: str, end: str) -> dict:
    out = {"cinemas": {}, "films": {}, "screenings": [], "stats": {"music": 0, "film": 0, "skipped": 0}}
    url, events = PUNCTUM_API + "space/", []
    for _ in range(10):
        d = _get(url)
        events += d.get("data") or []
        url = d.get("next")
        if not url:
            break
        time.sleep(0.3)
    for e in events:
        day, hhmm = _local(e.get("date"))
        if not (start <= day <= end):
            continue
        head = f"{e.get('title') or ''} {e.get('subtitle') or ''}"
        if PUNCTUM_SKIP.search(head):
            out["stats"]["skipped"] += 1
            continue
        try:
            det = _get(f"{PUNCTUM_API}event/{e['slug']}/").get("data") or {}
            time.sleep(0.2)
        except Exception:  # noqa: BLE001
            det = {}
        desc = _text(det.get("description"))
        is_film = bool(PUNCTUM_FILM.search(head))
        kind = "club" if is_film else "music"
        cid = "punctum-film" if is_film else "punctum"
        out["cinemas"].setdefault(cid, {"id": cid, "kind": kind, **PUNCTUM_VENUE,
                                        "slug": "punctum-film" if is_film else "punctum"})
        fid = f"punctum-{e['slug']}"
        img = next((i.get("url") for i in det.get("images") or [] if i.get("url")), "")
        year = re.search(r"\((\d{4})\)", e.get("title") or "")
        title = re.sub(r"\s*\(\d{4}\)\s*$", "", e.get("title") or "").strip() if is_film else (e.get("title") or "").strip()
        out["films"][fid] = {
            "id": fid, "title": title, "url": f"https://punctum.cz/event/{e['slug']}", "originalTitle": "",
            "year": year.group(1) if year else "", "duration": None,
            "genres": ["film"] if is_film else genres_of([], f"{head} {desc}"),
            "countries": [], "directors": [], "actors": [], "rating": None, "ratingCount": None,
            "poster": f"https://punctum.cz{img}" if img.startswith("/") else img, "plot": short(desc),
            **({} if is_film else {"type": "event"}),
        }
        entry = (det.get("entry") or "").strip()
        out["screenings"].append({
            "cinema": cid, "film": fid, "date": day, "time": hhmm, "lang": "", "is3d": False,
            "hall": (e.get("subtitle") or "").strip()[:60], "ticket": f"https://punctum.cz/event/{e['slug']}", "color": "",
            "price": re.sub(r"\s*CZK", " Kč", entry)[:40], "src": "punctum",
        })
        out["stats"]["film" if is_film else "music"] += 1
    return out


# --- skládání ----------------------------------------------------------------------------------------------------
def _minutes(t: str) -> int:
    h, m = (t or "0:0").split(":")[:2]
    return int(h) * 60 + int(m)


class Known:
    """Termíny, které už v datech jsou: stejné místo (podle názvu) a čas ±15 min se nepřidává podruhé."""

    def __init__(self, cinemas: dict, screenings: list):
        self.by_day = {}
        for s in screenings:
            c = cinemas.get(s["cinema"])
            if c:
                self.by_day.setdefault(s["date"], []).append((c["name"], _minutes(s["time"])))

    def has(self, venue: str, day: str, hhmm: str) -> bool:
        m = _minutes(hhmm)
        return any(abs(m - x) <= SAME_SLOT_MIN and same_venue(n, venue) for n, x in self.by_day.get(day, []))

    def add(self, venue: str, day: str, hhmm: str):
        self.by_day.setdefault(day, []).append((venue, _minutes(hhmm)))


def program(start: str, end: str, cinemas: dict, screenings: list) -> dict:
    """Koncerty v data/program.json schématu. Místa mají kind music (sekce Koncerty), projekce z Punctum kind club.

    `cinemas` a `screenings` jsou to, co už scrape.py má: slouží k deduplikaci a k napojení na známá hudební místa.
    Vrací {"cinemas", "films", "screenings", "stats"}.
    """
    out = {"cinemas": {}, "films": {}, "screenings": [],
           "stats": {"goout": 0, "punctum": 0, "punctumFilm": 0, "ra": 0, "known": 0, "rejected": 0, "reasons": {}}}
    known = Known(cinemas, screenings)

    try:
        pu = punctum(start, end)
        for s in pu["screenings"]:
            name = pu["cinemas"][s["cinema"]]["name"]
            if known.has(name, s["date"], s["time"]):
                out["stats"]["known"] += 1
                continue
            known.add(name, s["date"], s["time"])
            out["screenings"].append(s)
            out["films"][s["film"]] = pu["films"][s["film"]]
            out["cinemas"].setdefault(s["cinema"], pu["cinemas"][s["cinema"]])
        out["stats"]["punctum"], out["stats"]["punctumFilm"] = pu["stats"]["music"], pu["stats"]["film"]
    except Exception as e:  # noqa: BLE001
        print(f"  koncerty: Punctum nedostupné ({e})")

    try:
        rows = goout.fetch("concerts", start, end)
    except Exception as e:  # noqa: BLE001
        print(f"  koncerty: GoOut nedostupné ({e})")
        rows = []
    music_venues = [c for c in list(cinemas.values()) + list(out["cinemas"].values()) if c["kind"] == "music"]
    seen = set()
    for r in rows:
        s, e, v = r["s"], r["e"], r["v"]
        a, ea, va = s.get("attributes") or {}, e.get("attributes") or {}, v.get("attributes") or {}
        day, hhmm = goout.day_time(a.get("startAt"))
        end_day, _ = goout.day_time(a.get("endAt"))
        if (not day or not (start <= day <= end) or not a.get("hasTime") or goout.NOT_A_PLACE.search(loc(v, "name"))
                or (end_day and end_day > (date.fromisoformat(day) + timedelta(days=1)).isoformat())):
            continue  # abonmá, festivalové pasy a celodenní položky
        title, vname, tags = loc(e, "name"), loc(v, "name"), ea.get("tags") or []
        ok, why = verdict(title, vname, tags, va.get("mainCategory"))
        if not ok:
            out["stats"]["rejected"] += 1
            key = why.split(":")[0].split(",")[0]
            out["stats"]["reasons"][key] = out["stats"]["reasons"].get(key, 0) + 1
            continue
        if known.has(vname, day, hhmm):
            out["stats"]["known"] += 1
            continue
        cin = next((c for c in music_venues if same_venue(c["name"], vname)), None) or goout.venue_record(v, "music", "goout-music")
        if (cin["id"], e["id"], day, hhmm) in seen:
            continue
        seen.add((cin["id"], e["id"], day, hhmm))
        if cin["id"] not in cinemas:
            out["cinemas"].setdefault(cin["id"], cin)
            if cin not in music_venues:
                music_venues.append(cin)
        known.add(vname, day, hhmm)
        fid = f"goout-{e['id']}"
        if fid not in out["films"]:
            out["films"][fid] = {
                "id": fid, "title": title, "url": e.get("url") or "", "originalTitle": "", "year": "", "duration": None,
                "genres": genres_of(tags, title), "countries": [], "directors": [],
                "actors": list(dict.fromkeys(r["performers"] + (ea.get("minorPerformers") or [])))[:6],
                "rating": None, "ratingCount": None, "poster": r["image"], "plot": short(loc(e, "description")),
                "type": "event",
            }
        sl = (s.get("locales") or {}).get("cs") or {}
        out["screenings"].append({
            "cinema": cin["id"], "film": fid, "date": day, "time": hhmm, "lang": "", "is3d": False,
            "hall": (sl.get("stage") or "").strip(),
            "ticket": a.get("externalTicketsUrl") or sl.get("siteUrl") or e.get("url") or "", "color": "",
            "price": goout.price_of(a), "soldOut": (a.get("ticketingState") or "") == "sold_out", "src": "goout",
            **({"cats": ["festivaly"]} if "festivals_music" in tags else {}),
        })
        out["stats"]["goout"] += 1
    # Resident Advisor: elektronika a experiment z ra.co
    try:
        rares = ra.scrape(start, end, cinemas, music_venues, known)
        for s in rares["screenings"]:
            out["screenings"].append(s)
            out["films"][s["film"]] = rares["films"][s["film"]]
            out["cinemas"].setdefault(s["cinema"], rares["cinemas"].get(s["cinema"]) or cinemas.get(s["cinema"]))
        out["stats"]["ra"] = rares["stats"]["ra"]
        out["stats"]["known"] += rares["stats"]["known"]
    except Exception as e:  # noqa: BLE001
        print(f"  koncerty: RA nedostupné ({e})")

    out["screenings"].sort(key=lambda x: (x["date"], x["time"]))
    return out


if __name__ == "__main__":
    t0 = time.time()
    today = date.today()
    res = program(today.isoformat(), (today + timedelta(days=6)).isoformat(), {}, [])
    print(f"koncerty: {res['stats']} ({time.time() - t0:.0f} s)")
    for s in res["screenings"]:
        f, c = res["films"][s["film"]], res["cinemas"][s["cinema"]]
        print(" ", s["date"], s["time"], "|", f["title"][:60], "|", c["name"], f"[{c['kind']}]", "|", ", ".join(f["genres"]))
