"""GRETIL (Göttingen Register of Electronic Texts in Indian Languages),
zrcadlo github.com/INDOLOGY/GRETIL-mirror. Sanskrt v IAST, věrně zdroji.

Dva formáty, volí je `source.format` v registru:

`tei` — soubory `corpustei/sa_*.xml`. Kapitola = `div` s typem
`source.chapter_div` (Rgvéda: `sūkta`), ref = čísla `n` předků a kapitoly
bez úvodních nul (`1.1`), nadpis z typů a čísel (`maṇḍala 1, sūkta 1`).
Strofa (`lg`) = řádek textu, verše (`l`) spojené mezerou, na konci číslo
strofy (`‖ 3`). `<orig>` nese védské přízvuky jako samostatné kombinující
znaky; `source.strip_orig: true` je vynechá (LLM i embedding pracují
s nepřízvučným IAST, fulltext je stejně skládá).

`mbh` — Mahábhárata v kritické edici BORI. TEI v GRETIL není, jen HTML
`1_sanskr/2_epic/mbh/mbh_NN_u.htm`; `fetch` z něj vybere kritický text do
TXT `parva,adhjája.verš+pád<TAB>text`. Vynechá hvězdičkové pasáže (`*`)
a dodatky (`@`) — ty v kritickém textu nejsou. Řádek bez písmene pádu je
uvozovací věta mluvčího (`arjuna uvāca`) a jde na vlastní řádek. Kapitola =
adhjája, ref = číslo adhjáje, strofa na řádek s číslem na konci.

Licence: TEI GRETIL je CC BY-NC-SA 4.0 (hlavička `availability`).
Mahábhárata: elektronický text © Bhandarkar Oriental Research Institute,
Pune 1999, GRETIL ji šíří „jen pro referenční účely". Obojí patří do
`edition` v registru.

Stažení (zrcadlo do $UPSTREAM_DIR, výběr do downloads):
    python3 -m sources.gretil fetch-mbh ../downloads/sanskrit/mahabharata/gretil
    python3 -m sources.gretil fetch-tei sa_Rgveda-edAufrecht ../downloads/sanskrit/vedy/gretil
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

from lxml import etree

from sources import Chapter

CLEAN = False            # IAST věrně zdroji; clean_text by sahal na interpunkci
TEI_NS = "http://www.tei-c.org/ns/1.0"
NS = {"t": TEI_NS}
REPO = "https://github.com/INDOLOGY/GRETIL-mirror"
ROOT = "gretil.sub.uni-goettingen.de/gretil"
MBH_DIR = f"{ROOT}/1_sanskr/2_epic/mbh"
TEI_DIR = f"{ROOT}/corpustei"

# 01,001.003b*0018_01<TAB>text<BR>   (kniha 10 má místo tabulátoru '<>')
MBH_LINE = re.compile(r"^(\d{2}),(\d{3})\.(\d{3})([A-Za-z]*)(\S*?)(?:\t|<>)(.*?)(?:<BR>)?\s*$")


def _num(s: str) -> str:
    return s.lstrip("0") or "0"


# --- Mahábhárata --------------------------------------------------------------

def mbh_lines(html: str):
    """Řádky kritického textu z HTML GRETIL: (parva, adhjája, verš, pád, text)."""
    for raw in html.splitlines():
        m = MBH_LINE.match(raw)
        if not m:
            continue
        parva, adh, verse, pada, extra, text = m.groups()
        if extra:                     # *0018_01 hvězdičková pasáž, @121_0032 dodatek
            continue
        text = re.sub(r"<[^>]+>", "", text).strip()
        if text:
            yield int(parva), int(adh), int(verse), pada, text


def extract_mbh(file: Path) -> list[Chapter]:
    chapters: dict[int, list[tuple[int, str, str]]] = {}
    for line in file.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        ref, text = line.split("\t", 1)
        m = re.match(r"^\d{2},(\d{3})\.(\d{3})([A-Za-z]*)$", ref)
        if not m:
            raise ValueError(f"{file}: nečitelný řádek {line[:60]!r}")
        chapters.setdefault(int(m.group(1)), []).append((int(m.group(2)), m.group(3), text))
    out = []
    for adh in sorted(chapters):
        rows, cur, buf = [], None, []
        for verse, pada, text in chapters[adh]:
            if not pada:                       # mluvčí: samostatný řádek
                if buf:
                    rows.append(" ".join(buf) + f" ‖ {cur}")
                    buf, cur = [], None
                rows.append(text)
                continue
            if verse != cur and buf:
                rows.append(" ".join(buf) + f" ‖ {cur}")
                buf = []
            cur = verse
            buf.append(text)
        if buf:
            rows.append(" ".join(buf) + f" ‖ {cur}")
        out.append(Chapter(ref=str(adh), heading=f"adhyāya {adh}", text=nfc("\n".join(rows))))
    return out


# --- TEI ----------------------------------------------------------------------

def _text(el, strip_orig: bool) -> str:
    parts = []

    def walk(e):
        tag = etree.QName(e).localname if isinstance(e.tag, str) else None
        if tag == "orig" and strip_orig:
            if e.tail:
                parts.append(e.tail)
            return
        if e.text and tag is not None:
            parts.append(e.text)
        for c in e:
            walk(c)
        if e.tail and e is not el:
            parts.append(e.tail)

    walk(el)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def _rows(lgs, strip_orig: bool) -> list[str]:
    """Strofa na řádek, číslo strofy (poslední část xml:id) na konci."""
    rows = []
    for lg in lgs:
        line = " ".join(v for v in (_text(l, strip_orig) for l in lg.iter(f"{{{TEI_NS}}}l")) if v)
        n = (lg.get(XML_ID) or "").rsplit(".", 1)[-1]
        if line and n.isdigit():
            # zdroj má vlastní dandu (`||`) → číslo za ni, jinak `‖ N`
            rows.append(f"{line} {_num(n)}" if line.endswith(("||", "॥")) else f"{line} ‖ {_num(n)}")
        elif line:
            rows.append(line)
    return rows


def extract_tei(file: Path, src: dict) -> list[Chapter]:
    """Kapitoly z GRETIL TEI. Dvě cesty podle registru:

    chapter_div: sūkta           kapitola = div toho typu (Rgvéda)
    select: {type: kāṇḍa, n: 1}  jen tenhle div (jedno dílo z víceknižního souboru)
    chapter_id_re: '^R_\\d+\\.(\\d+)\\.'
                                 kapitola = skupina strof podle čísla v xml:id
                                 (Rámájana: sarga je jen v id, ne jako div)
    chapter_name: sarga          nadpis kapitoly při chapter_id_re
    """
    strip_orig = bool(src.get("strip_orig"))
    # GRETIL místy opakuje xml:id (Rámájana 5.15.24cd); id nepotřebujeme unikátní
    parser = etree.XMLParser(collect_ids=False, huge_tree=True)
    root = etree.parse(str(file), parser).getroot().find(".//t:body", NS)
    sel = src.get("select")
    if sel:
        root = next((d for d in root.iter(f"{{{TEI_NS}}}div")
                     if d.get("type") == sel.get("type") and _num(d.get("n") or "") == _num(str(sel.get("n")))),
                    None)
        if root is None:
            raise ValueError(f"{file}: div {sel} nenalezen")

    out = []
    if src.get("chapter_id_re"):
        rx = re.compile(src["chapter_id_re"])
        groups: dict[int, list] = {}
        for lg in root.iter(f"{{{TEI_NS}}}lg"):
            m = rx.search(lg.get(XML_ID) or "")
            if not m:
                raise ValueError(f"{file}: xml:id {lg.get(XML_ID)!r} neodpovídá chapter_id_re")
            groups.setdefault(int(m.group(1)), []).append(lg)
        name = src.get("chapter_name", "kapitola")
        for n in sorted(groups):
            out.append(Chapter(ref=str(n), heading=f"{name} {n}",
                               text=nfc("\n".join(_rows(groups[n], strip_orig)))))
        return out

    chapter_div = src.get("chapter_div")
    if not chapter_div:
        raise ValueError(f"{file}: GRETIL TEI potřebuje source.chapter_div nebo chapter_id_re")
    for div in root.iter(f"{{{TEI_NS}}}div"):
        if div.get("type") != chapter_div:
            continue
        chain = [d for d in reversed(list(div.iterancestors(f"{{{TEI_NS}}}div"))) if d.get("n")] + [div]
        ref = ".".join(_num(d.get("n")) for d in chain)
        heading = ", ".join(f"{d.get('type')} {_num(d.get('n'))}" for d in chain)
        rows = _rows(div.iter(f"{{{TEI_NS}}}lg"), strip_orig)
        if rows:
            out.append(Chapter(ref=ref, heading=heading, text=nfc("\n".join(rows))))
    if not out:
        raise ValueError(f"{file}: žádný div type={chapter_div!r}")
    return out


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def extract(file: Path, entry: dict | None = None) -> list[Chapter]:
    src = (entry or {}).get("source") or {}
    fmt = src.get("format") or ("tei" if file.suffix == ".xml" else "mbh")
    if fmt == "mbh":
        return extract_mbh(file)
    if fmt == "tei":
        return extract_tei(file, src)
    raise ValueError(f"neznámý formát GRETIL: {fmt}")


# --- stažení ------------------------------------------------------------------

def mirror(upstream: Path, paths: list[str]) -> tuple[Path, str]:
    """Řídký mělký klon zrcadla jen s danými cestami; vrátí (klon, SHA)."""
    clone = upstream / "GRETIL-mirror"
    if not (clone / ".git").exists():
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", "--depth", "1",
                        REPO, str(clone)], check=True)
    subprocess.run(["git", "-C", str(clone), "sparse-checkout", "set", "--no-cone", *paths], check=True)
    subprocess.run(["git", "-C", str(clone), "checkout", "-q"], check=True)
    sha = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], check=True,
                         capture_output=True, text=True).stdout.strip()
    return clone, sha


def fetch_mbh(dest: Path, upstream: Path) -> str:
    clone, sha = mirror(upstream, [f"/{MBH_DIR}/mbh_*_u.htm"])
    dest.mkdir(parents=True, exist_ok=True)
    for n in range(1, 19):
        html = (clone / MBH_DIR / f"mbh_{n:02d}_u.htm").read_text(encoding="utf-8")
        (dest / f"mbh_{n:02d}.txt").write_text(mbh_txt(html, n, sha), encoding="utf-8")
    return sha


def mbh_txt(html: str, n: int, sha: str) -> str:
    """HTML jedné parvy → TXT kritického textu s hlavičkou o původu."""
    rows = [f"{p:02d},{a:03d}.{v:03d}{pada}\t{t}" for p, a, v, pada, t in mbh_lines(html)]
    head = [f"# Mahābhārata, parvan {n} — kritická edice BORI, z GRETIL ({REPO} @ {sha[:12]})",
            "# Electronic text (C) Bhandarkar Oriental Research Institute, Pune, India, 1999;",
            "# entered by Muneo Tokunaga et al., revised by John Smith, Cambridge, et al.",
            "# jen kritický text: bez hvězdičkových pasáží (*) a dodatků (@)"]
    return "\n".join(head + rows) + "\n"


def split_tei(src: Path, div_type: str, dest: Path) -> list[Path]:
    """Víceknižní TEI → soubor na každý div daného typu (`<name>_<n>.xml`):
    celá hlavička zůstane, v body jen ten jeden div. Registr pak drží
    pravidlo „jedna cesta = jedno dílo" (Rámájana: kánda)."""
    parser = etree.XMLParser(collect_ids=False, huge_tree=True)
    tree = etree.parse(str(src), parser)
    body = tree.getroot().find(".//t:body", NS)
    parts = [d for d in body.iter(f"{{{TEI_NS}}}div") if d.get("type") == div_type]
    if not parts:
        raise ValueError(f"{src}: žádný div type={div_type!r}")
    out = []
    for part in parts:
        doc = etree.parse(str(src), parser)
        b = doc.getroot().find(".//t:body", NS)
        for child in list(b):
            b.remove(child)
        b.append(part.__copy__())
        f = dest / f"{src.stem}_{_num(part.get('n'))}.xml"
        doc.write(str(f), encoding="utf-8", xml_declaration=True)
        out.append(f)
    return out


