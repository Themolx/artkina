#!/usr/bin/env python3
"""Dotazy nad programem artkina (themolx.github.io/artkina) pro Clauda.

Jen standardní knihovna. Data se stáhnou z GitHub Pages a hodinu se drží v cache.

  artkina.py info
  artkina.py program [--date dnes|zitra|vikend|tyden|2026-12-03|3.12.] [filtry]
  artkina.py film NÁZEV
  artkina.py mista [--section kino|divadlo|koncerty|vse]
  artkina.py vystavy [--query X] [--district "Praha 7"] [--free] [--openings] [--ending 14]
"""

import argparse
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Prague")
except Exception:  # noqa: BLE001
    TZ = None

URL = os.environ.get("ARTKINA_URL", "https://themolx.github.io/artkina/data/program.json")
CACHE = Path(os.environ.get("ARTKINA_CACHE", Path.home() / ".cache" / "artkina" / "program.json"))
TTL = 3600
MAX_AGE = timedelta(days=3)  # sběr běží několikrát denně, starší data už nejsou program na dnešek
DAYS_CS = ["Po", "Út", "St", "Čt", "Pá", "So", "Ne"]
CAT_LABEL = {"deti-rodina": "děti a rodina", "legendy": "legendy", "seniori": "senioři",
             "divadlo-v-kine": "divadlo v kině", "festivaly": "festival", "premiery": "premiéra",
             "kino-gastro": "kino gastro"}


def now() -> datetime:
    return datetime.now(TZ) if TZ else datetime.now()


def norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()


def check_age(P: dict, source: str, allow_old: bool) -> dict:
    """Stará data (kopie v repu, cache po nepovedeném stažení) by vypadala jako dnešní program."""
    try:
        made = datetime.fromisoformat(str(P.get("generated"))).replace(tzinfo=None)
    except ValueError:
        made = None
    if made and now().replace(tzinfo=None) - made <= MAX_AGE:
        return P
    when = f"z {made.day}. {made.month}. {made.year}" if made else "neznámo z kdy"
    if not allow_old:
        sys.exit(f"STARÁ DATA: {source} je {when}, dnešní program v tom není. Neodpovídej podle nich.\n"
                 f"Čerstvá data jsou na {URL}\n"
                 "Když se nedají stáhnout (třeba je doména themolx.github.io v tomhle prostředí blokovaná), "
                 "řekni to uživateli. Volba --stara je použije i tak.")
    print(f"(pozor: data jsou {when}, dnešní program v nich není)")
    return P


def load(path: str | None, refresh: bool, allow_old: bool = False) -> dict:
    if path:
        text = Path(path).read_text()
        return check_age(json.loads(text[text.index("{"):].rstrip().rstrip(";")) if path.endswith(".js")
                         else json.loads(text), path, allow_old)
    fresh = CACHE.exists() and time.time() - CACHE.stat().st_mtime < TTL
    if not fresh or refresh:
        try:
            req = urllib.request.Request(URL, headers={"User-Agent": "artkina-skill"})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
            json.loads(raw)
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_bytes(raw)
        except Exception as e:  # noqa: BLE001
            if not CACHE.exists():
                sys.exit(f"Nepodařilo se stáhnout {URL}: {e}")
            print(f"(pozor: stažení selhalo, používám starší cache: {e})", file=sys.stderr)
    return check_age(json.loads(CACHE.read_text()), "program z webu nebo z cache", allow_old)


def parse_day(s: str, today: date) -> date:
    s = norm(s)
    if s in ("dnes", "today", ""):
        return today
    if s in ("zitra", "tomorrow"):
        return today + timedelta(days=1)
    if s in ("pozitri",):
        return today + timedelta(days=2)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return date.fromisoformat(s)
    m = re.fullmatch(r"(\d{1,2})\.\s*(\d{1,2})\.?\s*(\d{4})?", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3) or today.year)
        out = date(y, mo, d)
        return out if m.group(3) or out >= today - timedelta(days=1) else date(y + 1, mo, d)
    for i, name in enumerate(["po", "ut", "st", "ct", "pa", "so", "ne"]):
        if s.startswith(name):
            return today + timedelta(days=(i - today.weekday()) % 7)
    sys.exit(f"Neznámé datum: {s} (dnes, zitra, vikend, tyden, Pá, 2026-12-03, 3.12.)")


