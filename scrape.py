#!/usr/bin/env python3
"""Program pražských kin z ČSFD (přes Anubis) -> data/program.js + data/program.json."""

import argparse
import asyncio
import json
import re
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

BASE = "https://www.csfd.cz"
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from sources import alfred, artmap, goout, idivadlo, jlbjlt, kinokinokino, koncerty, letka, mlp, narodni, svandovo, svepomoc  # noqa: E402
from sources import imaxflora  # noqa: E402
EXHIBITION_DAYS = 30
# ČSFD (multiplexy i artová kina) stahujeme jen na --period, vlastní zdroje a kinokinokino až na PROGRAM_DAYS dní
PROGRAM_DAYS = 60

EXTRA_SOURCES = [alfred, letka, mlp, svepomoc, narodni, svandovo]
FILL_FROM_CSFD = ("rating", "ratingCount", "genres", "countries", "year", "directors", "actors", "poster", "plot", "originalTitle", "duration")


def norm_title(t: str) -> str:
    return re.sub(r"[^\w]+", " ", t.lower()).strip()


def enrich_from_csfd(extra: dict, csfd: dict) -> int:
    by_title = {norm_title(f["title"]): f for f in csfd.values() if f.get("rating") is not None or f.get("poster")}
    n = 0
    for f in extra.values():
        if f.get("type") == "event":
            continue
        match = by_title.get(norm_title(f["title"]))
        if not match:
            continue
        for k in FILL_FROM_CSFD:
            if not f.get(k) and match.get(k):
                f[k] = match[k]
        f.setdefault("csfdUrl", match["url"])
        n += 1
    return n
DATA = ROOT / "data"
CACHE = ROOT / "cache" / "films.json"
LIVE_URL = "https://themolx.github.io/artkina/data/program.json"
MIN_CINEMA_RATIO = 0.7
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

MULTIPLEX = re.compile(r"cinestar|cinema-city|premiere-cinemas", re.I)
ART = {
    "bio-oko", "kino-aero", "kino-svetozor", "kino-ponrepo", "komorni-kino-evald",
    "kino-mat", "edison-filmhub", "kino-atlas", "kino-lucerna", "kino-pilotu",
    "pritomnost-boutique-cinema", "kino-kavalirka", "dlabacov", "kino-35",
    "bio-central",
}
FILM_V = 2


def live_cinema_count() -> int | None:
    """Počet kin s ČSFD odkazem v živých datech na webu. None, když nejdou stáhnout."""
    try:
        r = requests.get(LIVE_URL, timeout=15)
        r.raise_for_status()
        live = r.json()
        return sum(1 for c in live.get("cinemas", {}).values() if (c.get("csfd") or "").startswith("https://www.csfd.cz/kino/"))
    except Exception as e:  # noqa: BLE001
        print(f"  pojistka: živá data nejdou stáhnout ({e})")
        return None


def classify(slug: str) -> str:
    if MULTIPLEX.search(slug):
        return "multiplex"
    return "art" if slug in ART else "local"


def parse_date(text: str) -> str:
    d, m, y = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text).groups()
    return f"{y}-{int(m):02d}-{int(d):02d}"


def film_id(href: str) -> str:
    return re.search(r"/film/(\d+)", href).group(1)


