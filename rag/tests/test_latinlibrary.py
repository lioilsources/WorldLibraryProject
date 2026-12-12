"""Adaptér The Latin Library a směrování dotazů na Descarta a Spinozu.

Vzorky HTML jsou výřezy ze zdroje v obou podobách značkování: novější
stránky Meditací (`<p class=pagehead>`, odstavce zalomené po řádcích) a starší
stránky Etiky (`<CENTER>`, neuzavřené `<P>`, bajty rozbitého kódování).
"""

from pathlib import Path

import pytest

import ingest_books as ib
import sources
from retrieval import build_alias_index, fold, route, route_traditions, scope_for_traditions, work_traditions
from sources import latinlibrary as ll

REGISTRY = Path(__file__).parent.parent / "registry"
DESCARTES = "Meditationes de prima philosophia"
SPINOZA = "Ethica ordine geometrico demonstrata"

NEW_MARKUP = b"""<html>
	<head>
		<title>
			Descartes: Meditatio I
		</title>
		<link rel="StyleSheet" href="http://www.thelatinlibrary.com/latinlibrary.css">
	</head>

<body>

<p class=pagehead>De iis quae in dubium revocari possunt
</p>

<p class=border></P>

<p><a name="1"></A>1. Animadverti</A> jam ante aliquot annos qu&agrave;m multa, ineunte aetate, falsa pro
veris admiserim, &amp; qu&agrave;m dubia sint quaecunque istis postea
superextruxi; hodie mentem curis [18] omnibus exsolvi.
</p>

<p>

<a name="l2">2. Ad hoc</A> autem non erit necesse, ut omnes esse falsas ostendam.
</p>
<p class=border></P>
<p>
<table border=0 cellspacing=15 cellpadding=0 align=CENTER>
<tr>
	<td><a href="/des.html">Descartes</A>
	<td><a href="/neo.html">Neo-Latin</A>
	<td><a href="/index.html">The Latin Library</A>
	<td><a href="/classics.html">The Classics Page</A>
</TABLE>
</p>
</BODY>
</HTML>
"""

OLD_MARKUP = b"""<HTML><HEAD>
<TITLE>Spinoza: Ethica III</TITLE>
</HEAD>
<BODY BACKGROUND="back4.jpg" BGCOLOR="#FFFFFF">
<BASEFONT SIZE="4">
<BR>
<CENTER><FONT SIZE=5>SPINOZAE ETHICA
<BR>
ORDINE GEOMETRICO DEMONSTRATA
<BR>
ET IN QUINQUE PARTES DISTINCTA</CENTER>
<P>
<HR>
<HR>
<FONT Size=4><CENTER><P><B>PARS TERTIA</B><P><B>DE ORIGINE ET NATURA AFFECTUUM</B></CENTER><P>
Plerique qui de affectibus scripserunt, notandum est I\x83 veram rei definitionem.<P><B>DEFINITIONES<P>I</B>. Causam
ad&aelig;quatam appello eam cujus effectus potest clare percipi.<P><B>XXVII.</B> P\x99nitentia est tristitia.<P>
Finis terti&aelig; partis<HR>
<HR>
<CENTER><TABLE  BORDER=0 CELLSPACING=15 CELLPADDING=0>
<TR>
	<TD><A HREF="neo.html">Neo-Latin</A>
	<TD><a href="index.html">The Latin Library</A>
	<TD><a href="classics.html">The Classics Homepage</A>
</TABLE></CENTER>
</BODY>
</HTML>
"""


def test_paragraphs_join_wrapped_lines_and_drop_navigation():
    paras = ll.paragraphs(NEW_MARKUP)
    assert paras == [
        "De iis quae in dubium revocari possunt",
        "1. Animadverti jam ante aliquot annos quàm multa, ineunte aetate, falsa pro veris admiserim, "
        "& quàm dubia sint quaecunque istis postea superextruxi; hodie mentem curis [18] omnibus exsolvi.",
        "2. Ad hoc autem non erit necesse, ut omnes esse falsas ostendam.",
    ]


def test_paragraphs_old_markup_and_broken_bytes():
    paras = ll.paragraphs(OLD_MARKUP)
    assert paras[0] == "SPINOZAE ETHICA\nORDINE GEOMETRICO DEMONSTRATA\nET IN QUINQUE PARTES DISTINCTA"   # <br> zůstává
    assert paras[1:3] == ["PARS TERTIA", "DE ORIGINE ET NATURA AFFECTUUM"]
    assert "notandum est I° veram rei definitionem." in paras[3]
    assert "I. Causam adæquatam appello eam cujus effectus potest clare percipi." in paras
    assert "XXVII. Pœnitentia est tristitia." in paras
    assert paras[-1] == "Finis tertiæ partis"
    assert not any("Latin Library" in p or "Classics" in p for p in paras)


