"""Programový kalendář i-divadlo.cz, pražský blok: divadla, která nemáme z GoOut ani z vlastních modulů.

Data i-divadla jsou pod CC BY-NC-ND 4.0 (Thaleia, z.s.), uvádíme je v patičce webu. robots.txt chce
Crawl-delay 10 s, proto bereme jen DAYS dní dopředu, mezi requesty čekáme DELAY a `fetch` se pouští
ve vlákně souběžně s ČSFD (viz scrape.py). Párování na už známá místa a termíny dělá `merge`.
"""

import re
import time
from datetime import date, timedelta

import requests
from bs4 import BeautifulSoup

from . import goout

BASE = "https://www.i-divadlo.cz"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
DAYS = 30
DELAY = 10            # robots.txt Crawl-delay
TIME_LIMIT = 8 * 60   # tvrdý strop, pak vrátíme, co máme
TIME_TOLERANCE = 15   # min, stejný termín jako z jiného zdroje
# divadla s vlastním modulem (narodni.py, svandovo.py): tam je zdrojem pravdy modul, ne i-divadlo
SKIP = {"narodni-divadlo", "svandovo-divadlo"}

SOLD_OUT = re.compile(r"vyprod|nedostupn", re.I)
CANCELLED = re.compile(r"zrušen|odložen", re.I)
ENGLISH = re.compile(r"anglick|english|surtit", re.I)
FAMILY = re.compile(r"pro děti|pro rodiny|rodinn", re.I)
SCHOOLS = re.compile(r"pro školy|pro zš|pro mš|zš a mš|školní", re.I)
NOISE = re.compile(r"^(náš tip!?|tip redaktora!?)$", re.I)


def day_url(d: date) -> str:
    return f"{BASE}/programovy-kalendar/?datum={d.day}.{d.month}.{d.year}"


def own_text(a) -> str:
    """Text odkazu bez vnořeného <small> (tam bývá scéna)."""
    return " ".join(t.strip() for t in a.find_all(string=True, recursive=False) if t.strip())


def parse_day(html: str, day: str) -> list:
    soup = BeautifulSoup(html, "html.parser")
    head = next((h for h in soup.find_all("h2") if h.get_text(strip=True) == "Praha"), None)
    if head is None:
        return []
    rows, n = [], head
    # pražský blok jsou tabulky mezi <h2>Praha</h2> a dalším <h2>, každá je tam i v mobilní kopii (desktop-none)
    while (n := n.find_next_sibling()) is not None and n.name != "h2":
        if n.name == "table" and "desktop-none" not in (n.get("class") or []):
            rows += n.select("tr.div_program_lichy, tr.div_program_sudy")

    out = []
    for tr in rows:
        tds = tr.find_all("td", recursive=False)
        if len(tds) < 3:
            continue
        a0 = tds[0].find("a", href=re.compile(r"^/divadlo/"))
        a1 = tds[1].find("a")
        tm = re.search(r"\b(\d{1,2}):(\d{2})\b", tds[2].get_text(" "))
        if not (a0 and a1 and tm):
            continue
        theatre = a0["href"].split("/")[2]
        hall_el = a0.find("small")
        hall = hall_el.get_text(strip=True).strip("[] ") if hall_el else ""
        guest = ""
        for sm in tds[0].find_all("small", recursive=False):
            txt = sm.get_text(" ", strip=True)
            if re.match(r"(hostuje|soubor)\s*:", txt, re.I):
                guest = re.sub(r"\s*:\s*", " ", txt, count=1)

        title = a1.get_text(" ", strip=True)
        href = a1["href"]
        internal = href.startswith("/divadlo/")
        prod = href.rstrip("-/").split("/")[-1] if internal and href.count("/") >= 3 else goout.slugify(title)
        tokens = [x.strip() for t in tds[1].stripped_strings for x in t.split(";")]
        tokens = [t for t in tokens if t and t != title and not NOISE.match(t)]
        flags = " ".join(tokens)
        if CANCELLED.search(flags) or ((SCHOOLS.search(flags) or SCHOOLS.search(title)) and not FAMILY.search(flags)):
            continue  # zrušené a čistě školní představení na veřejném webu nechceme
        ticket = next((a["href"] for td in tds[2:] for a in td.find_all("a", href=True) if "id_term=" in a["href"]), "")
        notes = [t for t in tokens if not (SOLD_OUT.search(t) or ENGLISH.search(t) or FAMILY.search(t) or SCHOOLS.search(t))]
        out.append({
            "date": day, "time": f"{int(tm.group(1)):02d}:{tm.group(2)}",
            "theatre": theatre, "theatreName": own_text(a0) or a0.get_text(" ", strip=True), "hall": hall,
            "title": title, "url": BASE + href if internal else href, "prod": prod or goout.slugify(title),
            "ticket": BASE + ticket if ticket.startswith("/") else ticket,
            "soldOut": bool(SOLD_OUT.search(flags)), "eng": bool(ENGLISH.search(flags)), "family": bool(FAMILY.search(flags)),
            "note": "; ".join(([guest] if guest else []) + notes),
        })
    return out