def parse_program(html: str):
    soup = BeautifulSoup(html, "html.parser")
    cinemas, screenings, titles = {}, [], {}

    for sec in soup.select("section.updated-box-cinema"):
        a = sec.select_one("header h2 a")
        if not a:
            continue
        m = re.search(r"/kino/\d+-[^/]+/(\d+)-([^/]+)/", a["href"])
        cid, slug = m.group(1), m.group(2)
        addr = sec.select_one("a.btn-web")
        logo = sec.select_one(".cinema-logo a")
        cinemas[cid] = {
            "id": cid,
            "slug": slug,
            "name": re.sub(r"^Praha\s*-\s*", "", a.get_text(strip=True)),
            "kind": classify(slug),
            "address": addr.get_text(" ", strip=True) if addr else "",
            "maps": addr["href"] if addr else "",
            "web": logo["href"] if logo else "",
            "csfd": BASE + a["href"],
        }

        date = None
        for el in sec.find_all(["div", "table"], recursive=True):
            classes = el.get("class") or []
            if "update-box-sub-header" in classes:
                date = parse_date(el.get_text(" ", strip=True))
            elif "cinema-table" in classes and date:
                for tr in el.select("tbody > tr"):
                    link = tr.select_one("a.film-title-name")
                    if not link:
                        continue
                    fid = film_id(link["href"])
                    titles[fid] = (link.get_text(strip=True), BASE + link["href"])
                    icon = tr.select_one("h3 i.icon")
                    color = next((c for c in (icon.get("class") or []) if c not in ("icon", "icon-rounded-square")), "") if icon else ""
                    halls = [s.get_text(strip=True) for s in tr.select("span.cinema-icon")]
                    lang = tr.select_one("td.td-title")
                    flags = [s.get("title", "") for s in lang.select("span")] if lang else []
                    fmt = "T" if "Titulky" in flags else "D" if "Dabing" in flags else ""
                    for td in tr.select("td.td-time"):
                        ticket = td.select_one("a")
                        for t in re.findall(r"\d{1,2}:\d{2}", td.get_text(" ")):
                            screenings.append({
                                "cinema": cid,
                                "film": fid,
                                "date": date,
                                "time": t.zfill(5),
                                "lang": fmt,
                                "is3d": "3D projekce" in flags,
                                "hall": halls[0] if halls else "",
                                "ticket": ticket["href"] if ticket else "",
                                "color": color,
                            })

    screenings.sort(key=lambda s: (s["date"], s["time"]))
    return cinemas, screenings, titles


