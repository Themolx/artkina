"""Program Kina Svépomoc (Divadlo pod Palmovkou) ve schématu data/program.json."""

import re
import time
import unicodedata
from datetime import date, timedelta
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://divadlopodpalmovkou.cz"
KINO = BASE + "/kino-svepomoc"
PROGRAM = BASE + "/program"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CINEMA = {
    "id": "svepomoc",
    "slug": "kino-svepomoc",
    "name": "Kino Svépomoc",
    "kind": "art",
    "address": "Zenklova 566/34, Praha 8",
    "maps": "https://www.google.com/maps/search/?api=1&query=Divadlo+pod+Palmovkou+Zenklova+566%2F34+Praha+8",
    "web": KINO,
    "csfd": "",
}

MONTHS = {"leden": 1, "únor": 2, "březen": 3, "duben": 4, "květen": 5, "červen": 6, "červenec": 7,
          "srpen": 8, "září": 9, "říjen": 10, "listopad": 11, "prosinec": 12,
          "ledna": 1, "února": 2, "března": 3, "dubna": 4, "května": 5, "června": 6, "července": 7,
          "srpna": 8, "října": 10, "listopadu": 11, "prosince": 12}
PREFIX = re.compile(r"^\s*KINO\s+SVÉPOMOC\s*:\s*", re.I)
MONTH_LEAD = re.compile(r"^(Zářijov|Říjnov|Listopadov|Prosincov|Lednov|Únorov|Březnov|Dubnov|Květnov|Červnov|Červencov|Srpnov)"
                        r"|^V (září|říjnu|listopadu|prosinci|lednu|únoru|březnu|dubnu|květnu|červnu)|^Další program", re.I)
GENRE_HINTS = [(r"komedi", "komedie"), (r"dokument", "dokumentární"), (r"\bněm(ý|ého|ém)\b", "němý film"),
               (r"animovan", "animovaný"), (r"\bdram(a|atu)\b", "drama"), (r"horor", "horor")]

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "cs"})


def get(url: str) -> BeautifulSoup:
    r = session.get(url, timeout=20)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", PREFIX.sub("", text)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def hm(text: str) -> str:
    m = re.search(r"(\d{1,2})[.:](\d{2})", text)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else ""


def parse_upcoming(soup: BeautifulSoup) -> list:
    """'nejbližší představení' on the cinema page: has full date incl. year."""
    rows = []
    for li in soup.select("li"):
        info = li.select_one("[class*=date_time_info]")
        name = li.select_one(".text11")
        if not info or not name:
            continue
        try:
            txt = clean(info.get_text(" "))
            m = re.search(r"(\d{1,2})\s+([^\W\d_]+)\s+(\d{4})", txt)
            day, month, year = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
            status = li.select_one("[class*=status]")
            link = status if status and status.name == "a" else li.select_one("a[href*=vstupenek]")
            rows.append({
                "title": clean(name.get_text()),
                "date": date(year, month, day).isoformat(),
                "time": hm(txt),
                "status": clean(status.get_text()).lower() if status else "",
                "ticket": urljoin(BASE, link["href"]) if link and link.get("href") else "",
            })
        except Exception as e:  # noqa: BLE001
            print(f"  svépomoc: přeskakuju řádek ({e})")
    return rows


def parse_program(soup: BeautifulSoup) -> list:
    """Theatre program rows prefixed 'KINO SVÉPOMOC:'; year comes from the month heading."""
    rows = []
    for li in soup.select("li[data-scene]"):
        h3 = li.select_one("h3")
        if not h3 or not PREFIX.match(h3.get_text()):
            continue
        try:
            month_li = li.find_parent("li", class_=re.compile("month"))
            head = clean(month_li.select_one("h2").get_text()) if month_li else ""
            ym = re.search(r"\d{4}", head)
            if ym:
                year = int(ym.group())
            else:
                # Nadpis měsíce nemá rok: odvodíme z měsíce a dnešního data
                mt_head = clean(li.select_one("[class*=month_and_time]").get_text(" "))
                m_name = mt_head.split()[0].lower() if mt_head else ""
                m_num = MONTHS.get(m_name, date.today().month)
                year = date.today().year if m_num >= date.today().month else date.today().year + 1
            mt = clean(li.select_one("[class*=month_and_time]").get_text(" "))
            month = MONTHS[mt.split()[0].lower()]
            day = int(clean(li.select_one("[class*=day_in_month]").get_text()))
            status = li.select_one("[class*=status]")
            rows.append({
                "title": clean(PREFIX.sub("", h3.get_text())),
                "date": date(year, month, day).isoformat(),
                "time": hm(mt),
                "status": clean(status.get_text()).lower() if status else "",
                "ticket": urljoin(BASE, status["href"]) if status and status.name == "a" and status.get("href") else "",
            })
        except Exception as e:  # noqa: BLE001
            print(f"  svépomoc: přeskakuju řádek programu ({e})")
    return rows


