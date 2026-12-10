"""Deutsches Textarchiv (deutschestextarchiv.de): první vydání německých
filozofů v TEI P5 (DTA-Basisformat).

V registru je `path` jeden TEI soubor díla:

    source: {adapter: dta, id: kant_rvernunft_1781}

Kapitoly: `div` z `<front>` a `<body>` (zadní rejstříky a errata ne).
Dílo má hluboký a nevyrovnaný strom (Kritika čistého rozumu má části
o 600 tisících znaků vedle paragrafů o tisíci), takže kapitola není pevná
úroveň: `div` delší než `max_chars` (výchozí 60 000) se rozpadne na své
pod-`div`y, kratší zůstane celý. Text, který u rozpadlého `div`u stojí před
prvním pod-`div`em (úvod oddílu), je kapitola sama za sebe s jeho nadpisem.
`ref` je pořadí v cestě stromem ('3.2.1'), `heading` nadpis `div`u.

Text: živá záhlaví a kustody (`<fw>`), značky stránek a obsah (`div`
typu contents) pryč. Slova rozdělená na konci řádku (`beſchaͤff-<lb/>tigte`)
se spojí. Poznámky pod čarou zůstávají v textu v hranatých závorkách.
U `<choice>` se bere oprava (`corr`) a rozvedená zkratka (`expan`).

Pravopis prvního vydání zůstává (Critik, Freyheit); `glyphs` (výchozí ano)
převede jen tiskové znaky, které by jinak rozbily fulltext a embedding:
dlouhé ſ → s, nadepsané e (aͤ, oͤ, uͤ) → ä, ö, ü, r rotunda ꝛ → r.

Stažení (hromadný balík DTA → výběr do downloads, balík do $UPSTREAM_DIR):
    python3 -m sources.dta fetch ../downloads/european_philosophy/kant/dta kant_rvernunft_1781 …
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

from lxml import etree

from sources import Chapter

CLEAN = False
T = "{http://www.tei-c.org/ns/1.0}"
BUNDLE = "dta_komplett_wissenschaft_2026-02-10"
BUNDLE_URL = f"https://www.deutschestextarchiv.de/media/download/{BUNDLE}.zip"
MAX_CHARS = 60_000
TYPE_LABELS = {"dedication": "Zueignung", "preface": "Vorrede"}   # div bez <head>
SKIP_TYPES = {"contents", "corrigenda", "index", "advertisement"}
DROP_TAGS = {T + "fw", T + "pb", T + "figure", T + "gap", T + "sic", T + "abbr", T + "orig"}
BLOCK_TAGS = {T + "p", T + "head", T + "lg", T + "l", T + "item", T + "list", T + "table",
              T + "row", T + "quote", T + "closer", T + "opener", T + "salute", T + "signed",
              T + "trailer", T + "byline", T + "dateline", T + "argument", T + "epigraph"}
GLYPHS = str.maketrans({"ſ": "s", "ꝛ": "r"})
E_ABOVE = re.compile("([aouAOU])ͤ")
UMLAUT = {"a": "ä", "o": "ö", "u": "ü", "A": "Ä", "O": "Ö", "U": "Ü"}
LB = "\x00"                           # konec řádku zdroje, dokud se nerozhodne o spojení
BR = "\x01"                           # hranice bloku (odstavec, nadpis, verš)
HYPHEN_BREAK = re.compile(r"([\w\u0364])[-¬]\s*(?:" + LB + r"\s*„?\s*)+(?=\w)")


def _render(el, out: list[str]) -> None:
    """Text elementu do `out`; bloky oddělí značka BR, řádky zdroje LB."""
    tag = el.tag if isinstance(el.tag, str) else ""
    if tag in DROP_TAGS or (tag == T + "div"):
        return
    if tag == T + "lb":
        out.append(LB)
    elif tag == T + "note":
        out.append(" [")
        if el.text:
            out.append(el.text)
        for c in el:
            _render(c, out)
            if c.tail:
                out.append(c.tail)
        out.append("] ")
        return
    else:
        if tag in BLOCK_TAGS:
            out.append(BR)
        if el.text:
            out.append(el.text)
        for c in el:
            _render(c, out)
            if c.tail:
                out.append(c.tail)
        if tag in BLOCK_TAGS:
            out.append(BR)


def _finish(raw: str, glyphs: bool) -> str:
    # bílé znaky zdroje (i jeho konce řádků) nic neznamenají, strukturu nesou LB a BR
    text = re.sub(r"\s+", " ", raw)
    text = HYPHEN_BREAK.sub(r"\1", text).replace(LB, " ").replace(BR, "\n")
    if glyphs:
        text = E_ABOVE.sub(lambda m: UMLAUT[m.group(1)], text.translate(GLYPHS))
    lines = (re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.split("\n"))
    return "\n".join(ln for ln in lines if ln)


def _own_text(div, glyphs: bool, skip_head: bool = False) -> str:
    """Text `div`u bez vnořených `div`ů (ty jsou samostatné kapitoly)."""
    out: list[str] = []
    if div.text:
        out.append(div.text)
    for c in div:
        if c.tag == T + "div" or (skip_head and c.tag == T + "head"):
            continue
        _render(c, out)
        if c.tail:
            out.append(c.tail)
    return _finish("".join(out), glyphs)


def _full_text(div, glyphs: bool) -> str:
    """Text celého `div`u včetně pod-`div`ů v pořadí dokumentu."""
    out: list[str] = []

    def walk(e):
        if e.text:
            out.append(e.text)
        for c in e:
            if c.tag == T + "div":
                if c.get("type") not in SKIP_TYPES:
                    out.append(BR)
                    walk(c)
                    out.append(BR)
            else:
                _render(c, out)
            if c.tail:
                out.append(c.tail)

    walk(div)
    return _finish("".join(out), glyphs)


def _heading(div, glyphs: bool) -> str:
    h = div.find(T + "head")
    if h is None:
        return ""
    out: list[str] = []
    _render(h, out)
    return _finish("".join(out), glyphs).replace("\n", " ")  # víceřádkový nadpis


def _divs(parent):
    return [c for c in parent if c.tag == T + "div" and c.get("type") not in SKIP_TYPES]


def extract(file: Path, entry: dict) -> list[Chapter]:
    src = entry.get("source") or {}
    glyphs = src.get("glyphs", True)
    max_chars = int(src.get("max_chars", MAX_CHARS))
    root = etree.parse(str(file), etree.XMLParser(huge_tree=True)).getroot()
    text_el = root.find(f".//{T}text")
    chapters: list[Chapter] = []

    def emit(div, ref: str, level: int, parent_ref: str | None, parent_head: str):
        head = _heading(div, glyphs) or TYPE_LABELS.get(div.get("type", "")) or parent_head
        kids = _divs(div)
        size = len("".join(div.itertext()))
        if not kids or size <= max_chars:
            body = _full_text(div, glyphs)
            if body:
                chapters.append(Chapter(ref, head or f"Abschnitt {ref}", body, level, parent_ref))
            return
        intro = _own_text(div, glyphs, skip_head=True)
        if intro:
            chapters.append(Chapter(f"{ref}.0", head or f"Abschnitt {ref}", intro, level + 1, ref))
        for i, k in enumerate(kids, 1):
            emit(k, f"{ref}.{i}", level + 1, ref, head)

    n = 0
    for part in ("front", "body"):
        el = text_el.find(T + part) if text_el is not None else None
        if el is None:
            continue
        for div in _divs(el):
            n += 1
            emit(div, str(n), 1, None, "")
    if not chapters:
        raise ValueError(f"{file}: v TEI není žádný div s textem")
    return chapters


# --- stažení -----------------------------------------------------------------


def fetch(dest: Path, ids: list[str]) -> list[Path]:
    """Vybraná díla z hromadného balíku DTA (Wissenschaft) do `dest`."""
    cache = Path(os.environ.get("UPSTREAM_DIR", Path.home() / "wlp-upstream")) / "dta"
    cache.mkdir(parents=True, exist_ok=True)
    zpath = cache / f"{BUNDLE}.zip"
    if not zpath.exists():
        print(f"stahuji {BUNDLE_URL} …", file=sys.stderr)
        urllib.request.urlretrieve(BUNDLE_URL, zpath)
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    with zipfile.ZipFile(zpath) as z:
        for wid in ids:
            name = f"{BUNDLE}/{wid}.TEI-P5.xml"
            target = dest / f"{wid}.TEI-P5.xml"
            target.write_bytes(z.read(name))
            out.append(target)
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="sources.dta")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="vybraná díla z balíku DTA do downloads")
    f.add_argument("dest", type=Path)
    f.add_argument("ids", nargs="+")
    s = sub.add_parser("stats", help="kapitoly a velikost díla")
    s.add_argument("file", type=Path)
    s.add_argument("--max-chars", type=int, default=MAX_CHARS)
    a = p.parse_args(argv)
    if a.cmd == "fetch":
        for t in fetch(a.dest, a.ids):
            print(t)
    else:
        chs = extract(a.file, {"source": {"max_chars": a.max_chars}})
        sizes = sorted(len(c.text) for c in chs)
        print(f"{a.file.name}: {len(chs)} kapitol, {sum(sizes)} znaků, "
              f"medián {sizes[len(sizes) // 2]}, max {sizes[-1]}")
        for c in chs:
            print(f"  {c.ref:10} {len(c.text):7}  {c.heading[:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