def parse_film(html: str, fid: str, title: str, url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    ld = {}
    tag = soup.find("script", type="application/ld+json")
    if tag:
        try:
            ld = json.loads(tag.string)
        except (TypeError, json.JSONDecodeError):
            pass
    origin = soup.select_one(".film-info-content .origin")
    origin_parts = [p.strip() for p in origin.get_text("|", strip=True).split("|") if p.strip()] if origin else []
    countries = origin_parts[0].split(" / ") if origin_parts else []
    plot = soup.select_one(".plot-full p") or soup.select_one(".plot-preview p")
    plot_text = ""
    if plot:
        for em in plot.select("em"):
            em.decompose()
        plot_text = re.sub(r"\s+", " ", plot.get_text(" ", strip=True)).strip()
    dur = re.search(r"PT(\d+)M", ld.get("duration", "") or "")
    rating = (ld.get("aggregateRating") or {})
    names = {}
    for li in soup.select(".film-names li"):
        flag = li.select_one("img.flag")
        for extra in li.select("span, a"):
            extra.decompose()
        if flag:
            name = re.sub(r"\s+(více|méně)$", "", li.get_text(" ", strip=True))
            names.setdefault(flag.get("title", ""), name)
    orig = names.get(countries[0], "") if countries else ""
    if not orig:
        orig = next((n for c, n in names.items() if c not in ("Česko", "Slovensko")), "")
    return {
        "v": FILM_V,
        "id": fid,
        "title": title,
        "url": url,
        "originalTitle": orig,
        "year": str(ld.get("dateCreated", "") or ""),
        "duration": int(dur.group(1)) if dur else None,
        "genres": [g.get_text(strip=True) for g in soup.select(".film-info-content .genres a")],
        "countries": countries,
        "directors": [p["name"] for p in ld.get("director", []) if isinstance(p, dict)],
        "actors": [p["name"] for p in ld.get("actor", [])[:5] if isinstance(p, dict)],
        "rating": round(rating["ratingValue"]) if rating.get("ratingValue") is not None else None,
        "ratingCount": rating.get("ratingCount"),
        "poster": ld.get("image", ""),
        "plot": plot_text,
    }


async def open_page(ctx):
    page = await ctx.new_page()
    await page.route(re.compile(r".*\.(png|jpe?g|webp|gif|svg|woff2?|ttf|mp4)(\?.*)?$"), lambda r: r.abort())
    return page


PROGRAM_READY = "section.updated-box-cinema, #snippet--cinemas"
FILM_READY = ".film-info-content, script[type='application/ld+json']"


async def describe(page) -> str:
    try:
        text = re.sub(r"\s+", " ", await page.inner_text("body"))[:300]
        return f"title={await page.title()!r} body={text!r}"
    except Exception as e:  # noqa: BLE001
        return f"(nelze přečíst stránku: {e})"


async def fetch(page, url: str, ready: str) -> str:
    # Anubis challenge page has its own <h1>; wait for real content so the PoW can finish and redirect.
    for attempt in range(3):
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_selector(ready, state="attached", timeout=90000)
            # Po Anubis přesměrování se může stát, že DOM má první sekci, ale zbytek
            # dlouhé stránky se ještě stahuje. Počkáme, až dokument opustí stav "loading".
            await page.wait_for_function("document.readyState !== 'loading'", timeout=30000)
            return await page.content()
        except Exception as e:  # noqa: BLE001
            info = await describe(page)
            if attempt == 2:
                raise RuntimeError(f"{url}: {e}; {info}") from e
            print(f"  retry {url}: {type(e).__name__}; {info}")
            await asyncio.sleep(3 + attempt * 5)


async def main(period: str, everything: bool, concurrency: int, days: int):
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}

    # i-divadlo chce Crawl-delay 10 s, takže 30 dní trvá asi 5 minut: stahuje se ve vlákně souběžně s ČSFD
    idiv = {"rows": []}
    idiv_end = (date.today() + timedelta(days=min(days, idivadlo.DAYS) - 1)).isoformat()
    idiv_thread = threading.Thread(target=lambda: idiv.update(rows=idivadlo.fetch(date.today().isoformat(), idiv_end)), daemon=True)
    idiv_thread.start()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        ctx = await browser.new_context(user_agent=UA, locale="cs-CZ", viewport={"width": 1280, "height": 900})
        await ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>false})")

        page = await open_page(ctx)
        url = f"{BASE}/kino/1-praha/?period={period}"
        print(f"program: {url}")

        # Pojistka: porovnáme počet kin s živými daty a při velkém propadu zkusíme znovu
        live_count = live_cinema_count()
        html = await fetch(page, url, PROGRAM_READY)
        cinemas, screenings, titles = parse_program(html)
        cinema_names = sorted(c["name"] for c in cinemas.values())
        print(f"  {len(cinemas)} kin, {len(screenings)} projekcí, {len(titles)} filmů")
        print(f"  kina: {', '.join(cinema_names)}")
        if not screenings:
            raise SystemExit("ČSFD nevrátilo žádné projekce (Anubis nebo změna HTML), data nepřepisuju")
        if live_count is not None and len(cinemas) < live_count * MIN_CINEMA_RATIO:
            print(f"  pojistka: {len(cinemas)} kin < {live_count} * {MIN_CINEMA_RATIO:.0%} = {int(live_count * MIN_CINEMA_RATIO)}, zkouším znovu")
            await asyncio.sleep(5)
            html = await fetch(page, url, PROGRAM_READY)
            cinemas, screenings, titles = parse_program(html)
            cinema_names = sorted(c["name"] for c in cinemas.values())
            print(f"  retry: {len(cinemas)} kin, {len(screenings)} projekcí")
            print(f"  kina: {', '.join(cinema_names)}")
            if not screenings:
                raise SystemExit("ČSFD nevrátilo žádné projekce ani na druhý pokus, data nepřepisuju")
            if len(cinemas) < live_count * MIN_CINEMA_RATIO:
                raise SystemExit(f"ČSFD má jen {len(cinemas)} kin (web má {live_count}), neúplná data, nepřepisuju")

        start = date.today().isoformat()
        csfd_end = max(s["date"] for s in screenings)
        end = max(csfd_end, (date.today() + timedelta(days=days - 1)).isoformat())
        print(f"  okno: ČSFD do {csfd_end}, ostatní zdroje do {end}")
        extra_films = {}
        for src in EXTRA_SOURCES:
            try:
                res = src.scrape(start, end)
            except Exception as e:  # noqa: BLE001
                print(f"  ! {src.__name__}: {e}")
                continue
            venues = res.get("cinemas") or {res["cinema"]["id"]: res["cinema"]}
            cinemas.update(venues)
            extra_films.update(res["films"])
            screenings.extend(res["screenings"])
            label = res["cinema"]["name"] if "cinema" in res else f"{src.__name__} ({len(venues)} míst)"
            print(f"  {label}: {len(res['screenings'])} termínů")

        # IMAX ve Floře jako samostatné místo, i když jsou multiplexy vypnuté; ČSFD projekce se přesunou, ne zdvojí
        try:
            imax = imaxflora.scrape(start, end)
        except Exception as e:  # noqa: BLE001
            print(f"  ! imaxflora: {e}")
            imax = None
        ist = imaxflora.merge(imax, cinemas, screenings, titles)
        extra_films.update(ist["films"])
        print(f"  IMAX Flora: {ist['moved']} projekcí přesunuto z ČSFD ({ist['dropped']} spárováno), {ist['added']} přidáno z Cinema City")

        known = {fid: {"title": t} for fid, (t, _) in titles.items()} | extra_films
        new_csfd, kkk_films, st = kinokinokino.merge(kinokinokino.fetch(), cinemas, known, screenings, start, end)
        titles.update(new_csfd)
        extra_films.update(kkk_films)
        print(f"  kinokinokino: {st['enriched']} doplněno, {st['added']} přidáno ({len(new_csfd)} nových filmů z ČSFD)"
              + (f", neznámá místa: {sorted(st['unknown_venue'])}" if st["unknown_venue"] else ""))

        try:
            jpage = await open_page(ctx)
            jres = await jlbjlt.scrape(jpage, start, end)
            await jpage.close()
            cinemas.update(jres.get("cinemas", {}))
            extra_films.update(jres["films"])
            screenings.extend(jres["screenings"])
            print(f"  jlbjlt.net: {len(jres['cinemas'])} míst, {len(jres['screenings'])} termínů")
        except Exception as e:  # noqa: BLE001
            print(f"  ! jlbjlt: {e}")

        try:
            go = goout.program(start, end, cinemas)
            cinemas.update(go["cinemas"])
            extra_films.update(go["films"])
            screenings.extend(go["screenings"])
            for fid, t in go["csfd"].items():
                titles.setdefault(fid, t)
            print(f"  goout: {go['stats']['play']} divadelních a {go['stats']['film']} filmových termínů "
                  f"v {len(go['cinemas'])} místech ({go['stats']['skipped']} přeskočeno)")
        except Exception as e:  # noqa: BLE001
            print(f"  ! goout: {e}")

        # artové koncerty (GoOut přes filtr + Punctum), až po ostatních zdrojích kvůli deduplikaci podle místa a času
        try:
            kres = koncerty.program(start, end, cinemas, screenings)
            cinemas.update(kres["cinemas"])
            extra_films.update(kres["films"])
            screenings.extend(kres["screenings"])
            st = kres["stats"]
            print(f"  koncerty: {st['goout']} z GoOut, {st['punctum']} z Punctum (+{st['punctumFilm']} projekcí), "
                  f"{st['ra']} z RA, {st['known']} už v datech, {st['rejected']} neprošlo filtrem {st['reasons']}")
        except Exception as e:  # noqa: BLE001
            print(f"  ! koncerty: {e}")

        idiv_thread.join(timeout=idivadlo.TIME_LIMIT + 60)
        try:
            ires = idivadlo.merge(idiv["rows"], cinemas, screenings)
            cinemas.update(ires["cinemas"])
            extra_films.update(ires["films"])
            screenings.extend(ires["screenings"])
            st = ires["stats"]
            print(f"  i-divadlo: {len(idiv['rows'])} řádků do {idiv_end}, {st['added']} přidáno, {st['enriched']} doplněno, "
                  f"{st['venues']} nových míst, {st['skipped']} přeskočeno (vlastní moduly)")
        except Exception as e:  # noqa: BLE001
            print(f"  ! i-divadlo: {e}")

        wanted = {s["film"] for s in screenings if s["film"] in titles and (
                  everything or cinemas[s["cinema"]]["kind"] != "multiplex")}
        todo = [fid for fid in wanted if cache.get(fid, {}).get("v") != FILM_V]
        print(f"  detaily filmů: {len(wanted)} potřeba, {len(todo)} nových")

        queue = asyncio.Queue()
        for fid in todo:
            queue.put_nowait(fid)
        done = 0

        async def worker(pg):
            nonlocal done
            while not queue.empty():
                fid = queue.get_nowait()
                title, furl = titles[fid]
                try:
                    cache[fid] = parse_film(await fetch(pg, furl, FILM_READY), fid, title, furl)
                except Exception as e:  # noqa: BLE001
                    print(f"  ! {title}: {e}")
                done += 1
                if done % 10 == 0:
                    print(f"  {done}/{len(todo)}")
                    CACHE.parent.mkdir(exist_ok=True)
                    CACHE.write_text(json.dumps(cache, ensure_ascii=False))

        pages = [page] + [await open_page(ctx) for _ in range(max(0, concurrency - 1))]
        await asyncio.gather(*(worker(pg) for pg in pages))
        await browser.close()

    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False))

    films = {}
    for fid, (title, furl) in titles.items():
        films[fid] = cache.get(fid) or {"id": fid, "title": title, "url": furl}

    matched = enrich_from_csfd(extra_films, films)
    print(f"  vlastní zdroje: {matched} filmů doplněno z ČSFD podle názvu")
    films.update(extra_films)
    screenings.sort(key=lambda s: (s["date"], s["time"]))

    galleries, exhibitions = {}, []
    try:
        ex = artmap.scrape(date.today().isoformat(), (date.today() + timedelta(days=EXHIBITION_DAYS)).isoformat())
        galleries, exhibitions = ex["galleries"], ex["exhibitions"]
        print(f"  artmap: {len(exhibitions)} výstav v {len(galleries)} galeriích")
    except Exception as e:  # noqa: BLE001
        print(f"  ! artmap: {e}")
    if not exhibitions and (DATA / "program.json").exists():
        # keep the last known exhibitions rather than blanking the section on a transient failure
        prev = json.loads((DATA / "program.json").read_text())
        galleries, exhibitions = prev.get("galleries", {}), prev.get("exhibitions", [])
    try:
        gst = goout.exhibitions(date.today().isoformat(), (date.today() + timedelta(days=EXHIBITION_DAYS)).isoformat(),
                                galleries, exhibitions)
        print(f"  goout: {gst['added']} nových výstav, {gst['known']} už z artmap, {gst['events']} doprovodných akcí připojeno")
    except Exception as e:  # noqa: BLE001
        print(f"  ! goout výstavy: {e}")

    out = {
        "generated": datetime.now().isoformat(timespec="minutes"),
        "period": period,
        "csfdUntil": csfd_end,
        "until": end,
        "source": url,
        "cinemas": cinemas,
        "films": films,
        "screenings": screenings,
        "galleries": galleries,
        "exhibitions": exhibitions,
    }
    DATA.mkdir(exist_ok=True)
    payload = json.dumps(out, ensure_ascii=False)
    (DATA / "program.json").write_text(payload)
    (DATA / "program.js").write_text(f"window.PROGRAM = {payload};\n")
    print(f"hotovo -> {DATA / 'program.js'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", default="week", choices=["today", "tomorrow", "weekend", "week", "month", "all"])
    ap.add_argument("--all-films", action="store_true", help="stáhnout detaily i pro filmy jen v multiplexech")
    ap.add_argument("-j", "--concurrency", type=int, default=4)
    ap.add_argument("--days", type=int, default=PROGRAM_DAYS, help="kolik dní dopředu brát z vlastních zdrojů a kinokinokino")
    a = ap.parse_args()
    asyncio.run(main(a.period, a.all_films, a.concurrency, a.days))
