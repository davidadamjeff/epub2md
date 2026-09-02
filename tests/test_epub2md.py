"""Tester som bygger en syntetisk EPUB i minnet - inga externa filer behövs.

Kör: python3 tests/test_epub2md.py
"""

import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from epub2md import Options, convert  # noqa: E402

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="EPUB/package.opf"
    media-type="application/oebps-package+xml"/></rootfiles>
</container>"""

OPF = """<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Testboken</dc:title>
    <dc:creator>A Författare</dc:creator>
    <dc:language>sv</dc:language>
    <dc:identifier id="id">test-1</dc:identifier>
  </metadata>
  <manifest>
    <item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
  </manifest>
  <spine><itemref idref="c1"/><itemref idref="c1"/></spine>
</package>"""

CHAPTER = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<body>
  <div epub:type="pagebreak" role="doc-pagebreak" aria-label="7" id="p7"/>
  <h1>Kapitel ett</h1>
  <p>Text med <strong>fetstil</strong> och <em>kursiv</em> och <code>kod</code>.</p>
  <p>Rad ett<br/>rad två.</p>
  <ul><li>Punkt A</li><li>Punkt B<ul><li>Under B</li></ul></li></ul>
  <div epub:type="pagebreak" role="doc-pagebreak" aria-label="8" id="p8"/>
  <table>
    <caption>Tabell 1</caption>
    <tr><th>H1</th><th>H2</th><th>H3</th></tr>
    <tr><td rowspan="2">Spänner</td><td>b</td><td>c</td></tr>
    <tr><td colspan="2">bred</td></tr>
  </table>
  <p>Slut <img src="images/x.jpg" alt="En bild"/>.</p>
  <p>Igen <img src="images/x.jpg" alt="Samma fil"/> och <img src="saknas.jpg" alt="Trasig"/>.</p>
  <figure><img src="images/x.jpg" alt="Figur på blocknivå"/><figcaption>Bildtext</figcaption></figure>
  <pre>  bevarat   mellanrum</pre>
</body></html>"""

NAV = """<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<body><nav epub:type="page-list"><ol>
  <li><a href="c1.xhtml#p7">7</a></li>
  <li><a href="c1.xhtml#p8">8</a></li>
</ol></nav></body></html>"""


def build_epub(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("EPUB/package.opf", OPF)
        z.writestr("EPUB/c1.xhtml", CHAPTER)
        z.writestr("EPUB/nav.xhtml", NAV)
        z.writestr("EPUB/images/x.jpg", b"\xff\xd8\xff\xe0 jpeg-data")


def check(label, cond):
    print(("ok   " if cond else "FEL  ") + label)
    return bool(cond)


def main():
    tmp = tempfile.mkdtemp()
    epub = os.path.join(tmp, "test.epub")
    build_epub(epub)
    r = convert(epub)
    t = r.text
    lines = t.splitlines()

    passed = [
        check("front matter först", lines[0] == "---" and "title: Testboken" in lines[1]),
        check("sidmarkörer hittade", r.pages == ["7", "8"]),
        check("markörer matchar page-list", r.pages_match_nav is True),
        check("markör i löptexten", "[s. 7]" in t and "[s. 8]" in t),
        check("rubrik", "# Kapitel ett" in t),
        check("fetstil", "**fetstil**" in t),
        check("kursiv", "*kursiv*" in t),
        check("kod", "`kod`" in t),
        check("<br> ger radbrytning", "Rad ett\nrad två." in t),
        check("lista", "- Punkt A" in t and "  - Under B" in t),
        check("tabellrubrik", "**Tabell 1**" in t),
        check("tabellhuvud", any(l.startswith("| H1") for l in lines)),
        check("rowspan upprepas", t.count("Spänner") == 2),
        check("colspan: text i första cellen, resten tom",
              any(l.startswith("| ") and "bred" in l and l.rstrip().endswith("|")
                  and l.count("|") == 4 and l.split("|")[3].strip() == "" for l in lines)),
        check("tabellrader lika breda",
              len({l.count("|") for l in lines if l.startswith("|") and "---" not in l}) == 1),
        check("bild-alt", "[BILD: En bild]" in t),
        check("bild på blocknivå (inte bara inuti <p>)", "[BILD: Figur på blocknivå]" in t),
        check("bildtext följer med", "Bildtext" in t),
        check("pre bevarat", "  bevarat   mellanrum" in t),
        check("dubblett i spine räknas en gång", r.documents == 1),
        check("tabeller räknade", r.tables == 1),
    ]

    r2 = convert(epub, Options(page_markers=False, front_matter=False, images="none"))
    passed += [
        check("--no-pages", "[s. 7]" not in r2.text),
        check("--no-front-matter", not r2.text.startswith("---")),
        check("--no-images", "[BILD:" not in r2.text),
    ]

    img_dir = os.path.join(tmp, "ut-bilder")
    r3 = convert(epub, Options(images="extract", image_dir=img_dir, image_href="ut-bilder"))
    on_disk = sorted(os.listdir(img_dir)) if os.path.isdir(img_dir) else []
    passed += [
        check("bild sparad på disk", on_disk == ["x.jpg"]),
        check("bildens innehåll oförändrat",
              open(os.path.join(img_dir, "x.jpg"), "rb").read() == b"\xff\xd8\xff\xe0 jpeg-data"),
        check("markdown-länk med alt", "![En bild](ut-bilder/x.jpg)" in r3.text),
        check("samma fil skrivs en gång, länkas flera",
              r3.images == 1 and r3.text.count("ut-bilder/x.jpg") == 3),
        check("saknad bild faller tillbaka på alt-text", "[BILD: Trasig]" in r3.text),
        check("bildkatalog rapporterad", r3.image_dir == img_dir),
    ]

    print(f"\n{sum(passed)}/{len(passed)} godkända")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
