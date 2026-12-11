"""Tests that build a synthetic EPUB in a temp dir - no external files needed.

Run: python3 tests/test_epub2md.py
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
    <dc:title>Test Book</dc:title>
    <dc:creator>An Author</dc:creator>
    <dc:language>en</dc:language>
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
  <h1>Chapter one</h1>
  <p>Text with <strong>bold</strong> and <em>italic</em> and <code>code</code>.</p>
  <p>Line one<br/>line two.</p>
  <ul><li>Item A</li><li>Item B<ul><li>Under B</li></ul></li></ul>
  <div epub:type="pagebreak" role="doc-pagebreak" aria-label="8" id="p8"/>
  <table>
    <caption>Table 1</caption>
    <tr><th>H1</th><th>H2</th><th>H3</th></tr>
    <tr><td rowspan="2">Spans</td><td>b</td><td>c</td></tr>
    <tr><td colspan="2">wide</td></tr>
  </table>
  <p>End <img src="images/x.jpg" alt="An image"/>.</p>
  <p>Again <img src="images/x.jpg" alt="Same file"/> and <img src="missing.jpg" alt="Broken"/>.</p>
  <figure><img src="images/x.jpg" alt="Block-level figure"/><figcaption>Caption</figcaption></figure>
  <pre>  kept   spacing</pre>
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
    print(("ok   " if cond else "FAIL ") + label)
    return bool(cond)


def main():
    tmp = tempfile.mkdtemp()
    epub = os.path.join(tmp, "test.epub")
    build_epub(epub)
    r = convert(epub)
    t = r.text
    lines = t.splitlines()

    passed = [
        check("front matter first", lines[0] == "---" and "title: Test Book" in lines[1]),
        check("page markers found", r.pages == ["7", "8"]),
        check("markers match page-list", r.pages_match_nav is True),
        check("marker in running text", "[p. 7]" in t and "[p. 8]" in t),
        check("heading", "# Chapter one" in t),
        check("bold", "**bold**" in t),
        check("italic", "*italic*" in t),
        check("code", "`code`" in t),
        check("<br> gives line break", "Line one\nline two." in t),
        check("list", "- Item A" in t and "  - Under B" in t),
        check("table caption", "**Table 1**" in t),
        check("table header", any(l.startswith("| H1") for l in lines)),
        check("rowspan repeats", t.count("Spans") == 2),
        check("colspan: text in first cell, rest empty",
              any(l.startswith("| ") and "wide" in l and l.rstrip().endswith("|")
                  and l.count("|") == 4 and l.split("|")[3].strip() == "" for l in lines)),
        check("table rows equally wide",
              len({l.count("|") for l in lines if l.startswith("|") and "---" not in l}) == 1),
        check("image alt", "[IMAGE: An image]" in t),
        check("block-level image (not only inside <p>)", "[IMAGE: Block-level figure]" in t),
        check("caption kept", "Caption" in t),
        check("pre kept", "  kept   spacing" in t),
        check("spine duplicate counted once", r.documents == 1),
        check("tables counted", r.tables == 1),
    ]

    r2 = convert(epub, Options(page_markers=False, front_matter=False, images="none"))
    passed += [
        check("--no-pages", "[p. 7]" not in r2.text),
        check("--no-front-matter", not r2.text.startswith("---")),
        check("--no-images", "[IMAGE:" not in r2.text),
    ]

    img_dir = os.path.join(tmp, "out-images")
    r3 = convert(epub, Options(images="extract", image_dir=img_dir, image_href="out-images"))
    on_disk = sorted(os.listdir(img_dir)) if os.path.isdir(img_dir) else []
    passed += [
        check("image saved to disk", on_disk == ["x.jpg"]),
        check("image content unchanged",
              open(os.path.join(img_dir, "x.jpg"), "rb").read() == b"\xff\xd8\xff\xe0 jpeg-data"),
        check("markdown link with alt", "![An image](out-images/x.jpg)" in r3.text),
        check("same file written once, linked several times",
              r3.images == 1 and r3.text.count("out-images/x.jpg") == 3),
        check("missing image falls back to alt text", "[IMAGE: Broken]" in r3.text),
        check("image dir reported", r3.image_dir == img_dir),
    ]

    r4 = convert(epub, Options(page_label="s.", image_label="BILD"))
    passed += [
        check("custom page label", "[s. 7]" in r4.text and "[p. 7]" not in r4.text),
        check("custom image label", "[BILD: An image]" in r4.text),
        check("front matter names the label", '"[s. N] marks' in r4.text),
    ]

    print(f"\n{sum(passed)}/{len(passed)} passed")
    return 0 if all(passed) else 1


if __name__ == "__main__":
    raise SystemExit(main())
