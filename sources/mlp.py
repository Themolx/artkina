"""Kino Městské knihovny v Praze (Ústřední knihovna) z výpisu akcí mlp.cz ve schématu data/program.json."""

import re
import time
import unicodedata
from datetime import date, datetime, timedelta
from urllib.parse import quote_plus, urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://www.mlp.cz"
LIST = BASE + "/cz/akce/vsechny-akce"
FILM_TYPE = "11"
BRANCHES = {"Ústřední knihovna"}
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CINEMA = {
    "id": "mlp",
    "slug": "mestska-knihovna",
    "name": "Městská knihovna",
    "kind": "art",
    "address": "Mariánské náměstí 98/1, Praha 1",
    "maps": "https://www.google.com/maps/search/?api=1&query=" + quote_plus("Městská knihovna v Praze, Mariánské náměstí 98/1, Praha 1"),
    "web": BASE + "/kino",
    "csfd": "",
}

COUNTRY_FIX = {
    "ČR": "Česko", "Česká republika": "Česko", "SR": "Slovensko", "V. Británie": "Velká Británie", "VB": "Velká Británie",
    "Británie": "Velká Británie", "Něm.": "Německo", "SRN": "Německo", "Fr.": "Francie", "It.": "Itálie", "Šp.": "Španělsko",
    "ČSSR": "Československo", "ČSR": "Československo", "Švéd.": "Švédsko", "Nizoz.": "Nizozemsko", "Pol.": "Polsko",
    "Slov.": "Slovensko", "Maď.": "Maďarsko", "Nor.": "Norsko", "V. Br.": "Velká Británie", "Rak.": "Rakousko",
    "Belg.": "Belgie", "Dán.": "Dánsko", "Fin.": "Finsko", "Rum.": "Rumunsko", "Švýc.": "Švýcarsko", "Port.": "Portugalsko",
    "Kan.": "Kanada", "Austr.": "Austrálie", "Jap.": "Japonsko", "Lucemb.": "Lucembursko", "Chorv.": "Chorvatsko",
}
KNOWN_COUNTRIES = set(COUNTRY_FIX) | set(COUNTRY_FIX.values()) | {
    "USA", "Francie", "Německo", "Itálie", "Španělsko", "Polsko", "Rakousko", "Belgie", "Dánsko", "Norsko", "Švédsko",
    "Finsko", "Island", "Irsko", "Nizozemsko", "Švýcarsko", "Portugalsko", "Řecko", "Maďarsko", "Rumunsko", "Bulharsko",
    "Chorvatsko", "Srbsko", "Slovinsko", "Ukrajina", "Rusko", "Gruzie", "Turecko", "Izrael", "Írán", "Indie", "Čína",
    "Japonsko", "Jižní Korea", "Tchaj-wan", "Kanada", "Mexiko", "Brazílie", "Argentina", "Chile", "Austrálie", "Nový Zéland",
    "Velká Británie", "Česko", "Slovensko", "Litva", "Lotyšsko", "Estonsko", "Lucembursko", "Egypt", "Maroko", "Tunisko",
}


def countries_of(raw: str) -> list:
    return [COUNTRY_FIX.get(c.strip(), c.strip()) for c in re.split(r"\s*[-–/]\s*", raw) if c.strip()]
LANG_RE = re.compile(r"\b(tit|titulk|dab|dabing|bez dialog|OV\b|orig\.|original)", re.I)

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "cs"})


def get(url: str, **params) -> BeautifulSoup:
    r = session.get(url, params=params or None, timeout=20)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ").replace("⁠", "")).strip()


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "film"


