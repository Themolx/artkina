---
name: artkina
description: Aktuální program pražských artových kin, divadel, artových koncertů a výstav z webu artkina (themolx.github.io/artkina). Použij, kdykoli se uživatel ptá, co dávají v kině, divadle nebo galerii v Praze, kdy a kde běží konkrétní film, co je dnes / zítra / o víkendu, co je dobře hodnocené, v angličtině, pro děti, kde jsou vernisáže nebo výstavy zdarma. Triggery: "co dávají", "co v kině", "kam do kina", "program Světozor / Aero / Oko / Evald / Lucerna / Pilotů", "kdy hrajou", "do divadla", "koncert", "experimentální hudba", "jazz", "Punctum", "vernisáž", "výstava", "artkina".
---

# artkina

Data jsou jeden JSON (`program.json`), který GitHub Action obnovuje 3× denně. Neposílej ho celý do kontextu. Vždy se ptej přes skript, ten vrací jen pár řádků textu.

```bash
python3 ~/.claude/skills/artkina/scripts/artkina.py <příkaz> [volby]
```

Skript potřebuje jen Python 3.9+ bez balíčků. Data stáhne z `https://themolx.github.io/artkina/data/program.json` a hodinu drží v `~/.cache/artkina/`. Volba `--refresh` vynutí nové stažení. `--file cesta.json` použije místní soubor.

Data starší než 3 dny skript odmítne hláškou `STARÁ DATA`. Kopie `data/program.json` v repu je starý snapshot, jako záloha za web se nehodí. Když web není dostupný, řekni to uživateli a program si nedomýšlej ani neber z kopie. `--stara` je jen pro práci na kódu.

## Příkazy

| Příkaz | K čemu |
|---|---|
| `info` | kdy se data generovala, jaký mají rozsah dní, kolik je míst a výstav |
| `program` | projekce a představení, seskupené po dnech |
| `film NÁZEV` | detail filmu z ČSFD (režie, země, děj, hodnocení) + všechny nadcházející termíny |
| `mista` | seznam kin nebo divadel s počtem termínů a adresou |
| `vystavy` | výstavy v galeriích, vernisáže |

### program

- `--date`: `dnes` (výchozí), `zitra`, `vikend`, `tyden`, den v týdnu (`Pá`, `sobota`), `2026-12-03`, `3.12.`
- `--days N`: kolik dní od `--date` (výchozí 1)
- `--from 18:00`, `--to 21:00`: časové okno začátku
- `--section kino|divadlo|koncerty|vse`: výchozí `kino`. Divadlo jsou místa s `kind=stage`, koncerty (artové: experiment, soudobá hudba, elektronika, jazz) místa s `kind=music`.
- `--kind art,local,club,stage,music,multiplex`: bez této volby se berou všechna místa kromě multiplexů (stejně jako na webu). Když se uživatel ptá na CineStar nebo Cinema City, použij `--cinema` nebo `--kind multiplex`.
- `--cinema TEXT` (lze opakovat): část názvu, bez diakritiky stačí (`oko`, `svetozor`, `pilotu`, `evald`)
- `--film`, `--genre`, `--country`: podřetězec, diakritika se ignoruje
- `--min-rating 70`: hodnocení z ČSFD v %. Filmy bez hodnocení (většina divadla) vypadnou.
- `--eng`: v angličtině nebo s anglickými titulky (`ENG?` = pravděpodobně)
- `--subs`: jen s titulky
- `--cat deti-rodina|legendy|seniori|divadlo-v-kine|festivaly|premiery|kino-gastro`
- `--include-past`: i dnešní projekce, které už začaly (jinak se skrývají)
- `--links`: přidá odkaz na vstupenky. Použij ho, když uživatel chce jít nebo koupit lístek.
- `--limit N`: výchozí 80 řádků

### vystavy

`--query TEXT` (název, anotace, štítky, autoři, galerie), `--district "Praha 7"`, `--gallery`, `--artist`, `--free`, `--openings` (vernisáže v příštích 14 dnech), `--ending N` (končí do N dní), `--long` (i anotace), `--limit`.

## Příklady

```bash
# Co dnes večer v artových kinech, dobře hodnocené
artkina.py program --from 18:00 --min-rating 75
# Víkend v Aeru a Světozoru s odkazy na lístky
artkina.py program --date vikend --cinema aero --cinema svetozor --links
# Kde a kdy běží konkrétní film
artkina.py film "cizinec"
# Divadlo v pátek po 19:00
artkina.py program --date pa --section divadlo --from 19:00
# Něco pro anglicky mluvící návštěvu tenhle týden
artkina.py program --date tyden --eng --min-rating 70
# Vernisáže a výstavy zdarma v Holešovicích
artkina.py vystavy --openings
artkina.py vystavy --free --district "praha 7"
```

## Jak odpovídat

- Nejdřív zužuj filtrem, ne čtením dlouhého výpisu. Když skript napíše `(+N dalších ...)`, přidej filtr (čas, kino, hodnocení) nebo se zeptej, co uživatele zajímá.
- Odpovídej stručně: čas, kino, film, hodnocení, titulky nebo ENG, cena. Při doporučení vyber pár tipů a řekni proč (hodnocení, režisér, žánr). Detail k tipu najdeš přes `film`.
- Datum ber z výstupu skriptu (počítá v Europe/Prague), nehádej den v týdnu.
- Rozsah dat: vlastní zdroje a kinokinokino sahají zhruba 60 dní dopředu, multiplexy a část kin z ČSFD jen asi týden (`info` a hlavička `program` řeknou do kdy). Když na vzdálené datum nic není, řekni to takhle, ne že se nic nehraje.
- `VYPRODÁNO` zmiň vždy.
- Zdroj dat je web artkina. Když uživatel chce prohlížet sám, pošli https://themolx.github.io/artkina/