def fetch(start: str, end: str) -> list:
    """Projde kalendář den po dni (pomalé kvůli Crawl-delay, pouštět ve vlákně). Chyby dne jen vypíše."""
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "cs"})
    d, last = date.fromisoformat(start), date.fromisoformat(end)
    t0, rows, fails = time.monotonic(), [], 0
    while d <= last:
        if time.monotonic() - t0 > TIME_LIMIT:
            print(f"  i-divadlo: časový limit, končím u {d.isoformat()}")
            break
        try:
            r = s.get(day_url(d), timeout=30)
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", DELAY * 2))
                remaining = TIME_LIMIT - (time.monotonic() - t0)
                if wait < remaining:
                    print(f"  i-divadlo {d.isoformat()}: 429, čekám {wait} s")
                    time.sleep(wait)
                    r = s.get(day_url(d), timeout=30)
            r.raise_for_status()
            rows += parse_day(r.text, d.isoformat())
        except Exception as e:  # noqa: BLE001
            fails += 1
            print(f"  ! i-divadlo {d.isoformat()}: {e}")
            if fails >= 3 and not rows:
                break  # web nejede, nemá smysl čekat dalších pět minut
        d += timedelta(days=1)
        if d <= last:
            time.sleep(DELAY)
    return rows


def mins(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def merge(rows: list, cinemas: dict, screenings: list) -> dict:
    """Napojí řádky na známá divadla. Stejný termín (místo, den, ±15 min) jen doplní, jinak přidá nový.

    Vrací {"cinemas", "films", "screenings", "stats"} s novými záznamy; existující projekce upravuje na místě.
    """
    stages = [(cid, goout.venue_key(c["name"])) for cid, c in cinemas.items() if c["kind"] in ("stage", "club")]

    def venue(name: str):
        if not name:
            return None
        k = goout.venue_key(name)
        exact = [cid for cid, ck in stages if ck == k]
        # jinak jen když je známý název kratší (Divadlo Na zábradlí ⊆ ...), ne obráceně: Studio DVA není jeho Malá scéna
        return (exact or [cid for cid, ck in stages if ck and ck < k] or [None])[0]

    slots = {}
    for s in screenings:
        slots.setdefault((s["cinema"], s["date"]), []).append(s)

    out = {"cinemas": {}, "films": {}, "screenings": [], "stats": {"enriched": 0, "added": 0, "skipped": 0, "venues": 0}}
    seen = set()
    for r in rows:
        if r["theatre"] in SKIP:
            out["stats"]["skipped"] += 1
            continue
        hall = r["hall"]
        cid = venue(hall) or venue(r["theatreName"])
        if cid is None:
            # scéna s vlastním jménem divadla (Městská divadla pražská [Divadlo ABC]) je samostatné místo
            own = hall if re.match(r"(divadlo|studio|scéna)\b", hall, re.I) else ""
            name = own or r["theatreName"]
            cid = f"idivadlo-{goout.slugify(name)}"
            if own:
                hall = ""
            if cid not in cinemas and cid not in out["cinemas"]:
                out["cinemas"][cid] = {
                    "id": cid, "slug": cid, "name": name, "kind": "stage", "address": "",
                    "maps": "https://www.google.com/maps/search/?api=1&query=" + requests.utils.quote(f"{name} Praha"),
                    "web": f"{BASE}/divadlo/{r['theatre']}", "csfd": "",
                }
                stages.append((cid, goout.venue_key(name)))
                out["stats"]["venues"] += 1
        else:
            same = [s for s in slots.get((cid, r["date"]), []) if abs(mins(s["time"]) - mins(r["time"])) <= TIME_TOLERANCE]
            if same:
                for s in same:
                    if r["soldOut"] and not s.get("soldOut"):
                        s["soldOut"] = True
                    if r["eng"] and not s.get("eng"):
                        s["eng"] = True
                    if r["ticket"] and not s.get("ticket"):
                        s["ticket"] = r["ticket"]
                out["stats"]["enriched"] += 1
                continue

        key = (cid, r["date"], r["time"], r["prod"])
        if key in seen:
            continue
        seen.add(key)
        fid = f"idivadlo-{r['theatre']}-{r['prod']}"
        out["films"].setdefault(fid, {
            "id": fid, "title": r["title"], "url": r["url"], "originalTitle": "", "year": "", "duration": None,
            "genres": ["divadlo"] + (["pro děti"] if r["family"] else []), "countries": [], "directors": [], "actors": [],
            "rating": None, "ratingCount": None, "poster": "", "plot": "", "type": "event",
        })
        s = {"cinema": cid, "film": fid, "date": r["date"], "time": r["time"], "lang": "", "is3d": False,
             "hall": hall, "ticket": r["ticket"] or r["url"], "color": "", "soldOut": r["soldOut"], "src": "idivadlo"}
        if r["eng"]:
            s["eng"] = True
        if r["family"]:
            s["cats"] = ["deti-rodina"]
        if r["note"]:
            s["note"] = r["note"]
        out["screenings"].append(s)
        slots.setdefault((cid, r["date"]), []).append(s)
        out["stats"]["added"] += 1
    return out