def parse_list(start: str, end: str) -> list:
    rows = []
    for page in range(12):
        soup = get(LIST, **{
            "field_event_type_target_id[0]": FILM_TYPE,
            "field_event_instance_time_range_value": start,
            "field_event_instance_time_range_value_1": end,
            "page": page,
        })
        boxes = soup.select("article.event-box")
        if not boxes:
            break
        for box in boxes:
            try:
                place = box.select_one(".event-box__content__left__place")
                place = clean(place.get_text()) if place else ""
                if place not in BRANCHES:
                    continue
                link = box.select_one("a.event-box__content__left__title")
                t = box.select_one(".event-box__content__left__date time")
                start_dt = datetime.fromisoformat(t["datetime"])
                end_dt = datetime.fromisoformat(t["data-end"]) if t.get("data-end") else None
                img = box.select_one("img.event-box__image")
                price = box.select_one(".event-box__content__right__price")
                right = clean(box.select_one(".event-box__content__right").get_text(" ")) if box.select_one(".event-box__content__right") else ""
                btn = box.select_one("a.event-box__content__right__button[href]")
                audience = box.select_one(".event-box__content__left__audience")
                rows.append({
                    "href": urljoin(BASE, link["href"]),
                    "title": clean(link.get_text()),
                    "date": start_dt.date().isoformat(),
                    "time": start_dt.strftime("%H:%M"),
                    "minutes": int((end_dt - start_dt).total_seconds() // 60) if end_dt else None,
                    "poster": urljoin(BASE, img["src"]) if img and img.get("src") else "",
                    "price": clean(price.get_text()) if price else "",
                    "ticket": urljoin(BASE, btn["href"]) if btn else "",
                    "soldOut": "vyprod" in right.lower(),
                    "audience": clean(audience.get_text()) if audience else "",
                })
            except Exception as e:  # noqa: BLE001
                print(f"  mlp: přeskakuju akci ({e})")
        time.sleep(0.3)
    return rows


def parse_credits(line: str) -> dict:
    """'Název (Originál, USA 2026, Režisér, české tit., 131 min., od 12 let)' -> pole filmu."""
    out = {"originalTitle": "", "year": "", "countries": [], "directors": [], "duration": None, "lang": ""}
    m = re.search(r"\((.+)\)\s*$", line)
    if not m:
        return out
    parts = [p.strip() for p in re.split(r",\s*(?![^()]*\))", m.group(1)) if p.strip()]
    country_idx = None
    for i, p in enumerate(parts):
        y = re.search(r"\b(18|19|20)\d{2}\b", p)
        if y and country_idx is None and not re.search(r"min", p):
            country_idx = i
            out["year"] = y.group(0)
            out["countries"] = countries_of(clean(p[:y.start()]).strip(" -/,"))
        dur = re.search(r"(\d+)\s*min", p)
        if dur:
            out["duration"] = int(dur.group(1))
        if re.search(r"\btit", p, re.I):
            out["lang"] = "T"
        elif re.search(r"\bdab", p, re.I):
            out["lang"] = out["lang"] or "D"
    if country_idx is None:
        for i, p in enumerate(parts):
            cs = countries_of(p)
            if cs and all(c in KNOWN_COUNTRIES for c in cs):
                country_idx = i
                out["countries"] = cs
                break
    if country_idx is not None:
        if country_idx > 0:
            out["originalTitle"] = parts[0]
        nxt = parts[country_idx + 1] if country_idx + 1 < len(parts) else ""
        if nxt and not LANG_RE.search(nxt) and not re.search(r"\d+\s*min|od \d+ let|přístupn", nxt, re.I):
            out["directors"] = [d.strip() for d in re.split(r"\s+a\s+|\s*/\s*", nxt) if d.strip()]
    return out


def parse_detail(soup: BeautifulSoup, title: str) -> dict:
    out = {"hall": "", "plot": "", "cycle": "", "credits": {}}
    kde = soup.find(string=re.compile(r"^\s*Kde\s*$"))
    if kde:
        block = clean(kde.find_parent().find_next_sibling().get_text(" ")) if kde.find_parent() and kde.find_parent().find_next_sibling() else ""
        hm = re.search(r"\(([^)]+)\)", block)
        out["hall"] = hm.group(1).lower() if hm else ""
    container = soup.select_one(".event-description")
    if container is None:
        return out
    paras = [clean(p.get_text(" ")) for p in container.select("p")] or [clean(container.get_text(" "))]
    paras = [p for p in paras if p]
    plot = []
    for p in paras:
        if not out["credits"] and re.search(r"\([^()]*(\b(18|19|20)\d{2}\b|\d+\s*min)[^()]*\)\s*$", p) and len(p) < 300:
            out["credits"] = parse_credits(p)
        elif not out["credits"] and not plot and len(p) < 60 and p.lower() != title.lower():
            out["cycle"] = p
        elif re.search(r"legitimac|sleva \d+ Kč|Cena legitimace", p):
            continue
        else:
            plot.append(p)
    text = " ".join(plot)
    if len(text) > 600:
        text = text[:600].rsplit(" ", 1)[0] + "…"
    out["plot"] = text
    return out


def scrape(start: str, end: str) -> dict:
    films, screenings = {}, []
    try:
        rows = parse_list(start, end)
    except Exception as e:  # noqa: BLE001
        print(f"  mlp: program nedostupný ({e})")
        return {"cinema": CINEMA, "films": films, "screenings": screenings}

    for r in rows:
        detail = {}
        try:
            detail = parse_detail(get(r["href"]), r["title"])
            time.sleep(0.3)
        except Exception as e:  # noqa: BLE001
            print(f"  mlp: detail {r['href']} selhal ({e})")
        cr = detail.get("credits", {})
        fid = "mlp-" + slugify(r["title"])
        if fid not in films:
            genres = ["pro děti"] if "dět" in r["audience"].lower() else []
            films[fid] = {
                "id": fid,
                "title": r["title"],
                "url": r["href"],
                "originalTitle": cr.get("originalTitle", ""),
                "year": cr.get("year", ""),
                "duration": cr.get("duration") or r["minutes"],
                "genres": genres,
                "countries": cr.get("countries", []),
                "directors": cr.get("directors", []),
                "actors": [],
                "rating": None,
                "ratingCount": None,
                "poster": r["poster"],
                "plot": detail.get("plot", ""),
                "type": "film",
            }
        notes = [n for n in (detail.get("cycle", ""), "vstup zdarma" if r["price"].lower() == "zdarma" else "") if n]
        screenings.append({
            "cinema": "mlp",
            "film": fid,
            "date": r["date"],
            "time": r["time"],
            "lang": cr.get("lang", ""),
            "is3d": False,
            "hall": detail.get("hall", ""),
            "ticket": r["ticket"],
            "color": "",
            "soldOut": r["soldOut"],
            "note": " · ".join(notes),
        })

    screenings.sort(key=lambda s: (s["date"], s["time"]))
    return {"cinema": CINEMA, "films": films, "screenings": screenings}


if __name__ == "__main__":
    t = date.today()
    res = scrape(t.isoformat(), (t + timedelta(days=7)).isoformat())
    print(f"Městská knihovna: {len(res['films'])} filmů, {len(res['screenings'])} projekcí")
    for s in res["screenings"][:10]:
        f = res["films"][s["film"]]
        print(s["date"], s["time"], f["title"], "|", f["originalTitle"], "|", "/".join(f["countries"]), f["year"], "|",
              ", ".join(f["directors"]), "|", f["duration"], "min |", s["lang"] or "-", "|", s["hall"] or "-", "|", s["note"] or "-")
