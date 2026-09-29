#!/usr/bin/env python3
"""epub2md - EPUB till Markdown som en LLM kan läsa utan att tappa struktur.

Tre saker som skiljer den från vanlig taggstrippning:

  * Sidbrytningar ur EPUB:en blir ``[s. N]`` i löptexten, så sidhänvisningar
    pekar på den tryckta utgåvans sidor och inte på något omsatt format.
  * Tabeller blir GFM-tabeller med colspan/rowspan expanderade till ett
    rektangulärt rutnät.
  * Fetstil, kursiv och kod bevaras som Markdown.

Kräver lxml. Se README.md.
"""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import sys
import zipfile
from urllib.parse import quote
from dataclasses import dataclass, field

from lxml import etree, html

__version__ = "1.0.0"

OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
EPUB_NS = "http://www.idpf.org/2007/ops"
NS = {"o": OPF_NS, "dc": DC_NS, "epub": EPUB_NS}

INLINE_MARKS = {
    "b": "**", "strong": "**",
    "i": "*", "em": "*",
    "code": "`", "kbd": "`", "samp": "`", "tt": "`",
}
SKIP_TAGS = {"script", "style", "head", "title", "meta", "link", "noscript", "audio", "video"}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
PRE_TAGS = {"pre"}
BLOCK_CONTAINERS = {"div", "section", "article", "aside", "figure", "nav", "header", "footer",
                    "main", "details", "blockquote"}
# Block som bryts ut ur en <li> i stället för att klistras in i punktens text.
NESTED_IN_LIST = {"ul", "ol", "table", "figure", "blockquote", "pre"}


