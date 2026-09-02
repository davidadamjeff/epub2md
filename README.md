# epub2md

EPUB → Markdown för att mata en LLM med en bok utan att tappa struktur — och utan att sidhänvisningar blir fel.

```bash
python3 epub2md.py bok.epub                       # skriver bok.md
python3 epub2md.py bok.epub --extract-images      # + bok-bilder/ med bokens bilder
python3 epub2md.py bok.epub -o -                  # till stdout
python3 epub2md.py *.epub                         # batch
```

Enda beroendet är `lxml` (`pip install -r requirements.txt`).

## Varför inte bara strippa taggarna

**Sidnumren följer den tryckta utgåvan.** Väl gjorda EPUB:er — särskilt talboks- och
tillgänglighetsutgåvor, t.ex. MTM:s — bär pappersbokens paginering som
`<div epub:type="pagebreak" aria-label="187"/>` på exakt rätt ställe i löptexten,
ibland mitt i ett stycke. De blir `[s. 187]` i utdata. En modell som citerar ur filen
kan då hänvisa till sidor som stämmer med tryckta boken. Konverterar man i stället till
PDF får man ett nytt sidformat och varje sidhänvisning blir fel.

Utdata verifieras mot EPUB:ens egen `page-list`: sekvensen måste bli teckenidentisk,
annars säger körningen till (`--strict` ger felkod).

**Tabeller blir tabeller.** `colspan`/`rowspan` expanderas till ett rektangulärt rutnät
och skrivs som GFM-tabell. Vanlig taggstrippning plattar en tabell till en följd av
lösryckta celler där kolumnkopplingen är borta.

**Inline-formatering bevaras.** `<strong>`/`<b>` → `**`, `<em>`/`<i>` → `*`,
`<code>` → backticks, `<br>` → radbrytning, `<pre>` → kodblock.

## Vad som mer följer med

- YAML-front matter med titel, författare, ISBN och sidantal, plus en rad som talar om
  för modellen vad `[s. N]` betyder.
- Rubriknivåer (`<h1>`–`<h6>`) → `#`–`######`, så filen går att navigera och chunka.
- Nästlade listor med indrag.
- `alt`-texter som `[BILD: ...]` — i tillgänglighetsutgåvor är de ofta riktiga
  bildbeskrivningar, inte "image1.jpg".
- `--extract-images` packar upp bilderna till en katalog bredvid utfilen och byter
  `[BILD: ...]` mot vanlig Markdown-bildlänk, `![alt](katalog/fil.jpg)`. Varje fil skrivs
  en gång även om den används flera gånger, namnkrockar får suffix, och en bild som inte
  finns i EPUB:en faller tillbaka på `[BILD: alt]`. Ange egen katalog med
  `--extract-images bilder` — utan argument blir det `<utfilens namn>-bilder/`.
- MathML med LaTeX-annotation → `[MATH: ...]`.
- Dubbletter i spine hoppas över.

## Flaggor

| Flagga | Effekt |
|---|---|
| `-o, --output` | utfil, `-` för stdout (bara med en indatafil) |
| `--no-pages` | hoppa över `[s. N]` |
| `--no-front-matter` | hoppa över YAML-huvudet |
| `--no-images` | ta inte med `[BILD: ...]` |
| `--extract-images [KAT]` | spara bilderna och länka till dem i stället |
| `--no-math` | ta inte med `[MATH: ...]` |
| `--strict` | felkod om sidmarkörerna inte matchar EPUB:ens `page-list` |

## Konventioner värda att känna till

- **`rowspan` upprepar värdet** på varje rad den spänner över, så att varje rad är
  självförklarande. **`colspan` skriver värdet i första cellen** och lämnar resten tomma,
  eftersom en rubrik som spänner hela tabellen annars upprepas i var kolumn.
- Blockelement inuti en tabellcell separeras med ` · ` i stället för att klistras ihop.
- Tabeller bredare än ~200 tecken kolumnjusteras inte — annars blir raderna tusentals
  tecken långa.
- Tillgänglighetsutgåvor har ofta syntolkande brödtext före tabeller och figurer
  ("Kolumnrubriker: …"). Den behålls; det är bokens egen text.

## Tester

```bash
python3 tests/test_epub2md.py
```

Bygger en syntetisk EPUB i en temp-katalog och kontrollerar 22 invarianter. Inga
externa filer.

## Begränsningar

- Fotnoter blir vanliga länkar/text, inte hopkopplade med sina noter.
- EPUB 2 utan `epub:type="pagebreak"` ger inga sidmarkörer (`role="doc-pagebreak"` och
  `class="page-normal"` fångas också, men saknas markörerna helt finns de inte att hämta).
- Ingen bildutvinning — bara `alt`-text.
