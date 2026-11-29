"""Kulturní program z jlbjlt.net (Praha) – server-rendered WP, potřebuje Playwright (firewall blokuje requests)."""

import re
import unicodedata
from datetime import date, timedelta

# Punctum bere sources/koncerty.py z jejich API, kde se pozná projekce od koncertu
SKIP_VENUES = {"Alfred ve dvoře", "Klub Letka", "Městská knihovna", "Punctum"}

EVENT_TYPES = {
    "koncert", "divadlo", "výstava", "přednáška", "performance", "workshop",
    "instalace", "festival", "party", "akce", "vernisáž", "projekce", "čtení",
    "diskuze", "tanec", "site-specific", "procházka", "komentovaná prohlídka",
}
# typ akce určuje sekci webu: místo se zakládá zvlášť pro každý druh (sekce se v UI bere z kind místa)
#   stage -> Divadlo, club -> Kino, music -> Koncerty (UI ji ukazuje jen v sekci koncerty, jinde nikdy)
# ostatní typy (výstavy pokrývá artmap, přednášky, workshopy, procházky...) vynecháváme
KIND_OF = {
    "divadlo": "stage", "performance": "stage", "tanec": "stage", "site-specific": "stage", "čtení": "stage",
    "projekce": "club",
    "koncert": "music", "party": "music",
}
ID_PREFIX = {"stage": "jlbjlt-", "club": "jlbjlt-film-", "music": "jlbjlt-hudba-"}
# přesunuté a zrušené akce jlbjlt nechává v seznamu s upraveným názvem vedle nového termínu
CANCELLED = re.compile(r"^\W*(přesunuto|zrušeno|odloženo)\b", re.I)


def _slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:80] or "x"


def _parse_date(text: str, today: date):
    text = re.sub(r"\s+", " ", text.strip().lower())
    if text in ("dnes", "do dnes"):
        return today
    if text == "zítra":
        return today + timedelta(days=1)
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


EXTRACT_JS = """() => {
    const list = document.querySelector('.list');
    if (!list) return [];
    const children = Array.from(list.children);
    let currentDate = '';
    const events = [];
    for (const el of children) {
        if (el.classList.contains('date_heading')) {
            currentDate = el.textContent.trim().replace(/\\s+/g, ' ');
            continue;
        }
        if (!el.classList.contains('erow')) continue;
        const link = el.querySelector('a[href*="/event/"]');
        if (!link) continue;
        const hh = link.querySelectorAll('h2, h3, h4, h5');
        const time = link.textContent.match(/(\\d{1,2}:\\d{2})/);
        const img = link.querySelector('img');
        events.push({
            date: currentDate,
            time: time ? time[1] : '',
            title: (hh[0] || {}).textContent?.trim().replace(/\\s+/g, ' ') || '',
            placeInfo: (hh[1] || {}).textContent?.trim().replace(/\\s+/g, ' ') || '',
            url: link.href,
            img: img ? img.src : null
        });
    }
    return events;
}"""


def _parse_place(raw: str):
    parts = [p.strip() for p in raw.split(",")]
    parts = [p for p in parts if p]
    if len(parts) < 2:
        return None, "", ""
    last = parts[-1].strip().lower()
    if last not in EVENT_TYPES:
        return None, "", ""
    event_type = parts[-1].strip()
    venue = parts[0]
    city = parts[-2].strip() if len(parts) >= 3 else ""
    return venue, city, event_type


async def scrape(page, start: str, end: str) -> dict:
    cinemas, films, screenings = {}, {}, []
    today = date.today()

    try:
        await page.goto("https://jlbjlt.net/#mesto_praha", wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_selector(".list .erow", state="attached", timeout=20000)
    except Exception as e:  # noqa: BLE001
        print(f"  jlbjlt: stránka nedostupná ({e})")
        return {"cinemas": cinemas, "films": films, "screenings": screenings}

    raw = await page.evaluate(EXTRACT_JS)
    skipped = {}

    for ev in raw:
        time_str = ev.get("time", "")
        if not time_str:
            continue

        d = _parse_date(ev["date"], today)
        if d is None:
            continue
        iso = d.isoformat()
        if not (start <= iso <= end):
            continue

        venue, city, event_type = _parse_place(ev["placeInfo"])
        if not venue or venue in SKIP_VENUES:
            continue
        if CANCELLED.search(ev["title"]):
            continue
        kind = KIND_OF.get(event_type.lower())
        if kind is None:
            skipped[event_type.lower()] = skipped.get(event_type.lower(), 0) + 1
            continue

        slug = _slugify(venue)
        cid = ID_PREFIX[kind] + slug
        if cid not in cinemas:
            cinemas[cid] = {
                "id": cid,
                "slug": slug if kind == "stage" else cid,
                "name": venue,
                "kind": kind,
                "address": city,
                "maps": "",
                "web": "",
                "csfd": "",
            }

        fid = "jlbjlt-" + _slugify(ev["title"])
        if fid not in films:
            poster = (ev.get("img") or "").replace("-150x150", "-480x360")
            films[fid] = {
                "id": fid,
                "title": ev["title"],
                "url": ev["url"],
                "originalTitle": "",
                "year": "",
                "duration": None,
                "genres": [event_type] if event_type else ["akce"],
                "countries": [],
                "directors": [],
                "actors": [],
                "rating": None,
                "ratingCount": None,
                "poster": poster,
                "plot": "",
                "type": "event",
            }

        screenings.append({
            "cinema": cid,
            "film": fid,
            "date": iso,
            "time": time_str.zfill(5),
            "lang": "",
            "is3d": False,
            "hall": "",
            "ticket": "",
            "color": "",
        })

    screenings.sort(key=lambda s: (s["date"], s["time"]))
    if skipped:
        print(f"  jlbjlt: vynecháno podle typu {dict(sorted(skipped.items()))}")
    return {"cinemas": cinemas, "films": films, "screenings": screenings}


if __name__ == "__main__":
    import asyncio
    from playwright.async_api import async_playwright

    async def _test():
        t = date.today()
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            ctx = await browser.new_context()
            page = await ctx.new_page()
            res = await scrape(page, t.isoformat(), (t + timedelta(days=14)).isoformat())
            await browser.close()
        print(f"jlbjlt.net: {len(res['cinemas'])} míst, {len(res['films'])} akcí, {len(res['screenings'])} termínů")
        for c in res["cinemas"].values():
            print(f"  {c['name']}")
        for s in res["screenings"][:10]:
            f = res["films"][s["film"]]
            print(f"  {s['date']} {s['time']} {f['title']} @ {res['cinemas'][s['cinema']]['name']} [{res['cinemas'][s['cinema']]['kind']}, {f['genres'][0]}]")

    asyncio.run(_test())