@pytest.fixture
def two_page_work(monkeypatch):
    monkeypatch.setitem(ll.WORKS, "sample", {
        "title": "Auctor: Opus (1700)", "index": "opus.html", "start": r"^(PARS\s|De iis)",
        "pages": [("opus1.html", "praefatio", "Meditatio I. De iis quae in dubium revocari possunt"),
                  ("opus3.html", "3", "Pars tertia. De origine et natura affectuum")],
    })
    return "sample"


def test_to_txt_and_extract_round_trip(two_page_work, tmp_path):
    txt = ll.to_txt(two_page_work, [NEW_MARKUP, OLD_MARKUP])
    head = txt.splitlines()[:2]
    assert head[0] == "# Auctor: Opus (1700) — The Latin Library, https://www.thelatinlibrary.com/opus.html"
    assert all(line.startswith("# ") for line in head)
    assert "SPINOZAE ETHICA" not in txt                    # titul díla před `start` pryč
    f = tmp_path / "sample.txt"
    f.write_text(txt, encoding="utf-8")
    chs = ll.extract(f, {"source": {"adapter": "latinlibrary"}})
    assert [(c.ref, c.heading) for c in chs] == [
        ("praefatio", "Meditatio I. De iis quae in dubium revocari possunt"),   # klíč z tabulky, ne pořadí
        ("3", "Pars tertia. De origine et natura affectuum"),
    ]
    stale = tmp_path / "stale" / "sample.txt"
    stale.parent.mkdir()
    stale.write_text(txt.replace("## Pars tertia.", "## Pars quarta."), encoding="utf-8")
    with pytest.raises(ValueError, match="není v tabulce WORKS"):
        ll.extract(stale)
    assert chs[0].text.startswith("De iis quae in dubium revocari possunt\n\n1. Animadverti jam ante")
    assert chs[1].text.startswith("PARS TERTIA\n\nDE ORIGINE ET NATURA AFFECTUUM\n\nPlerique")
    assert chs[1].text.endswith("Finis tertiæ partis")


def test_to_txt_rejects_wrong_input(two_page_work):
    with pytest.raises(ValueError, match="čekám 2 stránek"):
        ll.to_txt(two_page_work, [NEW_MARKUP])
    with pytest.raises(ValueError, match="nemá odstavec"):
        ll.to_txt(two_page_work, [NEW_MARKUP, b"<html><body><p>Nihil.</p></body></html>"])