def fetch_tei(name: str, dest: Path, upstream: Path, split: str | None = None) -> str:
    clone, sha = mirror(upstream, [f"/{TEI_DIR}/{name}.xml"])
    dest.mkdir(parents=True, exist_ok=True)
    if split:
        split_tei(clone / TEI_DIR / f"{name}.xml", split, dest)
    else:
        shutil.copy2(clone / TEI_DIR / f"{name}.xml", dest / f"{name}.xml")
    return sha


def main() -> int:
    p = argparse.ArgumentParser(description="GRETIL: stažení do downloads/ a statistika kapitol")
    up = Path(os.environ.get("UPSTREAM_DIR", Path.home() / "wlp-upstream"))
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("fetch-mbh")
    m.add_argument("dest", type=Path)
    t = sub.add_parser("fetch-tei")
    t.add_argument("name", help="např. sa_Rgveda-edAufrecht")
    t.add_argument("dest", type=Path)
    t.add_argument("--split", metavar="DIV_TYPE", help="soubor na každý div typu (Rámájana: kāṇḍa)")
    s = sub.add_parser("stats")
    s.add_argument("file", type=Path)
    s.add_argument("--chapter-div")
    s.add_argument("--strip-orig", action="store_true")
    args = p.parse_args()
    if args.cmd == "fetch-mbh":
        print(f"GRETIL-mirror {fetch_mbh(args.dest, up)}")
        return 0
    if args.cmd == "fetch-tei":
        print(f"GRETIL-mirror {fetch_tei(args.name, args.dest, up, args.split)}")
        return 0
    chs = extract(args.file, {"source": {"chapter_div": args.chapter_div, "strip_orig": args.strip_orig}})
    for c in chs[:5] + chs[-2:]:
        print(f"{c.ref:>8} {len(c.text):>7}  {c.heading}")
    print(f"kapitol {len(chs)}, znaků {sum(len(c.text) for c in chs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