def date_range(a, today: date) -> tuple[date, date]:
    s = norm(a.date)
    if s in ("vikend", "weekend"):
        sat = today + timedelta(days=(5 - today.weekday()) % 7) if today.weekday() < 5 else today
        end = sat + timedelta(days=6 - sat.weekday())
        return sat, end
    if s in ("tyden", "week"):
        return today, today + timedelta(days=6)
    start = parse_day(a.date, today)
    return start, start + timedelta(days=max(1, a.days) - 1)


def fmt_day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{DAYS_CS[d.weekday()]} {d.day}. {d.month}. {d.year}"


def lst(v) -> list:
    return v if isinstance(v, list) else ([v] if v else [])


def section_of(c: dict) -> str:
    return {"stage": "divadlo", "music": "koncerty"}.get(c.get("kind"), "kino")


def match_cinema(c: dict, needles: list) -> bool:
    hay = norm(c.get("name")) + " " + norm(c.get("slug"))
    return any(n in hay for n in needles)


def film_line(f: dict) -> str:
    bits = [str(f.get("year") or ""), f"{f['rating']} %" if f.get("rating") not in (None, "") else ""]
    meta = ", ".join(b for b in bits if b)
    return f"{f.get('title', '?')}" + (f" ({meta})" if meta else "")


def cmd_info(P, a):
    S = P["screenings"]
    dates = sorted({s["date"] for s in S})
    kinds = {}
    for c in P["cinemas"].values():
        kinds[c["kind"]] = kinds.get(c["kind"], 0) + 1
    print(f"vygenerováno: {P.get('generated')}  (zdroj: {URL})")
    print(f"projekce: {len(S)}, filmy/akce: {len(P['films'])}, místa: {len(P['cinemas'])} {kinds}")
    if dates:
        print(f"rozsah: {dates[0]} až {dates[-1]}"
              + (f", multiplexy (ČSFD) jen do {P['csfdUntil']}" if P.get("csfdUntil") else ""))
    print(f"výstavy: {len(P.get('exhibitions', []))} v {len(P.get('galleries', {}))} galeriích")


def cmd_program(P, a):
    t = now()
    today = t.date()
    start, end = date_range(a, today)
    kinds = set(a.kind.split(",")) if a.kind else None
    needles = [norm(x) for x in a.cinema or []]
    fq, gq, cq = norm(a.film), norm(a.genre), norm(a.country)
    hide_past_before = t.strftime("%H:%M") if not a.include_past else None
    rows = []
    for s in P["screenings"]:
        if not (start.isoformat() <= s["date"] <= end.isoformat()):
            continue
        c = P["cinemas"].get(s["cinema"], {})
        f = P["films"].get(s["film"], {})
        if a.section != "vse" and section_of(c) != a.section:
            continue
        if kinds is not None:
            if c.get("kind") not in kinds:
                continue
        elif c.get("kind") == "multiplex" and not needles:
            continue
        if needles and not match_cinema(c, needles):
            continue
        if hide_past_before and s["date"] == today.isoformat() and s["time"] < hide_past_before:
            continue
        if a.time_from and s["time"] < a.time_from:
            continue
        if a.time_to and s["time"] > a.time_to:
            continue
        if fq and fq not in norm(f.get("title")) and fq not in norm(f.get("originalTitle")):
            continue
        if gq and not any(gq in norm(g) for g in lst(f.get("genres"))):
            continue
        if cq and not any(cq in norm(x) for x in lst(f.get("countries"))):
            continue
        if a.min_rating is not None:
            try:
                if int(f.get("rating")) < a.min_rating:
                    continue
            except (TypeError, ValueError):
                continue
        if a.eng and not s.get("eng"):
            continue
        if a.subs and s.get("lang") != "T":
            continue
        if a.cat and a.cat not in (s.get("cats") or []):
            continue
        rows.append((s, c, f))

    rows.sort(key=lambda r: (r[0]["date"], r[0]["time"], r[1].get("name", "")))
    print(f"{len(rows)} termínů, {start.isoformat()} až {end.isoformat()}"
          + ("" if a.include_past or start > today else f" (dnešní od {hide_past_before})"))
    if P.get("csfdUntil") and end.isoformat() > P["csfdUntil"]:
        print(f"(multiplexy a část kin z ČSFD jsou v datech jen do {P['csfdUntil']})")
    cur = None
    for s, c, f in rows[: a.limit]:
        if s["date"] != cur:
            cur = s["date"]
            print(f"\n## {fmt_day(cur)}")
        tags = []
        if s.get("lang"):
            tags.append({"T": "titulky", "D": "dabing"}.get(s["lang"], s["lang"]))
        if s.get("eng"):
            tags.append("ENG?" if s["eng"] == "likely" else "ENG")
        if s.get("is3d"):
            tags.append("3D")
        tags += [CAT_LABEL.get(x, x) for x in (s.get("cats") or [])]
        if s.get("soldOut"):
            tags.append("VYPRODÁNO")
        if s.get("price"):
            tags.append(s["price"])
        place = c.get("name", "?") + (f" ({s['hall']})" if s.get("hall") else "")
        line = f"{s['time']}  {place} · {film_line(f)}"
        if tags:
            line += " · " + ", ".join(tags)
        if s.get("note"):
            line += f" · {s['note']}"
        if a.links and s.get("ticket"):
            line += f" · {s['ticket']}"
        print(line)
    if len(rows) > a.limit:
        print(f"\n(+{len(rows) - a.limit} dalších, zužte filtr nebo zvyšte --limit)")


