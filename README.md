# epub2md

Convert an EPUB to Markdown that an LLM can read **without losing the book's structure or its page numbers**.

```bash
pip install -r requirements.txt                   # only dependency: lxml

python3 epub2md.py book.epub                      # writes book.md
python3 epub2md.py book.epub --extract-images     # + book-images/ with the book's images
python3 epub2md.py book.epub -o -                 # to stdout
python3 epub2md.py *.epub                         # batch
```

## Why not just strip the tags?

**Page numbers follow the printed edition.** Well-made EPUBs, especially accessibility and audiobook editions, carry the paper book's pagination as `<div epub:type="pagebreak" aria-label="187"/>` at exactly the right spot in the text, sometimes mid-paragraph. epub2md turns these into `[p. 187]` markers. A model quoting from the file can then cite pages that match the printed book. Converting to PDF instead gives you a new page layout, and every page reference is wrong.

The output is checked against the EPUB's own `page-list`: the sequence must match exactly, or the run tells you (`--strict` makes it an error).

**Tables stay tables.** `colspan`/`rowspan` are expanded into a rectangular grid and written as GFM tables. Plain tag stripping flattens a table into a stream of loose cells with the column relationships gone.

**Inline formatting is kept.** `<strong>`/`<b>` → `**`, `<em>`/`<i>` → `*`, `<code>` → backticks, `<br>` → line break, `<pre>` → code block.

## What else comes along

- YAML front matter with title, author, language, identifier and page count, plus a line telling the model what `[p. N]` means.
- Heading levels (`<h1>`–`<h6>` → `#`–`######`), so the file can be navigated and chunked.
- Nested lists with indentation.
- Alt text as `[IMAGE: ...]`. In accessibility editions these are often real image descriptions, not "image1.jpg".
- `--extract-images` unpacks the images into a folder next to the output file and replaces `[IMAGE: ...]` with a normal Markdown image link, `![alt](folder/file.jpg)`. Each file is written once even if used several times, name clashes get a suffix, and an image missing from the EPUB falls back to `[IMAGE: alt]`. Give your own folder with `--extract-images images`; without an argument it is `<output name>-images/`.
- MathML with a LaTeX annotation → `[MATH: ...]`.
- Duplicate spine entries are skipped.

## Options

| Option | Effect |
|---|---|
| `-o, --output` | output file, `-` for stdout (one input file only) |
| `--no-pages` | skip `[p. N]` markers |
| `--page-label TEXT` | label in page markers, e.g. `--page-label s.` gives `[s. N]` for Swedish books |
| `--no-front-matter` | skip the YAML header |
| `--no-images` | leave out `[IMAGE: ...]` |
| `--image-label TEXT` | label for alt text, e.g. `--image-label BILD` |
| `--extract-images [DIR]` | save the images and link to them instead |
| `--no-math` | leave out `[MATH: ...]` |
| `--strict` | exit with an error if the page markers don't match the EPUB's `page-list` |

## Use as a library

```python
from epub2md import Options, convert

result = convert("book.epub", Options(page_label="p.", images="alt"))
print(result.title, len(result.pages), result.pages_match_nav)
open("book.md", "w").write(result.text)
```

## Conventions worth knowing

- **`rowspan` repeats the value** on every row it spans, so each row stands on its own. **`colspan` writes the value in the first cell** and leaves the rest empty, since a heading spanning the whole table would otherwise repeat in every column.
- Block elements inside a table cell are separated by ` · ` instead of being glued together.
- Tables wider than ~200 characters are not column-aligned; otherwise rows become thousands of characters long.
- Accessibility editions often have descriptive text before tables and figures ("Column headings: …"). It is kept; it is the book's own text.
- Page labels can be Arabic or Roman numerals (`xii`, `187`). Named entries in the page-list (References, Index) are ignored in the check.

## Tests

```bash
python3 tests/test_epub2md.py
```

Builds a synthetic EPUB in a temp folder and checks 33 invariants. No external files.

## Limitations

- Footnotes become ordinary links/text, not linked to their notes.
- EPUB 2 files without page-break markup give no page markers. `epub:type="pagebreak"`, `role="doc-pagebreak"` and `class="page-normal"` are all recognized, but if the book has none, there is nothing to recover.
- DRM-protected EPUBs are not supported. Convert files you have the right to read.

## License

See [LICENSE](LICENSE).
