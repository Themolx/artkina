"""Program divadla Alfred ve dvoře (alfredvedvore.cz) ve schématu data/program.json."""

import re
import time
from datetime import date, timedelta
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.alfredvedvore.cz"
PROGRAM = BASE + "/cs/program/"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CINEMA = {
    "id": "alfred",
    "slug": "alfred-ve-dvore",
    "name": "Alfred ve dvoře",
    "kind": "stage",
    "address": "Františka Křížka 36, Praha 7",
    "maps": "https://www.google.com/maps/search/?api=1&query=Alfred+ve+dvo%C5%99e+Franti%C5%A1ka+K%C5%99%C3%AD%C5%BEka+36+Praha+7",
    "web": BASE,
    "csfd": "",
}

MONTHS = {"leden": 1, "únor": 2, "březen": 3, "duben": 4, "květen": 5, "červen": 6, "červenec": 7,
          "srpen": 8, "září": 9, "říjen": 10, "listopad": 11, "prosinec": 12}

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "cs"})


def get(url: str) -> BeautifulSoup:
    r = session.get(url, timeout=20)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def slug_id(href: str) -> str:
    return "alfred-" + href.rstrip("/").rsplit("/", 1)[-1]


def parse_program(soup: BeautifulSoup):
    rows = []
    for table in soup.select("table.program"):
        head = table.select_one("thead")
        if not head:
            continue
        month = MONTHS.get(clean(head.select_one(".title").get_text()).lower())
        year = int(clean(head.select_one(".year").get_text()))
        for tr in table.select("tr.term-row"):
            try:
                link = tr.select_one("td.name a")
                day = int(clean(tr.select_one("td.date").get_text()))
                hm = re.search(r"(\d{1,2}):(\d{2})", tr.select_one("td.hour").get_text())
                attrs = {" ".join(c for c in (d.get("class") or []) if c.startswith("color-")): clean(d.get_text())
                         for d in tr.select(".term-attribute")}
                ticket = tr.select_one("td.tickets a[href]")
                title, _, author = clean(link.get_text()).partition("|")
                rows.append({
                    "href": urljoin(BASE, link["href"]),
                    "title": clean(title),
                    "author": clean(author),
                    "date": date(year, month, day).isoformat(),
                    "time": f"{int(hm.group(1)):02d}:{hm.group(2)}",
                    "attrs": attrs,
                    "ticket": ticket["href"] if ticket else "",
                })
            except Exception as e:  # noqa: BLE001
                print(f"  alfred: přeskakuju řádek ({e})")
    return rows


def parse_detail(soup: BeautifulSoup) -> dict:
    out = {"duration": None, "poster": "", "plot": "", "langNote": "", "credits": []}
    lv = soup.select_one(".langversion")
    if lv:
        txt = clean(lv.get_text(" "))
        m = re.search(r"(\d+)\s*\[min\]", txt)
        out["duration"] = int(m.group(1)) if m else None
        out["langNote"] = clean(re.sub(r"\|?\s*\d+\s*\[min\]", "", txt).strip(" |"))
    img = soup.select_one(".perfgallery a[href$='.jpg'], .perfgallery a[href$='.jpeg'], .perfgallery a[href$='.png']")
    if img:
        out["poster"] = urljoin(BASE, img["href"])
    desc = soup.select_one(".description")
    if desc:
        for s in desc.select(".support, .support-images"):
            s.decompose()
        paras = []
        for p in desc.select("p"):
            t = clean(p.get_text(" "))
            if not t:
                continue
            strong = clean(" ".join(s.get_text(" ") for s in p.select("strong")))
            if re.match(r"^[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ\s:!.,]{12,}$", t) or (strong and strong == t and t.isupper()):
                continue
            if re.search(r"(Režie|Koncept|Choreografie|Autor)[^:]{0,20}:", t):
                for line in p.get_text("\n").split("\n"):
                    m = re.match(r"\s*(?:Koncept a režie|Režie|Choreografie|Autor(?:ka|ky)?|Koncept)\s*:\s*(.+)", clean(line))
                    if m:
                        out["credits"] += [n.strip() for n in re.split(r",| a ", m.group(1)) if n.strip()]
                continue
            paras.append(t)
        plot = " ".join(paras)
        if len(plot) > 600:
            plot = plot[:600].rsplit(" ", 1)[0] + "…"
        out["plot"] = plot
    return out


GENRE_WORDS = {"koncert", "tanec", "film", "performance", "výstava", "workshop", "přednáška", "diskuze", "večírek"}


def genres_for(attrs: dict, lang_note: str) -> list:
    g = [lang_note.lower()] if lang_note.lower() in GENRE_WORDS else ["divadlo"]
    if "color-children" in attrs:
        g.append("pro děti")
    if "color-premiere" in attrs:
        g.append("premiéra")
    return g


def scrape(start: str, end: str) -> dict:
    films, screenings = {}, []
    try:
        rows = parse_program(get(PROGRAM))
    except Exception as e:  # noqa: BLE001
        print(f"  alfred: program nedostupný ({e})")
        return {"cinema": CINEMA, "films": films, "screenings": screenings}

    rows = [r for r in rows if start <= r["date"] <= end]
    for r in rows:
        fid = slug_id(r["href"])
        if fid not in films:
            detail = {}
            try:
                detail = parse_detail(get(r["href"]))
                time.sleep(0.3)
            except Exception as e:  # noqa: BLE001
                print(f"  alfred: detail {r['href']} selhal ({e})")
            directors = [r["author"]] if r["author"] else []
            for c in detail.get("credits", []):
                if c not in directors:
                    directors.append(c)
            films[fid] = {
                "id": fid,
                "title": r["title"],
                "url": r["href"],
                "originalTitle": "",
                "year": "",
                "duration": detail.get("duration"),
                "genres": genres_for(r["attrs"], detail.get("langNote", "")),
                "countries": [],
                "directors": directors[:4],
                "actors": [],
                "rating": None,
                "ratingCount": None,
                "poster": detail.get("poster", ""),
                "plot": detail.get("plot", ""),
                "langNote": "" if detail.get("langNote", "").lower() in GENRE_WORDS else detail.get("langNote", ""),
                "type": "event",
            }
        a = r["attrs"]
        notes = [a[k] for k in ("color-scope", "color-premiere", "color-soldout", "color-free", "color-children") if k in a]
        screenings.append({
            "cinema": "alfred",
            "film": fid,
            "date": r["date"],
            "time": r["time"],
            "lang": "",
            "is3d": False,
            "hall": "malá scéna" if "color-smallscene" in a else "",
            "ticket": r["ticket"],
            "color": "",
            "soldOut": "color-soldout" in a,
            "note": " · ".join(notes),
        })

    screenings.sort(key=lambda s: (s["date"], s["time"]))
    return {"cinema": CINEMA, "films": films, "screenings": screenings}


if __name__ == "__main__":
    t = date.today()
    res = scrape(t.isoformat(), (t + timedelta(days=7)).isoformat())
    print(f"Alfred ve dvoře: {len(res['films'])} akcí, {len(res['screenings'])} termínů")
    for s in res["screenings"][:10]:
        f = res["films"][s["film"]]
        print(s["date"], s["time"], f["title"], "|", ", ".join(f["directors"]), "|", f["duration"], "min |", s["note"] or "-", "|", "poster" if f["poster"] else "no poster")
