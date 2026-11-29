"""Pražské výstavy z ArtMap (artmap.cz) přes jejich veřejné GraphQL API (admin.artmap.cz/graphql)."""

import re
import time
import unicodedata
from datetime import date, timedelta
from html import unescape

import requests

API = "https://admin.artmap.cz/graphql"
SITE = "https://www.artmap.cz"
PRAHA_CITY_ID = "96"
MAX_DETAILS = 80
UA = "artkina-scraper/1.0 (program artových akcí v Praze)"

session = requests.Session()
session.headers.update({"User-Agent": UA, "Content-Type": "application/json", "Content-Language": "cs"})


def gql(operation: str, variables: dict) -> dict:
    # the API only accepts the site's persisted operations by name, not ad-hoc queries
    r = session.post(API, json={"operationName": operation, "variables": variables}, timeout=30)
    r.raise_for_status()
    body = r.json()
    if body.get("errors"):
        raise RuntimeError(body["errors"][0].get("message", "GraphQL error"))
    return body["data"]


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:60] or "x"


def day_of(ts) -> str:
    if not ts:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", ts)
    if not m or int(m.group(1)) < 1900:  # the data has a few typos like "0026-09-04"
        return ""
    return m.group(0)


def time_of(ts) -> str:
    m = re.search(r"\s(\d{2}):(\d{2})", ts or "")
    return f"{m.group(1)}:{m.group(2)}" if m and m.group(0).strip() != "00:00" else ""


def plain(html: str) -> str:
    t = re.sub(r"<br\s*/?>|</p>", "\n", html or "")
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", unescape(t)).strip()


def short(text: str, limit: int = 600) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


CURATOR_RE = re.compile(r"\b[Kk]urát(?:or|orka|oři|orky|orství|orem|orkou)\b\s*(?:výstavy)?\s*[:–-]?\s*([^.;|\n]{3,90})")


def curators_from(text: str) -> list:
    out = []
    for m in CURATOR_RE.finditer(text):
        # credits run together ("kurátor : X vystavující : Y, Z"); stop at the next lowercase "label :"
        grp = re.split(r"\s+[a-záčďéěíňóřšťúůýž][\w ,]*?\s?:", m.group(1))[0]
        for n in re.split(r",|\sa\s|\s&\s", grp):
            n = n.strip(" :–-")
            # keep only things that look like names (2-4 capitalised words)
            if re.fullmatch(r"(?:[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][\wáčďéěíňóřšťúůýž'.-]+\s?){2,4}", n):
                if n not in out:
                    out.append(n)
    return out[:4]


def venue_of(e: dict):
    """Returns (gallery dict, organiser name) for an exhibition record."""
    inst = e.get("organiserInstitution") or {}
    if e.get("venue_type") == "different" and e.get("venueOrganiser"):
        place, name = e["venueOrganiser"], e["venueOrganiser"].get("title", "")
        addr = place.get("address") or {}
        gid = place.get("id") or name
    elif e.get("venue_type") == "address" and e.get("address"):
        addr = e["address"]
        name = addr.get("additional") or addr.get("street") or inst.get("title", "")
        gid = "addr-" + slugify(f"{addr.get('street', '')} {addr.get('additional') or ''}")
    else:
        addr, name = inst.get("address") or {}, inst.get("title", "")
        gid = inst.get("id") or name
    if not isinstance(addr, dict):
        addr = {}
    slug = slugify(name)
    lat, lng = addr.get("lat"), addr.get("lng")
    street = ", ".join(x for x in [addr.get("street"), addr.get("city")] if x)
    district = re.search(r"Praha\s*\d+", addr.get("city") or "")
    gallery = {
        "id": f"artmap-{slugify(str(gid))}-{slug}" if not str(gid).startswith("addr-") else f"artmap-{gid}",
        "slug": f"artmap-{slug}",
        "name": name,
        "address": street,
        "district": district.group(0).replace("  ", " ") if district else (addr.get("city") or ""),
        "maps": f"https://www.google.com/maps/search/?api=1&query={lat},{lng}" if lat and lng else "",
        "web": "",
        "lat": lat,
        "lng": lng,
    }
    return gallery, inst.get("title", "")


def is_prague(e: dict) -> bool:
    for key in ("venueOrganiser", "address", "organiserInstitution"):
        obj = e.get(key) or {}
        addr = obj.get("address") if key != "address" else obj
        if isinstance(addr, dict) and addr.get("city"):
            return str(addr.get("city_id")) == PRAHA_CITY_ID or addr["city"].startswith("Praha")
    return True


def list_exhibitions() -> list:
    items, page = [], 1
    while page <= 10:
        data = gql("GetExhibitions", {"page": page, "perPage": 100, "city": [PRAHA_CITY_ID], "type": 1})["eventsPaginated"]
        items += data.get("data") or []
        if not (data.get("paginatorInfo") or {}).get("hasMorePages"):
            break
        page += 1
        time.sleep(0.3)
    return items


