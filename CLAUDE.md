# artkina

Program pražských artových kin, divadel a výstav v jednom statickém webu. Scraper v Pythonu vyrobí `data/program.json`, `index.html` ho čte bez buildu a GitHub Pages ho servíruje na https://themolx.github.io/artkina/.

## Jak to běží

- `.github/workflows/update.yml`: cron `0 4,10,15 * * *` (TZ Europe/Prague), `workflow_dispatch` a push do `main`. Nainstaluje Playwright Chromium, obnoví `cache/films.json` z Actions cache, spustí `python scrape.py` a nasadí `_site/` (jen `index.html` + `data/program.{js,json}`) na Pages.
- Commitnutý `data/program.json` je jen lokální snapshot. Živá data jsou ta z Pages, CI je do repa nezapisuje. Skill data starší než 3 dny odmítne (`--stara` je pustí).
- Na PR neběží žádné checky. Workflow se pustí až po merge do `main`. Limit jobu je 30 minut.

## Lokálně

```bash
pip install -r requirements.txt
python -m playwright install chromium
python scrape.py            # --period week, --days 60, -j 4, --all-films
open index.html             # čte data/program.js přes <script>, funguje i z file://
```

## scrape.py

1. ČSFD `https://www.csfd.cz/kino/1-praha/?period=week` přes Playwright (stránka je za Anubis PoW, proto `fetch()` čeká na skutečný obsah a 3× opakuje). Když ČSFD nevrátí nic, skript skončí a data nepřepíše.
2. Okno: `start` = dnes, `csfd_end` = poslední den z ČSFD, `end` = max(`csfd_end`, dnes + `PROGRAM_DAYS` - 1). Multiplexy (jen z ČSFD) proto končí dřív než zbytek, UI to ukazuje poznámkou.
3. `EXTRA_SOURCES` (alfred, letka, mlp, svepomoc, narodni, svandovo) se volají jako `src.scrape(start, end)`. Pak `kinokinokino.merge`, `jlbjlt.scrape` (Playwright stránka), `goout.program`, `koncerty.program` a nakonec `idivadlo.merge`.
   - `idivadlo.fetch` (pražský blok programového kalendáře i-divadlo.cz) běží od začátku `main` ve vlákně, protože robots.txt chce `Crawl-delay: 10` a 30 dní (`idivadlo.DAYS`) trvá asi 5 minut (strop `TIME_LIMIT`). `merge` napojí řádky na už známá divadla (`goout.venue_key`, přednost má scéna v `[ ]`), stejný termín ±15 min jen doplní (vyprodáno, ENG, lístek), jinak přidá nové místo `idivadlo-<slug>` a představení. Divadla s vlastním modulem jsou v `idivadlo.SKIP`. Data jsou pod CC BY-NC-ND 4.0, odkaz v patičce `index.html` musí zůstat.
   - `imaxflora` (hned po `EXTRA_SOURCES`, před `kinokinokino.merge`): IMAX v Cinema City Flora z JSON API cinemacity.cz jako samostatné místo `imax-flora` (`kind: local`, takže je vidět i s vypnutými multiplexy). `imaxflora.merge` přesune IMAX projekce ČSFD z `cinema-city-flora` na `imax-flora` (pár podle čísla objednávky v odkazu, jinak název + den + čas ±10 min) a z Cinema City přidá jen nespárované, takže nic není dvakrát. Filmy, které ČSFD zná, dostanou ČSFD ID.
   - `koncerty.program(start, end, cinemas, screenings)`: artové koncerty, ne všechny koncerty v Praze. Dva zdroje: GoOut (`goout.fetch("concerts", ...)`, jeden request) a Punctum z RSS feedu `https://punctum.cz/rss` (jeden request, xcal:dtstart pro čas, obrázky a popis v HTML description). Výběr z GoOut dělá `verdict()`: černá listina míst (velké haly, turistické koncerty v kostelích a palácích) a názvů (tribute, revival, Vivaldi, koledy, výroční koncerty, pro děti), pak projde tag `experimental` nebo soudobá hudba či improvizace v názvu (`CONTEMPORARY`), čistý jazz na `JAZZ_VENUES`, na art scénách (`ART_VENUES`) všechno s tagy elektronika, experiment, jazz nebo bez tagu, v klubech (`CLUBS`) a kulturních centrech jen elektronika bez párty tagů. Pop, rap, rock, metal, folk, indie a alternativa neprojdou ani na art scéně (rozhodnutí uživatele). Punctum nemá kategorie: projekce (`PUNCTUM_FILM`) jdou jako místo `punctum-film` s `kind: club` do Kina, jóga, tančírny, přednášky, křty knih a přesunuté akce se vynechávají, zbytek je `punctum` s `kind: music`. Termín na místě, které už v datech je (podle `goout.same_venue`), a v čase ±15 min se nepřidává podruhé. Nová místa z GoOut mají ID `goout-music-<id>`, známá hudební místa (třeba `jlbjlt-hudba-`) se použijí znovu. Punctum je proto v `jlbjlt.SKIP_VENUES`.
