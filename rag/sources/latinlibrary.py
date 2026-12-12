"""The Latin Library (thelatinlibrary.com): novolatinská filozofie v prostém
HTML, jedna stránka = jedna část díla (Meditatio I, Pars prima).

`fetch` stáhne stránky díla do $UPSTREAM_DIR/latinlibrary/ (co tam už leží,
znovu nestahuje) a složí z nich jeden TXT do downloads:

    # hlavička o původu
    ## Meditatio I. De iis quae in dubium revocari possunt

    odstavec

    odstavec

Kapitola = stránka zdroje (`## nadpis`). Nadpisy i citační klíče kapitol jsou
kurátorské (tabulka `WORKS`): stránky je nesou jen zčásti a každá jinak. Klíč
je číslo části, jak ji jmenuje čtenář („třetí meditace" = `3`, ne pořadí
stránky); úvodní texty Meditací mají klíč slovem (`epistola`). TXT se jmenuje
`<dílo>.txt`, podle toho `extract` najde klíče v tabulce.
Odstavec zdroje (`<p>`) = odstavec TXT; konce řádků uvnitř odstavce jsou jen
zalomení HTML a mizí, `<br>` zůstává. Pryč jde navigace webu (tabulka odkazů
v patě) a u Etiky titul díla, který se opakuje v záhlaví každé stránky.

Pravopis zdroje zůstává (quàm, vitâ, æ, &, čísla stran v hranatých
závorkách). Opravují se jen dva bajty rozbitého kódování ve stránkách Etiky:
0x83 za římskou číslicí → ° (I°, II° = primo, secundo), 0x99 → œ (pœnitentia);
tak je zdroj sám píše na ostatních stránkách.

Zdroj neuvádí, z kterého tisku texty přepsal. Web nemá licenci; píše, že
texty jsou volná díla a slouží k osobnímu a vzdělávacímu užití. Obě díla
jsou volná (1641, 1677).

Stažení:
    python3 -m sources.latinlibrary fetch descartes_meditationes ../downloads/european_philosophy/latin
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
import urllib.request
from pathlib import Path

import lxml.html

from sources import Chapter

CLEAN = True
BASE = "https://www.thelatinlibrary.com/"
USER_AGENT = "corpus-fetch/1.0"    # výchozí jméno klienta urllibu web odmítá (HTTP 465)
BLOCK_TAGS = {"p", "div", "center", "table", "tr", "td", "hr", "h1", "h2", "h3", "h4", "blockquote"}
DROP_TAGS = {"table", "script", "style", "head"}
BR = "\x00"                       # <br>, dokud se nesrovnají mezery
MOJIBAKE = {"\x83": "°", "\x99": "œ"}

# dílo → titul do hlavičky, rozcestník na webu, stránky (cesta, ref, nadpis kapitoly);
# `start`: odstavce před prvním, který vzoru vyhovuje, jsou opakovaný titul díla
WORKS: dict[str, dict] = {
    "descartes_meditationes": {
        "title": "René Descartes: Meditationes de prima philosophia (1641)",
        "index": "des.html",
        "pages": [
            ("descartes/des.ep.shtml", "epistola", "Epistola dedicatoria"),
            ("descartes/des.pr.shtml", "praefatio", "Praefatio ad lectorem"),
            ("descartes/des.syn.shtml", "synopsis", "Synopsis sex sequentium meditationum"),
            ("descartes/des.med1.shtml", "1", "Meditatio I. De iis quae in dubium revocari possunt"),
            ("descartes/des.med2.shtml", "2", "Meditatio II. De natura mentis humanae: quod ipsa sit notior quam corpus"),
            ("descartes/des.med3.shtml", "3", "Meditatio III. De Deo, quod existat"),
            ("descartes/des.med4.shtml", "4", "Meditatio IV. De vero et falso"),
            ("descartes/des.med5.shtml", "5", "Meditatio V. De essentia rerum materialium; et iterum de Deo, quod existat"),
            ("descartes/des.med6.shtml", "6",
             "Meditatio VI. De rerum materialium existentia, et reali mentis a corpore distinctione"),
        ],
    },
    "spinoza_ethica": {
        "title": "Benedictus de Spinoza: Ethica ordine geometrico demonstrata (1677)",
        "index": "spinoza.html",
        "start": r"^PARS\s",
        "pages": [
            ("spinoza.ethica1.html", "1", "Pars prima. De Deo"),
            ("spinoza.ethica2.html", "2", "Pars secunda. De natura et origine mentis"),
            ("spinoza.ethica3.html", "3", "Pars tertia. De origine et natura affectuum"),
            ("spinoza.ethica4.html", "4", "Pars quarta. De servitute humana, seu de affectuum viribus"),
            ("spinoza.ethica5.html", "5", "Pars quinta. De potentia intellectus, seu de libertate humana"),
        ],
    },
}


def paragraphs(html: bytes) -> list[str]:
    """Stránka → odstavce textu v pořadí dokumentu, bez navigace webu."""
    # stránky nemají deklaraci kódování; latin-1 projde každý bajt a entity
    # (&aelig;, &agrave;) rozvede až parser
    doc = lxml.html.fromstring(html.decode("latin-1"))
    body = doc.find(".//body")
    if body is None:
        raise ValueError("stránka nemá <body>")
    out: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in "".join(buf).split(BR)]
        text = "\n".join(ln for ln in lines if ln)
        buf.clear()
        if text:
            out.append(unicodedata.normalize("NFC", text))

    def walk(el) -> None:
        if not isinstance(el.tag, str) or el.tag in DROP_TAGS:    # komentář, navigace
            return
        block = el.tag in BLOCK_TAGS
        if block:
            flush()
        if el.tag == "br":
            buf.append(BR)
        if el.text:
            buf.append(el.text)
        for child in el:
            walk(child)
            if child.tail:
                buf.append(child.tail)
        if block:
            flush()

    walk(body)
    flush()
    return [p.translate(str.maketrans(MOJIBAKE)) for p in out]


def to_txt(work: str, pages: list[bytes]) -> str:
    """Stránky díla (v pořadí `WORKS[work]["pages"]`) → TXT s hlavičkou a `## ` kapitolami."""
    spec = WORKS[work]
    if len(pages) != len(spec["pages"]):
        raise ValueError(f"{work}: čekám {len(spec['pages'])} stránek, je jich {len(pages)}")
    start = re.compile(spec["start"]) if spec.get("start") else None
    out = [f"# {spec['title']} — The Latin Library, {BASE}{spec['index']}",
           "# převod z HTML: odstavec zdroje = odstavec, bez navigace webu; '## ' = část díla (stránka zdroje)"]
    for (path, _ref, heading), html in zip(spec["pages"], pages):
        paras = paragraphs(html)
        if start:
            first = next((i for i, p in enumerate(paras) if start.match(p)), None)
            if first is None:
                raise ValueError(f"{work}: {path} nemá odstavec podle {spec['start']!r}")
            paras = paras[first:]
        if not paras:
            raise ValueError(f"{work}: {path} je bez textu")
        out += ["", f"## {heading}", "", "\n\n".join(paras)]
    return "\n".join(out) + "\n"


def extract(file: Path, entry: dict | None = None) -> list[Chapter]:
    chapters: list[tuple[str, list[str]]] = []
    for n, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("## "):
            chapters.append((line[3:].strip(), []))
        elif chapters:
            chapters[-1][1].append(line)
        elif line.strip() and not line.startswith("#"):
            raise ValueError(f"{file}: řádek {n}: text před první kapitolou")
    spec = WORKS.get(file.stem)
    refs = {heading: ref for _path, ref, heading in spec["pages"]} if spec else None
    out = []
    for i, (heading, lines) in enumerate(chapters, 1):
        text = "\n".join(lines).strip()
        if not text:
            raise ValueError(f"{file}: kapitola {heading!r} je prázdná")
        if refs is not None and heading not in refs:
            raise ValueError(f"{file}: kapitola {heading!r} není v tabulce WORKS (zastaralý TXT?)")
        out.append(Chapter(ref=refs[heading] if refs else str(i), heading=heading, text=text))
    if not out:
        raise ValueError(f"{file}: žádná kapitola ('## nadpis')")
    return out


# --- stažení ------------------------------------------------------------------

def fetch(work: str, dest: Path, upstream: Path) -> Path:
    cache = upstream / "latinlibrary"
    cache.mkdir(parents=True, exist_ok=True)
    pages = []
    for path, _ref, _heading in WORKS[work]["pages"]:
        f = cache / Path(path).name
        if not f.exists():
            req = urllib.request.Request(BASE + path, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r:
                f.write_bytes(r.read())
        pages.append(f.read_bytes())
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / f"{work}.txt"
    out.write_text(to_txt(work, pages), encoding="utf-8")
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="sources.latinlibrary",
                                description="The Latin Library: stažení díla do downloads/ a statistika kapitol")
    up = Path(os.environ.get("UPSTREAM_DIR", Path.home() / "wlp-upstream"))
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("work", choices=sorted(WORKS))
    f.add_argument("dest", type=Path)
    s = sub.add_parser("stats")
    s.add_argument("file", type=Path)
    args = p.parse_args(argv)
    file = fetch(args.work, args.dest, up) if args.cmd == "fetch" else args.file
    chs = extract(file)
    for c in chs:
        print(f"{c.ref:>3} {len(c.text):>7}  {c.heading}")
    print(f"kapitol {len(chs)}, znaků {sum(len(c.text) for c in chs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
