"""Program Klubu Letka (klubletka.cz, Wix Events) ve schématu data/program.json."""

import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

BASE = "https://www.klubletka.cz"
PROGRAM = BASE + "/program"
DETAIL = BASE + "/event-details/"
EVENTS_APP = "140603ad-af8d-84a5-2c80-a0f60cb47351"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CINEMA = {
    "id": "letka",
    "slug": "klub-letka",
    "name": "Klub Letka",
    "kind": "stage",
    "address": "Letohradská 44, Praha 7",
    "maps": "https://www.google.com/maps/search/?api=1&query=Klub+Letka+Letohradsk%C3%A1+44+Praha+7",
    "web": BASE,
    "csfd": "",
}

GENRES = [
    (r"koncert", "koncert"),
    (r"\bfilm|projekce|promítání", "film"),
    (r"přednášk|beseda|debat", "přednáška"),
    (r"\bparty\b|\bdj\b|večírek", "party"),
    (r"výstav|vernisáž", "výstava"),
    (r"workshop|dílna|dílničk", "workshop"),
    (r"\bbalet|tanec|taneční", "tanec"),
    (r"loutk|inscenac|představení|pohádk|divadl", "divadlo"),
]
KIDS = re.compile(r"pro děti|od \d+(,\d+)? (let|měsíc)|\b\d+\+", re.I)
PRICE = re.compile(r"(vstupné [^.]{1,40}|vstup zdarma)", re.I)
CREDITS = re.compile(r"^\s*(?:Režie|Koncept a režie|Koncept|Autor(?:ka|ky)?)\s*:\s*(.+)", re.I)
STAFF = re.compile(r"^\s*(?:Režie|Koncept[^:]{0,12}|Autor\w*|Tvůrčí tým|Tým|Připravili|Hrají|Účinkují|Hudba|Scénografie|Dramaturgie|Výprava|Loutky|Světla|Produkce|Choreografie|Foto\w*|Podpořil\w*|Partne\w*)\s*:", re.I)
DURATION = re.compile(r"(\d+)\s*min", re.I)

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "cs"})


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


def warmup(url: str) -> dict:
    r = session.get(url, timeout=20)
    r.raise_for_status()
    m = re.search(r'<script type="application/json" id="wix-warmup-data">(.*?)</script>', r.text, re.S)
    if not m:
        raise ValueError("chybí wix-warmup-data")
    return json.loads(m.group(1))["appsWarmupData"][EVENTS_APP]


def list_events() -> list:
    app = warmup(PROGRAM)
    for key, widget in app.items():
        if key.startswith("widget") and isinstance(widget, dict) and "events" in widget:
            events = widget["events"]
            if events.get("hasMore"):
                print("  letka: program má další stránky, beru jen první")
            return events.get("events", [])
    raise ValueError("widget s událostmi nenalezen")


def rich_text(node: dict) -> str:
    if "textData" in node:
        return node["textData"].get("text", "")
    return "".join(rich_text(c) for c in node.get("nodes", []))


def links(node: dict):
    td = node.get("textData") or {}
    for d in td.get("decorations", []):
        url = ((d.get("linkData") or {}).get("link") or {}).get("url")
        if d.get("type") == "LINK" and url:
            yield clean(td.get("text", "")), url
    for c in node.get("nodes", []):
        yield from links(c)


def detail(slug: str) -> dict:
    ev = warmup(DETAIL + slug)["EventsPageInitialState"]["event"]["event"]
    out = {"plot": "", "credits": [], "ticket": "", "duration": None, "langNote": ""}
    paras = []
    for n in (ev.get("longDescription") or {}).get("nodes", []):
        for text, url in links(n):
            if not out["ticket"] and (re.search(r"vstupenk|lístk|tickets?", text, re.I) or re.search(r"goout|ticket", url)):
                out["ticket"] = url
        for line in rich_text(n).split("\n"):
            t = clean(line)
            if not t or re.fullmatch(r"vstupenky|lístky|tickets?", t, re.I):
                continue
            m = CREDITS.match(t)
            if m:
                out["credits"] += [x.strip() for x in re.split(r",| a ", m.group(1)) if x.strip()]
            if STAFF.match(t):
                continue
            if "|" in t and DURATION.search(t) and len(t) < 80:
                out["duration"] = int(DURATION.search(t).group(1))
                out["langNote"] = clean(" ".join(p for p in t.split("|") if not DURATION.search(p)))
                continue
            paras.append(t)
    if not (ev.get("longDescription") or {}).get("nodes") and ev.get("about"):
        paras = [clean(re.sub(r"<[^>]+>", " ", ev["about"]))]
    out["plot"] = " ".join(paras)
    return out