def season_paragraphs(soup: BeautifulSoup) -> list:
    block = soup.select_one("[class*=text_paragraph]")
    if not block:
        return []
    html = re.sub(r"(<br\s*/?>\s*){2,}", "\n\n", str(block))
    text = BeautifulSoup(html, "html.parser").get_text()
    return [clean(p) for p in text.split("\n\n") if clean(p)]


def title_words(title: str) -> list:
    return [w for w in re.findall(r"[\w'-]+", title) if len(w) > 3]


def nice_title(title: str, paras: list) -> str:
    """Site uses UPPERCASE titles; borrow the casing from the annotation where possible."""
    if title != title.upper():
        return title
    corpus = " ".join(paras)
    out = []
    for i, w in enumerate(title.split()):
        m = re.search(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", corpus, re.I)
        word = m.group(0) if m else w.lower()
        out.append(word[:1].upper() + word[1:] if i == 0 else word)
    return " ".join(out)


def find_plot(title: str, paras: list) -> str:
    words = [w.lower() for w in title_words(title)] or [title.lower()]
    best, score = None, 0
    for i, p in enumerate(paras):
        s = sum(1 for w in words if w in p.lower())
        if s > score:
            best, score = i, s
    if best is None:
        return ""
    plot = paras[best]
    nxt = paras[best + 1] if best + 1 < len(paras) else ""
    if nxt and not MONTH_LEAD.search(nxt):
        plot += " " + nxt
    if len(plot) > 600:
        plot = plot[:600].rsplit(" ", 1)[0] + "…"
    return plot


def scrape(start: str, end: str) -> dict:
    films, screenings = {}, []
    paras, upcoming, program = [], [], []
    try:
        kino = get(KINO)
        paras = season_paragraphs(kino)
        upcoming = parse_upcoming(kino)
    except Exception as e:  # noqa: BLE001
        print(f"  svépomoc: stránka kina nedostupná ({e})")
    time.sleep(0.3)
    try:
        # bare /program renders client-side; /program/MM-YYYY is server-rendered and lists all later months too
        program = parse_program(get(f"{PROGRAM}/{start[5:7]}-{start[:4]}"))
    except Exception as e:  # noqa: BLE001
        print(f"  svépomoc: program divadla nedostupný ({e})")

    merged = {}
    for r in upcoming + program:
        key = (r["date"], r["time"], norm(r["title"]))
        cur = merged.setdefault(key, dict(r))
        cur["ticket"] = cur["ticket"] or r["ticket"]
        cur["status"] = cur["status"] or r["status"]

    for r in sorted(merged.values(), key=lambda r: (r["date"], r["time"])):
        if not (start <= r["date"] <= end):
            continue
        if "zruš" in r["status"]:
            print(f"  svépomoc: {r['date']} {r['title']} je zrušeno, vynechávám")
            continue
        fid = "svepomoc-" + norm(r["title"])
        if fid not in films:
            plot = find_plot(r["title"], paras)
            films[fid] = {
                "id": fid,
                "title": nice_title(r["title"], paras),
                "url": KINO,
                "originalTitle": "",
                "year": "",
                "duration": None,
                "genres": [g for pat, g in GENRE_HINTS if re.search(pat, plot, re.I)][:2] or ["film"],
                "countries": [],
                "directors": [],
                "actors": [],
                "rating": None,
                "ratingCount": None,
                "poster": "",
                "plot": plot,
            }
        sold = "vyprod" in r["status"]
        screenings.append({
            "cinema": "svepomoc",
            "film": fid,
            "date": r["date"],
            "time": r["time"],
            "lang": "",
            "is3d": False,
            "hall": "",
            "ticket": r["ticket"] if not sold else "",
            "color": "",
            "soldOut": sold,
            "note": "",
        })

    return {"cinema": CINEMA, "films": films, "screenings": screenings}


if __name__ == "__main__":
    t = date.today()
    res = scrape(t.isoformat(), (t + timedelta(days=7)).isoformat())
    print(f"Kino Svépomoc: {len(res['films'])} filmů, {len(res['screenings'])} projekcí")
    for s in res["screenings"][:10]:
        f = res["films"][s["film"]]
        print(s["date"], s["time"], f["title"], "|", ", ".join(f["genres"]), "|", s["ticket"] or ("vyprodáno" if s["soldOut"] else "-"))