def cmd_film(P, a):
    q = norm(a.query)
    hits = [f for f in P["films"].values()
            if q in norm(f.get("title")) or q in norm(f.get("originalTitle"))]
    if not hits:
        sys.exit(f"Nic pro „{a.query}“.")
    today = now().date().isoformat()
    by_film = {}
    for s in P["screenings"]:
        if s["date"] >= today:
            by_film.setdefault(s["film"], []).append(s)
    hits.sort(key=lambda f: -len(by_film.get(f["id"], [])))
    for f in hits[: a.limit]:
        ss = by_film.get(f["id"], [])
        print(f"# {film_line(f)}" + (f" · {f['originalTitle']}" if f.get("originalTitle") and f["originalTitle"] != f["title"] else ""))
        meta = [", ".join(lst(f.get("directors"))) and "režie " + ", ".join(lst(f.get("directors"))),
                ", ".join(lst(f.get("countries"))), ", ".join(lst(f.get("genres"))),
                f"{f['duration']} min" if f.get("duration") else "",
                f"{f['ratingCount']} hodnocení" if f.get("ratingCount") else ""]
        print(" · ".join(m for m in meta if m))
        if f.get("actors"):
            print("hrají: " + ", ".join(lst(f["actors"])[:6]))
        if f.get("plot"):
            print(f["plot"])
        print(f.get("csfdUrl") or f.get("url") or "")
        print(f"{len(ss)} termínů:" if ss else "žádné nadcházející termíny")
        for s in ss[:40]:
            c = P["cinemas"].get(s["cinema"], {})
            extra = ", ".join(x for x in [{"T": "titulky", "D": "dabing"}.get(s.get("lang"), ""),
                                          "ENG" if s.get("eng") else "", s.get("price", ""),
                                          "VYPRODÁNO" if s.get("soldOut") else ""] if x)
            print(f"  {fmt_day(s['date'])} {s['time']}  {c.get('name', '?')}" + (f" · {extra}" if extra else "")
                  + (f" · {s['ticket']}" if a.links and s.get("ticket") else ""))
        print()


def cmd_mista(P, a):
    today = now().date().isoformat()
    count = {}
    for s in P["screenings"]:
        if s["date"] >= today:
            count[s["cinema"]] = count.get(s["cinema"], 0) + 1
    order = {"art": 0, "local": 1, "club": 2, "stage": 3, "music": 4, "multiplex": 5}
    for c in sorted(P["cinemas"].values(), key=lambda c: (order.get(c["kind"], 9), c["name"])):
        if a.section != "vse" and section_of(c) != a.section:
            continue
        print(f"{c['name']} [{c['kind']}] · {count.get(c['id'], 0)} termínů · {c.get('address') or ''}".rstrip(" ·"))