def localname(tag) -> str:
    """'{ns}p' -> 'p'. Icke-element (kommentarer, PI) ger ''."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def squeeze(text: str) -> str:
    """Kollapsa blanksteg men behåll radbrytningar från <br>."""
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return text.strip()


# --------------------------------------------------------------------------- #
# Inline
# --------------------------------------------------------------------------- #

@dataclass
class Options:
    page_markers: bool = True
    front_matter: bool = True
    images: str = "alt"          # alt | none | extract
    image_dir: str | None = None      # dit filerna skrivs vid images="extract"
    image_href: str = ""              # sökvägsprefix som skrivs in i Markdown
    math: bool = True
    table_pad_limit: int = 200   # bredare tabeller paddas inte
    # Sätts per dokument av convert(): src -> relativ länk, eller None.
    resolve_image: object = None


def math_latex(el) -> str:
    """Plocka LaTeX ur MathML-annotation om den finns, annars läs av texten."""
    for ann in el.iter():
        if localname(ann.tag) != "annotation":
            continue
        enc = (ann.get("encoding") or "").lower()
        if "tex" in enc or "latex" in enc:
            t = (ann.text or "").strip()
            if t:
                return t
    return squeeze("".join(el.itertext()))


def image_md(el, opts: Options) -> str:
    if opts.images == "none":
        return ""
    alt = squeeze(el.get("alt") or "")
    if opts.images == "extract" and callable(opts.resolve_image):
        href = opts.resolve_image(el.get("src") or "")
        if href:
            return f"![{alt}]({href})"
    return f"[BILD: {alt}]" if alt else ""


def inline(el, opts: Options) -> str:
    """Serialisera ett element och dess barn till Markdown-inline."""
    out = []
    if el.text:
        out.append(el.text)
    for child in el:
        tag = localname(child.tag)
        if tag in SKIP_TAGS:
            pass
        elif tag == "br":
            out.append("\n")
        elif tag == "img":
            out.append(image_md(child, opts))
        elif tag == "math" and opts.math:
            latex = math_latex(child)
            out.append(f"[MATH: {latex}]" if latex else "")
        elif tag in PRE_TAGS:
            out.append("\n" + "".join(child.itertext()) + "\n")
        else:
            inner = inline(child, opts)
            mark = INLINE_MARKS.get(tag)
            if mark and inner.strip():
                lead = " " if inner[:1].isspace() else ""
                trail = " " if inner[-1:].isspace() else ""
                out.append(f"{lead}{mark}{inner.strip()}{mark}{trail}")
            else:
                out.append(inner)
        if child.tail:
            out.append(child.tail)
    return "".join(out)


# --------------------------------------------------------------------------- #
# Tabeller
# --------------------------------------------------------------------------- #

def cell_text(el, opts: Options) -> str:
    """Blockelement i en cell separeras med ' · ' i stället för att klistras ihop."""
    pieces = []
    for node in el.iter():
        if node is el:
            continue
        if localname(node.tag) in ("p", "li"):
            t = squeeze(inline(node, opts)).replace("\n", " ")
            if t:
                pieces.append(t)
    text = " · ".join(pieces) if pieces else squeeze(inline(el, opts)).replace("\n", " ")
    return text.replace("|", r"\|")


def table_grid(table, opts: Options):
    """Expandera colspan/rowspan till ett rektangulärt rutnät."""
    rows = [r for r in table.iter() if localname(r.tag) == "tr"]
    grid, pending = [], {}
    for r_i, tr in enumerate(rows):
        row, c_i = [], 0
        for cell in [c for c in tr if localname(c.tag) in ("td", "th")]:
            while (r_i, c_i) in pending:
                row.append(pending.pop((r_i, c_i)))
                c_i += 1
            text = cell_text(cell, opts)
            try:
                colspan = max(1, int(cell.get("colspan", 1)))
                rowspan = max(1, int(cell.get("rowspan", 1)))
            except ValueError:
                colspan = rowspan = 1
            for dc in range(colspan):
                row.append(text if dc == 0 else "")
                for dr in range(1, rowspan):
                    pending[(r_i + dr, c_i + dc)] = text if dc == 0 else ""
                c_i += 1
        while (r_i, c_i) in pending:
            row.append(pending.pop((r_i, c_i)))
            c_i += 1
        grid.append(row)
    width = max((len(r) for r in grid), default=0)
    return [r + [""] * (width - len(r)) for r in grid], width


def render_table(table, opts: Options) -> str:
    grid, width = table_grid(table, opts)
    if not grid or width == 0:
        return ""

    first_row = next((r for r in table.iter() if localname(r.tag) == "tr"), None)
    cells = [c for c in first_row if localname(c.tag) in ("td", "th")] if first_row is not None else []
    header_row = bool(cells) and all(localname(c.tag) == "th" for c in cells)

    head = grid[0] if header_row else [""] * width
    body = grid[1:] if header_row else grid

    widths = [max(len(r[i]) for r in grid) for i in range(width)]
    if sum(widths) + 3 * width > opts.table_pad_limit:
        widths = [0] * width   # annars blir raderna tusentals tecken långa

    def row(cells_):
        return "| " + " | ".join(c.ljust(widths[i]) for i, c in enumerate(cells_)) + " |"

    lines = []
    caption = next((c for c in table.iter() if localname(c.tag) == "caption"), None)
    if caption is not None:
        cap = squeeze(inline(caption, opts))
        if cap:
            lines.append(f"**{cap}**")
    lines.append(row(head))
    lines.append("|" + "|".join("-" * max(widths[i] + 2, 3) for i in range(width)) + "|")
    lines += [row(r) for r in body]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Block
# --------------------------------------------------------------------------- #

def render_list(el, opts: Options, depth: int) -> str:
    ordered = localname(el.tag) == "ol"
    out = []
    for i, li in enumerate([c for c in el if localname(c.tag) == "li"], 1):
        marker = f"{i}." if ordered else "-"
        nested = [c for c in li if localname(c.tag) in NESTED_IN_LIST]
        clone = html.fromstring(etree.tostring(li))
        for c in [c for c in clone if localname(c.tag) in NESTED_IN_LIST]:
            clone.remove(c)
        own = squeeze(inline(clone, opts)).replace("\n", " ")
        out.append("  " * depth + f"{marker} {own}".rstrip())
        for c in nested:
            out.append(block(c, opts, depth + 1))
    return "\n".join(x for x in out if x.strip())


def block(el, opts: Options, depth: int = 0) -> str:
    tag = localname(el.tag)
    if tag in SKIP_TAGS:
        return ""
    if tag == "table":
        return render_table(el, opts)
    if tag in ("ul", "ol"):
        return render_list(el, opts, depth)
    if tag in HEADINGS:
        text = squeeze(inline(el, opts)).replace("\n", " ")
        return f"{'#' * int(tag[1])} {text}" if text else ""
    if tag in PRE_TAGS:
        body = "".join(el.itertext()).strip("\n")
        return f"```\n{body}\n```" if body.strip() else ""
    if tag == "hr":
        return "---"
    if tag == "img":
        # Block-nivå: inline() går bara igenom barn, så elementet självt måste tas här.
        return image_md(el, opts)
    if tag == "math":
        latex = math_latex(el) if opts.math else ""
        return f"[MATH: {latex}]" if latex else ""
    if tag == "blockquote":
        inner = "\n\n".join(x for x in (block(c, opts, depth) for c in el) if x.strip())
        if not inner:
            inner = squeeze(inline(el, opts))
        return "\n".join("> " + line for line in inner.splitlines()) if inner else ""
    if tag in BLOCK_CONTAINERS:
        # Container: rendera barnen var för sig, men ta hand om lös text runt dem.
        parts = []
        if el.text and el.text.strip():
            parts.append(squeeze(el.text))
        for c in el:
            rendered = block(c, opts, depth)
            if rendered.strip():
                parts.append(rendered)
            if c.tail and c.tail.strip():
                parts.append(squeeze(c.tail))
        return "\n\n".join(parts)
    return squeeze(inline(el, opts))


# --------------------------------------------------------------------------- #
# Sidbrytningar
# --------------------------------------------------------------------------- #

def mark_pagebreaks(body) -> list[str]:
    """Byt sidbrytningselement mot '[s. N]' och returnera numren i dokumentordning."""
    found = []
    seen = set()
    candidates = body.xpath(
        './/*[@epub:type="pagebreak"] | .//*[@role="doc-pagebreak"] '
        '| .//*[contains(concat(" ", normalize-space(@class), " "), " page-normal ")]',
        namespaces={"epub": EPUB_NS},
    )
    for el in candidates:
        if id(el) in seen:
            continue
        seen.add(id(el))
        num = (el.get("aria-label") or el.get("title") or el.get("value")
               or squeeze("".join(el.itertext())))
        num = (num or "").strip()
        if not num:
            continue
        el.tag = "span"
        el.text = f" [s. {num}] "
        for child in list(el):
            el.remove(child)
        found.append(num)
    return found


def nav_page_list(zf: zipfile.ZipFile, names: list[str]) -> list[str]:
    """Sidnumren enligt EPUB:ens egen page-list (nav.xhtml eller NCX), om den finns."""
    for name in names:
        low = name.lower()
        if not low.endswith((".xhtml", ".html", ".ncx")):
            continue
        try:
            raw = zf.read(name)
        except KeyError:
            continue
        if b"page-list" in raw or b"pageList" in raw:
            try:
                root = html.fromstring(raw)
            except Exception:
                continue
            text = raw.decode("utf-8", "replace")
            idx = max(text.find("page-list"), text.find("pageList"))
            if idx < 0:
                continue
            labels = re.findall(r"<(?:a|text)[^>]*>\s*([^<]+?)\s*<", text[idx:])
            return [l for l in labels if is_page_label(l)]
    return []


_ROMAN = re.compile(r"^[ivxlcdm]+$", re.I)

def is_page_label(s: str) -> bool:
    """En sidnummer-etikett: arabisk eller romersk. Namngivna poster (References,
    Index …) och tomma räknas inte."""
    s = s.strip()
    return bool(s) and (s.isdigit() or bool(_ROMAN.match(s)))


# --------------------------------------------------------------------------- #
# Bilder
# --------------------------------------------------------------------------- #

class ImageExtractor:
    """Skriver ut refererade bilder till en katalog och ger tillbaka relativa länkar."""

    def __init__(self, zf: zipfile.ZipFile, out_dir: str, href_prefix: str):
        self.zf = zf
        self.out_dir = out_dir
        self.href_prefix = href_prefix
        self.written: dict[str, str] = {}   # zip-namn -> filnamn på disk
        self.taken: set[str] = set()
        self.doc_dir = ""

    def _unique(self, name: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9._-]", "-", posixpath.basename(name)) or "bild"
        stem, dot, ext = safe.rpartition(".")
        if not dot:
            stem, ext = safe, "img"
        candidate = f"{stem}.{ext}"
        n = 2
        while candidate.lower() in self.taken:
            candidate = f"{stem}-{n}.{ext}"
            n += 1
        self.taken.add(candidate.lower())
        return candidate

    def __call__(self, src: str) -> str | None:
        if not src or src.startswith(("http:", "https:", "data:")):
            return None
        target = posixpath.normpath(posixpath.join(self.doc_dir, src.split("#")[0]))
        if target not in self.zf.namelist():
            return None
        if target not in self.written:
            filename = self._unique(target)
            os.makedirs(self.out_dir, exist_ok=True)
            with open(os.path.join(self.out_dir, filename), "wb") as fh:
                fh.write(self.zf.read(target))
            self.written[target] = filename
        href = posixpath.join(self.href_prefix, self.written[target]) if self.href_prefix \
            else self.written[target]
        return quote(href)


# --------------------------------------------------------------------------- #
# EPUB
# --------------------------------------------------------------------------- #

@dataclass
class Result:
    text: str
    title: str = ""
    pages: list[str] = field(default_factory=list)
    nav_pages: list[str] = field(default_factory=list)
    tables: int = 0
    documents: int = 0
    images: int = 0
    image_dir: str | None = None

    @property
    def pages_match_nav(self) -> bool | None:
        if not self.nav_pages:
            return None
        # Jämför bara äkta sidnummer (arabiska/romerska); nav kan sakna namngivna
        # poster och body kan ha extra icke-numeriska markörer.
        mine = [p for p in self.pages if is_page_label(p)]
        return mine == self.nav_pages


def read_opf(zf: zipfile.ZipFile):
    container = etree.fromstring(zf.read("META-INF/container.xml"))
    rootfile = container.find(
        ".//{urn:oasis:names:tc:opendocument:xmlns:container}rootfile")
    opf_path = rootfile.get("full-path")
    return opf_path, etree.fromstring(zf.read(opf_path))


def convert(epub_path: str, opts: Options | None = None) -> Result:
    opts = opts or Options()
    zf = zipfile.ZipFile(epub_path)
    names = zf.namelist()
    opf_path, opf = read_opf(zf)
    base = posixpath.dirname(opf_path)

    manifest = {i.get("id"): i.get("href") for i in opf.findall(".//o:manifest/o:item", NS)}
    spine, seen = [], set()
    for ref in opf.findall(".//o:spine/o:itemref", NS):
        href = manifest.get(ref.get("idref"))
        if href and href not in seen:
            seen.add(href)
            spine.append(href)

    title = opf.findtext(".//dc:title", namespaces=NS) or epub_path
    creators = [e.text for e in opf.findall(".//dc:creator", namespaces=NS) if e.text]
    identifier = opf.findtext(".//dc:identifier", namespaces=NS) or ""
    source = opf.findtext(".//dc:source", namespaces=NS) or ""
    language = opf.findtext(".//dc:language", namespaces=NS) or ""

    result = Result(text="", title=title)
    extractor = None
    if opts.images == "extract" and opts.image_dir:
        extractor = ImageExtractor(zf, opts.image_dir, opts.image_href)
        opts.resolve_image = extractor
        result.image_dir = opts.image_dir
    chunks = []
    for href in spine:
        name = posixpath.normpath(posixpath.join(base, href)) if base else href
        if name not in names:
            continue
        try:
            root = html.fromstring(zf.read(name))
        except Exception:
            continue
        body = root if localname(root.tag) == "body" else root.find(".//body")
        if body is None:
            body = root
        result.documents += 1
        if extractor is not None:
            extractor.doc_dir = posixpath.dirname(name)
        result.tables += sum(1 for e in body.iter() if localname(e.tag) == "table")
        if opts.page_markers:
            result.pages += mark_pagebreaks(body)
        rendered = [block(c, opts) for c in body]
        text = "\n\n".join(x for x in rendered if x.strip())
        if text.strip():
            chunks.append(text)

    if opts.page_markers:
        result.nav_pages = nav_page_list(zf, names)
    if extractor is not None:
        result.images = len(extractor.written)
    zf.close()

    head = []
    if opts.front_matter:
        meta = ["---", f"title: {title}"]
        if creators:
            meta.append(f"author: {', '.join(creators)}")
        if language:
            meta.append(f"language: {language}")
        if identifier:
            meta.append(f"identifier: {identifier}")
        if source:
            meta.append(f"source: {source}")
        if result.pages:
            meta.append(f"print_pages: {len(result.pages)}")
            meta.append('page_markers: "[s. N] marks the start of page N in the printed '
                        'edition; cite those numbers, not positions in this file"')
        meta.append("---")
        head.append("\n".join(meta))
    head.append(f"# {title}")
    if creators:
        head.append(", ".join(creators))

    result.text = re.sub(r"\n{4,}", "\n\n\n", "\n\n".join(head + chunks)).strip() + "\n"
    return result


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="epub2md",
        description="EPUB -> Markdown med sidmarkörer, tabeller och inline-formatering.")
    p.add_argument("epub", nargs="+", help="en eller flera .epub-filer")
    p.add_argument("-o", "--output", help="utfil (endast med en indatafil; '-' = stdout)")
    p.add_argument("--no-pages", action="store_true", help="hoppa över [s. N]-markörer")
    p.add_argument("--no-front-matter", action="store_true", help="hoppa över YAML-huvudet")
    p.add_argument("--no-images", action="store_true", help="ta inte med [BILD: ...]")
    p.add_argument("--extract-images", nargs="?", const="", metavar="KATALOG",
                   help="spara bilderna och länka till dem i Markdown "
                        "(utan argument: <utfilens namn>-bilder/ bredvid utfilen)")
    p.add_argument("--no-math", action="store_true", help="ta inte med [MATH: ...]")
    p.add_argument("--strict", action="store_true",
                   help="avsluta med felkod om sidmarkörerna inte matchar EPUB:ens page-list")
    p.add_argument("--version", action="version", version=f"epub2md {__version__}")
    args = p.parse_args(argv)

    if args.output and len(args.epub) > 1:
        p.error("-o kan bara användas med en indatafil")

    if args.no_images and args.extract_images is not None:
        p.error("--no-images och --extract-images går inte ihop")

    status = 0
    for path in args.epub:
        out = args.output or re.sub(r"\.epub$", "", path, flags=re.I) + ".md"

        opts = Options(
            page_markers=not args.no_pages,
            front_matter=not args.no_front_matter,
            images="none" if args.no_images else "alt",
            math=not args.no_math,
        )
        if args.extract_images is not None:
            if out == "-" and not args.extract_images:
                p.error("--extract-images kräver en katalog när utdata går till stdout")
            out_dir = os.path.dirname(os.path.abspath(out)) if out != "-" else os.getcwd()
            if args.extract_images:
                opts.image_dir = os.path.abspath(args.extract_images)
                opts.image_href = os.path.relpath(opts.image_dir, out_dir).replace(os.sep, "/")
            else:
                name = os.path.basename(out)
                name = name[:-3] if name.endswith(".md") else name
                opts.image_dir = os.path.join(out_dir, f"{name}-bilder")
                opts.image_href = f"{name}-bilder"
            opts.images = "extract"

        result = convert(path, opts)
        if out == "-":
            sys.stdout.write(result.text)
        else:
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(result.text)

        match = result.pages_match_nav
        note = {True: "matchar page-list", False: "MATCHAR INTE page-list", None: "ingen page-list"}[match]
        extra = f", {result.images} bilder -> {result.image_dir}" if result.image_dir else ""
        print(f"{out}: {len(result.text)} tecken, {result.documents} dokument, "
              f"{result.tables} tabeller, {len(result.pages)} sidmarkörer ({note}){extra}",
              file=sys.stderr)
        if match is False:
            missing = sorted(set(result.nav_pages) - set(result.pages), key=str)
            if missing:
                print(f"  saknade sidor: {', '.join(missing[:20])}"
                      f"{' ...' if len(missing) > 20 else ''}", file=sys.stderr)
            if args.strict:
                status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