4. Detaily filmů z ČSFD pro všechno kromě multiplexů (`--all-films` i pro ně), cache v `cache/films.json` verzovaná přes `FILM_V`. Zvýšením `FILM_V` se cache zneplatní.
5. `enrich_from_csfd` doplní vlastním zdrojům hodnocení, plakát atd. podle normalizovaného názvu.
6. Výstavy: `artmap.scrape` + `goout.exhibitions` na `EXHIBITION_DAYS` (30). Když artmap selže, drží se výstavy z minulého `program.json`.
7. Zápis `data/program.json` a `data/program.js` (`window.PROGRAM = ...`).

Chyba jednoho zdroje se jen vypíše (`! zdroj: ...`) a běh pokračuje. Tohle chování zachovej.

## Nový zdroj v `sources/`

Modul s `scrape(start: str, end: str) -> dict`, data ISO `YYYY-MM-DD`, vrací:

```python
{"cinema": {...}  # nebo "cinemas": {id: {...}} pro víc míst
 "films": {id: {...}},
 "screenings": [{...}]}
```

Přidej ho do importu a do `EXTRA_SOURCES` v `scrape.py`. Většina zdrojů používá `requests` + BeautifulSoup se stejným `UA`. ID filmů a míst z vlastních zdrojů mají prefix zdroje (`alfred-...`, `goout-...`, `artmap-...`), ČSFD ID jsou čistá čísla.

## Tvar program.json

Top-level: `generated`, `period`, `csfdUntil`, `until`, `source`, `cinemas`, `films`, `screenings`, `galleries`, `exhibitions`. Struktura je veřejné rozhraní: čte ji web i skill v `skill/artkina/`. Klíče přidávej, neměň ani nemaž.

- `cinemas[id]`: `id, slug, name, kind, address, maps, web, csfd`. `kind` je `art | local | multiplex | stage | club | music`. Sekci webu určuje `kind` místa (`sectionOf` v `index.html`): `stage` je Divadlo, `music` Koncerty, zbytek Kino. Zdroj, kde se na jednom místě míchají druhy akcí (`jlbjlt.py`, Punctum v `koncerty.py`), proto zakládá místo zvlášť pro každý druh (`jlbjlt-`, `jlbjlt-film-`, `jlbjlt-hudba-`, `punctum` a `punctum-film`). Art kina určuje množina `ART` v `scrape.py`, multiplexy regex `MULTIPLEX`.
- `films[id]`: `id, title, url, originalTitle, year, duration, genres[], countries[], directors[], actors[], rating, ratingCount, poster, plot`, volitelně `type` (`event` u divadla a akcí), `langNote`, `csfdUrl`, `v`.
- `screenings[]`: `cinema, film, date, time, lang` (`T` titulky, `D` dabing, prázdné), `is3d, hall, ticket, color` (barva hodnocení z ČSFD), volitelně `price, eng` (`true | "likely"`), `soldOut, cats[]` (`deti-rodina, legendy, seniori, divadlo-v-kine, festivaly, premiery, kino-gastro`), `src, note, program`. Seřazené podle `date, time`.
- `galleries[id]`: `id, slug, name, address, district, maps, web, lat, lng`.
- `exhibitions[]`: `id, title, gallery, organiser, start, end, artists[], curators[], url, image, text, tags[], opening, events[], forKids, fee, tickets`.

## index.html

Jeden soubor bez buildu a bez závislostí (inline CSS + JS, data z `window.PROGRAM`). Čtyři sekce `kino | divadlo | koncerty | vystavy` přes `body[data-section]` a `data-sec` atributy; sekci místa určuje `sectionOf` (divadlo `kind === "stage"`, koncerty `kind === "music"`, zbytek kino) a filtr míst ukazuje jen skupiny z `KINDS`, které do aktuální sekce patří. Stav filtrů se ukládá do localStorage (`store`) a multiplexy jsou ve výchozím stavu vypnuté. Při úpravách drž existující třídy (`.pill`, `.sel`, `.panel`, `.tag`) a vizuální jazyk.

## Konvence

- Texty v UI a commity česky.
- V textech nepoužívej em dash (—), jen tečku, čárku nebo middot (·).
- Žádné nové závislosti bez důvodu. Web zůstává statický.