def cmd_vystavy(P, a):
    today = now().date()
    G = P.get("galleries", {})
    q, dq, gq, aq = norm(a.query), norm(a.district), norm(a.gallery), norm(a.artist)
    rows = []
    for e in P.get("exhibitions", []):
        g = G.get(e.get("gallery"), {})
        op = (e.get("opening") or {}).get("date")
        if e.get("end") and e["end"] < today.isoformat() and not (op and op >= today.isoformat()):
            continue
        fee = re.sub(r"<[^>]+>", "", e.get("fee") or "").strip()
        free = bool(re.search(r"zdarma|dobrovoln|volný vstup|free", fee, re.I))
        if a.free and not free:
            continue
        if a.openings and not (op and today.isoformat() <= op <= (today + timedelta(days=14)).isoformat()):
            continue
        if a.ending is not None and not (e.get("end") and e["end"] <= (today + timedelta(days=a.ending)).isoformat()):
            continue
        if dq and dq not in norm(g.get("district")):
            continue
        if gq and gq not in norm(g.get("name")):
            continue
        if aq and not any(aq in norm(x) for x in lst(e.get("artists")) + lst(e.get("curators"))):
            continue
        if q and q not in norm(" ".join([e.get("title", ""), e.get("text", ""), " ".join(lst(e.get("tags"))),
                                       " ".join(lst(e.get("artists"))), g.get("name", "")])):
            continue
        rows.append((e, g, fee, free, op))
    rows.sort(key=lambda r: (r[4] or "9999") if a.openings else (r[0].get("end") or "9999"))
    print(f"{len(rows)} výstav")
    for e, g, fee, free, op in rows[: a.limit]:
        when = f"do {e['end']}" if e.get("end") else "dlouhodobě"
        if op and op >= today.isoformat():
            when = f"vernisáž {op} {(e.get('opening') or {}).get('time') or ''}".strip() + f", {when}"
        print(f"\n# {e['title']} · {g.get('name', '?')}" + (f" ({g['district']})" if g.get("district") else ""))
        print(" · ".join(x for x in [when, "zdarma" if free else fee, ", ".join(lst(e.get("tags"))[:3])] if x))
        if e.get("artists"):
            arts = lst(e["artists"])
            print("autoři: " + ", ".join(arts[:6]) + (f" a {len(arts) - 6} dalších" if len(arts) > 6 else ""))
        for ev in lst(e.get("events"))[:3]:
            if ev.get("date", "") >= today.isoformat():
                print(f"  {ev['date']} {ev.get('time', '')} {ev.get('title', '')}")
        if a.long and e.get("text"):
            print(e["text"])
        print(e.get("url", ""))
    if len(rows) > a.limit:
        print(f"\n(+{len(rows) - a.limit} dalších)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", help="místní program.json/program.js místo stažení")
    ap.add_argument("--refresh", action="store_true", help="ignorovat cache")
    ap.add_argument("--stara", action="store_true", help="použít i data starší než 3 dny")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info")

    p = sub.add_parser("program")
    p.add_argument("--date", default="dnes", help="dnes, zitra, vikend, tyden, Pá, 2026-12-03, 3.12.")
    p.add_argument("--days", type=int, default=1, help="kolik dní od --date")
    p.add_argument("--from", dest="time_from", help="HH:MM")
    p.add_argument("--to", dest="time_to", help="HH:MM")
    p.add_argument("--section", choices=["kino", "divadlo", "koncerty", "vse"], default="kino")
    p.add_argument("--kind", help="čárkou: art,local,club,stage,music,multiplex (bez něj vše kromě multiplexů)")
    p.add_argument("--cinema", action="append", help="část názvu místa, lze opakovat")
    p.add_argument("--film", help="část názvu filmu")
    p.add_argument("--genre")
    p.add_argument("--country")
    p.add_argument("--min-rating", type=int)
    p.add_argument("--eng", action="store_true", help="v angličtině / s anglickými titulky")
    p.add_argument("--subs", action="store_true", help="jen s titulky")
    p.add_argument("--cat", choices=list(CAT_LABEL))
    p.add_argument("--include-past", action="store_true", help="i dnešní už proběhlé")
    p.add_argument("--links", action="store_true", help="přidat odkaz na vstupenky")
    p.add_argument("--limit", type=int, default=80)

    p = sub.add_parser("film")
    p.add_argument("query")
    p.add_argument("--links", action="store_true")
    p.add_argument("--limit", type=int, default=3)

    p = sub.add_parser("mista")
    p.add_argument("--section", choices=["kino", "divadlo", "koncerty", "vse"], default="kino")

    p = sub.add_parser("vystavy")
    p.add_argument("--query")
    p.add_argument("--district", help='např. "Praha 7"')
    p.add_argument("--gallery")
    p.add_argument("--artist")
    p.add_argument("--free", action="store_true")
    p.add_argument("--openings", action="store_true", help="vernisáže v příštích 14 dnech")
    p.add_argument("--ending", type=int, help="končí do N dní")
    p.add_argument("--long", action="store_true", help="i anotace")
    p.add_argument("--limit", type=int, default=25)

    a = ap.parse_args()
    P = load(a.file, a.refresh, a.stara)
    {"info": cmd_info, "program": cmd_program, "film": cmd_film,
     "mista": cmd_mista, "vystavy": cmd_vystavy}[a.cmd](P, a)


if __name__ == "__main__":
    main()