def scrape(start: str, end: str) -> dict:
    galleries, exhibitions = {}, []
    try:
        items = list_exhibitions()
    except Exception as e:  # noqa: BLE001
        print(f"  artmap: výpis nedostupný ({e})")
        return {"galleries": galleries, "exhibitions": exhibitions}

    seen, rows = set(), []
    for e in items:
        try:
            if e["id"] in seen or not is_prague(e):
                continue
            seen.add(e["id"])
            s, t = day_of(e.get("date_from")), day_of(e.get("date_to"))
            rows.append((e, s, t))
        except Exception as ex:  # noqa: BLE001
            print(f"  artmap: přeskakuju záznam ({ex})")

    # details are the expensive part: newest/upcoming first (they carry the vernisáž), then those closing soon
    lo = (date.fromisoformat(start) - timedelta(days=14)).isoformat()
    def priority(r):
        _, s, t = r
        fresh = s and lo <= s <= end
        return (0 if fresh else 1, t or "9999", s)
    detail_ids = {r[0]["id"] for r in sorted(rows, key=priority)[:MAX_DETAILS]}

    for e, s, t in rows:
        try:
            detail = {}
            if e["id"] in detail_ids:
                try:
                    detail = gql("GetEventBySlug", {"slug": e["slug"]["cs"]}).get("eventBySlug") or {}
                    time.sleep(0.3)
                except Exception as ex:  # noqa: BLE001
                    print(f"  artmap: detail {e['slug'].get('cs')} selhal ({ex})")
            src = {**e, **{k: v for k, v in detail.items() if v is not None}}

            opening, events = None, []
            for c in detail.get("children") or []:
                kind = ((c.get("eventType") or {}).get("title") or "").lower()
                cd, ct = day_of(c.get("date_from")), time_of(c.get("date_from"))
                if not cd:
                    continue
                if kind.startswith("vernis"):
                    if opening is None or cd < opening["date"]:
                        opening = {"date": cd, "time": ct}
                elif start <= cd <= end:
                    events.append({"date": cd, "time": ct, "title": (c.get("eventType") or {}).get("title", "")
                                   + (f": {c['title']}" if c.get("title") and c["title"] != e["title"] else "")})

            open_in_range = (not s or s <= end) and (not t or t >= start)
            opening_in_range = bool(opening and start <= opening["date"] <= end)
            if not (open_in_range or opening_in_range):
                continue

            gallery, organiser = venue_of(src)
            galleries.setdefault(gallery["id"], gallery)
            text = plain(detail.get("content", ""))
            artists = []
            for a in detail.get("artists") or []:
                n = a.get("pseudonym") or " ".join(x for x in [a.get("first_name"), a.get("last_name")] if x)
                if n and n not in artists:
                    artists.append(n)
            image = ((src.get("coverImage") or {}).get("image") or {}).get("original_url", "")
            exhibitions.append({
                "id": f"artmap-{slugify(e['slug'].get('cs') or e['title'])}",
                "title": e["title"].strip(),
                "gallery": gallery["id"],
                "organiser": organiser if organiser and organiser != gallery["name"] else "",
                "start": s,
                "end": t,
                "artists": artists,
                "curators": curators_from(text),
                "url": f"{SITE}/vystavy/{e['slug'].get('cs')}",
                "image": image,
                "text": short(text),
                "tags": [tg["name"].lower() for tg in src.get("tags") or [] if tg.get("name")],
                "opening": opening,
                "events": sorted(events, key=lambda x: (x["date"], x["time"])),
                "forKids": bool(detail.get("is_for_kids")),
                "fee": detail.get("admission_fee") or "",
                "tickets": detail.get("tickets_link") or "",
            })
        except Exception as ex:  # noqa: BLE001
            print(f"  artmap: přeskakuju výstavu {e.get('title')!r} ({ex})")

    exhibitions.sort(key=lambda x: (x["start"] or "0000", x["title"]))
    return {"galleries": galleries, "exhibitions": exhibitions}


if __name__ == "__main__":
    t0 = time.time()
    today = date.today()
    res = scrape(today.isoformat(), (today + timedelta(days=30)).isoformat())
    wk = (today + timedelta(days=7)).isoformat()
    ex = res["exhibitions"]
    openings = [x for x in ex if x["opening"] and today.isoformat() <= x["opening"]["date"] <= wk]
    ending = [x for x in ex if x["end"] and today.isoformat() <= x["end"] <= wk]
    print(f"ArtMap Praha: {len(ex)} výstav v {len(res['galleries'])} galeriích ({time.time() - t0:.0f} s)")
    print(f"  vernisáže v příštích 7 dnech: {len(openings)}, končí do 7 dní: {len(ending)}")
    for x in ex[:10]:
        g = res["galleries"][x["gallery"]]
        print(f"  {x['start']} až {x['end'] or '?'} | {x['title']} | {g['name']} ({g['district']}) | "
              f"umělci: {', '.join(x['artists'][:3]) or '-'} | vernisáž: {x['opening']} | tagy: {', '.join(x['tags'][:3])}")