def poster(img: dict) -> str:
    if not img or not img.get("id"):
        return ""
    return f"https://static.wixstatic.com/media/{img['id']}/v1/fill/w_600,h_900,al_c,q_80,enc_auto/{img['id']}"


def local_start(ev: dict) -> datetime:
    cfg = ev["scheduling"]["config"]
    utc = datetime.fromisoformat(cfg["startDate"].replace("Z", "+00:00"))
    return utc.astimezone(ZoneInfo(cfg.get("timeZoneId") or "Europe/Prague"))


def genres_for(text: str) -> list:
    low = text.lower()
    g = [name for pat, name in GENRES if re.search(pat, low)][:1] or ["akce"]
    if KIDS.search(text):
        g.append("pro děti")
    return g


def trim(text: str, n: int = 600) -> str:
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"


def scrape(start: str, end: str) -> dict:
    films, screenings = {}, []
    try:
        events = list_events()
    except Exception as e:  # noqa: BLE001
        print(f"  letka: program nedostupný ({e})")
        return {"cinema": CINEMA, "films": films, "screenings": screenings}

    by_title = {}
    for ev in events:
        try:
            if ev.get("status") == 3 or ev["scheduling"]["config"].get("scheduleTbd"):
                continue
            dt = local_start(ev)
            if not (start <= dt.date().isoformat() <= end):
                continue
            title, _, author = clean(ev["title"]).partition("|")
            title, author = clean(title), clean(author)
            key = title.lower()
            if key not in by_title:
                base = re.sub(r"-\d+$", "", ev["slug"])
                by_title[key] = "letka-" + base
                desc = clean(ev.get("description", ""))
                extra = {"plot": "", "credits": [], "ticket": "", "duration": None, "langNote": ""}
                try:
                    extra = detail(ev["slug"])
                    time.sleep(0.3)
                except Exception as e:  # noqa: BLE001
                    print(f"  letka: detail {ev['slug']} selhal ({e})")
                directors = [author] if author else []
                for c in extra["credits"]:
                    if c not in directors:
                        directors.append(c)
                fid = by_title[key]
                films[fid] = {
                    "id": fid,
                    "title": title,
                    "url": DETAIL + ev["slug"],
                    "originalTitle": "",
                    "year": "",
                    "duration": extra["duration"],
                    "genres": genres_for(" ".join([title, desc, extra["plot"]])),
                    "countries": [],
                    "directors": directors[:4],
                    "actors": [],
                    "rating": None,
                    "ratingCount": None,
                    "poster": poster(ev.get("mainImage")),
                    "plot": trim(extra["plot"] if len(extra["plot"]) >= 80 else desc or extra["plot"]),
                    "langNote": extra["langNote"],
                    "type": "event",
                    "_ticket": extra["ticket"],
                }
            fid = by_title[key]
            price = PRICE.search(" ".join([ev.get("description", ""), films[fid]["plot"]]))
            screenings.append({
                "cinema": "letka",
                "film": fid,
                "date": dt.date().isoformat(),
                "time": dt.strftime("%H:%M"),
                "lang": "",
                "is3d": False,
                "hall": "",
                "ticket": films[fid]["_ticket"],
                "color": "",
                "soldOut": False,
                "note": clean(price.group(1)).lower() if price else "",
            })
        except Exception as e:  # noqa: BLE001
            print(f"  letka: přeskakuju událost {ev.get('slug', '?')} ({e})")

    for f in films.values():
        f.pop("_ticket", None)
    screenings.sort(key=lambda s: (s["date"], s["time"]))
    return {"cinema": CINEMA, "films": films, "screenings": screenings}


if __name__ == "__main__":
    t = date.today()
    res = scrape(t.isoformat(), (t + timedelta(days=7)).isoformat())
    print(f"Klub Letka: {len(res['films'])} akcí, {len(res['screenings'])} termínů")
    for s in res["screenings"][:10]:
        f = res["films"][s["film"]]
        print(s["date"], s["time"], f["title"], "|", ", ".join(f["directors"]), "|", ", ".join(f["genres"]), "|", s["note"] or "-", "|", "poster" if f["poster"] else "no poster")