def test_extract_rejects_broken_txt(tmp_path):
    f = tmp_path / "x.txt"
    f.write_text("# hlavička\ntext bez kapitoly\n## Pars prima\n\nTextus.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="text před první kapitolou"):
        ll.extract(f)
    f.write_text("# hlavička\n\n## Pars prima\n\n## Pars secunda\n\nTextus.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="je prázdná"):
        ll.extract(f)
    f.write_text("# jen hlavička\n", encoding="utf-8")
    with pytest.raises(ValueError, match="žádná kapitola"):
        ll.extract(f)


def test_adapter_is_registered_and_cleaned():
    assert sources.get("latinlibrary") is ll and ll.CLEAN is True


# --- registr a směrování --------------------------------------------------------

@pytest.fixture(scope="module")
def works():
    return ib.load_works(REGISTRY)


@pytest.fixture(scope="module")
def index(works):
    """Index aliasů nad celým registrem, složený jako v server._build_alias_index_pg:
    kurátorská tabulka + názvy z katalogu + aliasy a autoři z registru."""
    legacy = {wid: w.get("work_legacy") or w["title"] for wid, w in works.items()}
    merged = {a: set(ws) for a, ws in build_alias_index({legacy[wid]: w.get("name_cs") for wid, w in works.items()})}
    for wid, w in works.items():
        extra = [a for a in w.get("aliases") or [] if len(a) >= 3]
        if w.get("author_cs") and len(w["author_cs"]) >= 4:
            extra.append(w["author_cs"])
        for a in extra:
            merged.setdefault(fold(a), set()).add(legacy[wid])
    return sorted(((a, tuple(sorted(ws))) for a, ws in merged.items()), key=lambda kv: -len(kv[0]))


def test_registry_entries(works):
    for wid, path in (("lat.descartes.meditationes", "descartes_meditationes.txt"),
                      ("lat.spinoza.ethica", "spinoza_ethica.txt")):
        w = works[wid]
        assert w["path"] == f"european_philosophy/latin/{path}"
        assert w["source"] == {"adapter": "latinlibrary"} and "chapters" not in w
        assert (w["group"], w["lang_original"], w["lang_corpus"]) == ("european_philosophy", "lat", "lat")
        assert work_traditions(w["group"], w["tradition"]) == ("early_modern",)
        assert Path(path).stem in ll.WORKS


@pytest.mark.parametrize("query, expected", [
    ("Jak Descartes dospívá k jistotě vlastní existence?", [DESCARTES]),
    ("Co tvrdí Descartovy Meditace o Bohu?", [DESCARTES]),
    ("Shrň druhou z Meditací o první filozofii.", [DESCARTES]),
    ("V Meditacích o první filosofii se pochybuje o smyslech.", [DESCARTES]),
    ("Co je karteziánský dualismus?", [DESCARTES]),
    ("Kde se v knihovně píše cogito?", [DESCARTES]),
    ("Jak Spinoza v Etice definuje substanci?", [SPINOZA]),
    ("Spinozova Etika, část první", [SPINOZA]),
    ("Ethica ordine geometrico demonstrata", [SPINOZA]),
    ("Srovnej Descarta a Spinozu v pojetí substance.", [DESCARTES, SPINOZA]),
])
def test_queries_route_to_the_work(index, query, expected):
    assert route(query, index) == sorted(expected)


@pytest.mark.parametrize("query", [
    "Je meditace jen rutina?",
    "Jaká je etika buddhismu?",
    "Co říká Aristotelés v Etice Níkomachově?",
    "Chci latinský originál Aeneidy.",
    "Jak se meditovalo ve starověké Indii?",
])
def test_common_words_do_not_route_here(index, query):
    assert not {DESCARTES, SPINOZA} & set(route(query, index))


def test_tradition_separates_them_from_german_idealism():
    scope = {
        "lat.descartes.meditationes": ("european_philosophy", work_traditions("european_philosophy", ["early_modern"])),
        "lat.spinoza.ethica": ("european_philosophy", work_traditions("european_philosophy", ["early_modern"])),
        "de.hegel_werke03": ("european_philosophy", work_traditions("european_philosophy")),
    }
    assert scope_for_traditions(route_traditions("Jak německý idealismus chápe ducha?"), scope) == (
        ["de.hegel_werke03"], [])
    assert scope_for_traditions(route_traditions("Co učí racionalisté o substanci?"), scope) == (
        ["lat.descartes.meditationes", "lat.spinoza.ethica"], [])
    assert scope_for_traditions(route_traditions("Co řeší raně novověké myšlení?"), scope) == (
        ["lat.descartes.meditationes", "lat.spinoza.ethica"], [])
    # „novověká filosofie" je i Kant a Hegel: tradice se sjednocují, vyjde celá skupina
    for q in ("Co řeší novověká filosofie?", "v novověké filozofii", "s novověkou filosofií",
              "Co řeší raně novověká filosofie?"):
        assert scope_for_traditions(route_traditions(q), scope) == ([], ["european_philosophy"])


# --- texty v downloads (jen když je vytažené LFS) -------------------------------

def _real(name: str) -> Path | None:
    f = Path(__file__).parent.parent.parent / "downloads" / "european_philosophy" / "latin" / name
    if not f.exists() or f.read_bytes().startswith(b"version https://git-lfs"):
        return None
    return f


@pytest.mark.parametrize("name, chapters, first, last", [
    ("descartes_meditationes.txt", 9, "Epistola dedicatoria",
     "Meditatio VI. De rerum materialium existentia, et reali mentis a corpore distinctione"),
    ("spinoza_ethica.txt", 5, "Pars prima. De Deo", "Pars quinta. De potentia intellectus, seu de libertate humana"),
])
def test_corpus_files_have_expected_chapters(name, chapters, first, last):
    f = _real(name)
    if f is None:
        pytest.skip("text není vytažený z LFS")
    chs = ll.extract(f)
    assert len(chs) == chapters and (chs[0].heading, chs[-1].heading) == (first, last)
    assert [c.ref for c in chs] == [ref for _path, ref, _heading in ll.WORKS[f.stem]["pages"]]
    text = "\n".join(c.text for c in chs)
    assert "Latin Library" not in text and "Classics" not in text
    assert "\x83" not in text and "\x99" not in text and "ƒ" not in text and "™" not in text
