"""Program Švandova divadla (svandovodivadlo.cz/program/RRRR/MM)."""

import re
from datetime import date, timedelta
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.svandovodivadlo.cz"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CINEMA = {
    "id": "svandovo", "slug": "svandovo-divadlo", "name": "Švandovo divadlo", "kind": "stage",
    "address": "Štefánikova 57, Praha 5",
    "maps": "https://www.google.com/maps/search/?api=1&query=%C5%A0vandovo+divadlo+%C5%A0tef%C3%A1nikova+57+Praha",
    "web": BASE, "csfd": "",
}


def months(start: str, end: str):
    d = date.fromisoformat(start).replace(day=1)
    while d.isoformat() <= end:
        yield d.year, d.month
        d = (d + timedelta(days=32)).replace(day=1)


def scrape(start: str, end: str) -> dict:
    films, screenings = {}, []
    for y, mo in months(start, end):
        r = requests.get(f"{BASE}/program/{y}/{mo:02d}", headers={"User-Agent": UA, "Accept-Language": "cs"}, timeout=30)
        r.raise_for_status()
        for card in BeautifulSoup(r.text, "html.parser").select("div.card"):
            try:
                dm = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.", card.select_one(".card__date").get_text())
                tm = re.search(r"(\d{1,2}):(\d{2})", card.select_one(".card__time").get_text())
                link = card.select_one(".card__title a")
                if not (dm and tm and link) or int(dm.group(2)) != mo:
                    continue
                day = date(y, mo, int(dm.group(1))).isoformat()
                if not (start <= day <= end):
                    continue
                href = urljoin(BASE, link["href"])
                fid = "svandovo-" + re.sub(r"/\d+$", "", link["href"]).rstrip("/").rsplit("/", 1)[-1]
                meta = list(dict.fromkeys(s.get_text(strip=True) for s in card.select(".text--semi-small strong") if s.get_text(strip=True) not in ("", "•")))
                author = card.select_one(".card__author")
                img = card.select_one("img.card__image")
                perex = card.select_one(".card__perex")
                films.setdefault(fid, {
                    "id": fid, "title": link.get_text(strip=True), "url": href, "originalTitle": "", "year": "",
                    "duration": None, "genres": ["divadlo"], "countries": [],
                    "directors": [author.get_text(strip=True)] if author and author.get_text(strip=True) else [],
                    "actors": [], "rating": None, "ratingCount": None, "poster": img["src"] if img else "",
                    "plot": perex.get_text(" ", strip=True) if perex else "", "type": "event",
                })
                ticket = card.find("a", href=re.compile(r"vstupenk|ticket|colosseum|goout", re.I))
                screenings.append({
                    "cinema": "svandovo", "film": fid, "date": day, "time": f"{int(tm.group(1)):02d}:{tm.group(2)}",
                    "lang": "", "is3d": False, "hall": meta[-1] if meta else "", "ticket": ticket["href"] if ticket else href,
                    "color": "", "soldOut": "vyprodáno" in card.get_text().lower(),
                    "note": " · ".join(meta[:-1]) if len(meta) > 1 else "",
                })
            except Exception as e:  # noqa: BLE001
                print(f"  svandovo: přeskakuju kartu ({e})")
    screenings.sort(key=lambda s: (s["date"], s["time"]))
    return {"cinema": CINEMA, "films": films, "screenings": screenings}


if __name__ == "__main__":
    t = date.today()
    res = scrape(t.isoformat(), (t + timedelta(days=7)).isoformat())
    print(f"Švandovo: {len(res['films'])} titulů, {len(res['screenings'])} termínů")
    for s in res["screenings"][:8]:
        print(s["date"], s["time"], res["films"][s["film"]]["title"], "|", s["hall"], "|", s["note"] or "-")
