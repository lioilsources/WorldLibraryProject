"""First1KGreek vedle Persea: druhý kořen ve struktuře CTS/TEI, duplicity
podle work_id, stabilní `source_path` a vypnutý alias z názvu díla.

Stromy se staví v tmp_path: stačí `__cts__.xml` skupiny a díla a jedna
edice se dvěma textparty.
"""

import json
from pathlib import Path

import pytest
import yaml

import ingest_books as ib
from retrieval import build_alias_index, fold, route

REGISTRY = Path(__file__).parent.parent / "registry"

CTS_GROUP = ('<ti:textgroup xmlns:ti="http://chs.harvard.edu/xmlns/cts" urn="urn:cts:greekLit:{grp}">'
             '<ti:groupname xml:lang="eng">{author}</ti:groupname></ti:textgroup>')
CTS_WORK = ('<ti:work xmlns:ti="http://chs.harvard.edu/xmlns/cts" groupUrn="urn:cts:greekLit:{grp}" '
            'urn="urn:cts:greekLit:{grp}.{work}" xml:lang="grc"><ti:title xml:lang="eng">{title}</ti:title>'
            '<ti:edition urn="urn:cts:greekLit:{grp}.{work}.{ed}" workUrn="urn:cts:greekLit:{grp}.{work}">'
            '<ti:label xml:lang="grc">{label}</ti:label><ti:description xml:lang="eng">{desc}</ti:description>'
            '</ti:edition></ti:work>')
TEI = ('<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader/><text xml:lang="grc"><body>'
       '<div type="edition" n="urn:cts:greekLit:{grp}.{work}.{ed}">'
       '<div type="textpart" subtype="chapter" n="1"><p>{text} α</p></div>'
       '<div type="textpart" subtype="chapter" n="2"><p>{text} β</p></div>'
       '</div></body></text></TEI>')
GREEK = "ἐν ἀρχῇ ἐποίησεν ὁ θεὸς τὸν οὐρανὸν καὶ τὴν γῆν. " * 5


def add_work(root: Path, grp: str, author: str, work: str, title: str, ed: str, text: str = GREEK) -> None:
    wd = root / "greek" / "data" / grp / work
    wd.mkdir(parents=True, exist_ok=True)
    (wd.parent / "__cts__.xml").write_text(CTS_GROUP.format(grp=grp, author=author), encoding="utf-8")
    (wd / "__cts__.xml").write_text(
        CTS_WORK.format(grp=grp, work=work, title=title, ed=ed, label=title, desc=f"{title}, ed. Test"), encoding="utf-8")
    (wd / f"{grp}.{work}.{ed}.xml").write_text(TEI.format(grp=grp, work=work, ed=ed, text=text), encoding="utf-8")


@pytest.fixture
def corpora(tmp_path):
    perseus = tmp_path / "downloads" / "greek_latin" / "perseus"
    first1k = tmp_path / "elsewhere" / "first1k"            # klon mimo repo
    add_work(perseus, "tlg0086", "Aristotle", "tlg003", "Athenaion Politeia", "perseus-grc1", GREEK + "Perseus. ")
    add_work(first1k, "tlg0086", "Aristotle", "tlg003", "Athenaion Politeia", "1st1K-grc1", GREEK + "First1K. ")
    add_work(first1k, "tlg0086", "Aristotle", "tlg011", "Epistulae", "1st1K-grc1")
    add_work(first1k, "tlg0527", "Septuaginta", "tlg037", "Amos", "1st1K-grc1")
    add_work(first1k, "tlg2000", "Plotinus", "tlg001", "Enneades", "1st1K-grc1")
    return perseus, first1k


def run(corpora, out: Path, overrides: dict) -> tuple[dict, dict, list[dict]]:
    perseus, first1k = corpora
    writer = ib.Writer(out, False)
    stats = {"tei": 0, "tei_duplicate": 0}
    seen: set[str] = set()
    for corpus, root in (("perseus", perseus), ("first1k", first1k)):
        ib.ingest_perseus(root, overrides, writer, "2026-01-01T00:00:00Z", stats, set(), False, corpus, seen)
    writer.close()
    works = {w["id"]: w for w in map(json.loads, (out / "works.jsonl").read_text(encoding="utf-8").splitlines())}
    chunks = [json.loads(line) for line in (out / "books.jsonl").read_text(encoding="utf-8").splitlines()]
    return stats, works, chunks


def test_first1k_adds_works_and_perseus_wins_duplicates(corpora, tmp_path):
    stats, works, chunks = run(corpora, tmp_path / "out", {})
    assert stats == {"tei": 4, "tei_duplicate": 1}
    assert sorted(works) == ["grc.tlg0086.tlg003", "grc.tlg0086.tlg011", "grc.tlg0527.tlg037", "grc.tlg2000.tlg001"]
    dup = [c["text"] for c in chunks if c["id"].startswith("grc.tlg0086.tlg003:")]
    assert dup and all("Perseus." in t and "First1K." not in t for t in dup)


def test_source_path_does_not_depend_on_clone_location(corpora, tmp_path):
    _, works, _ = run(corpora, tmp_path / "out", {})
    assert works["grc.tlg0086.tlg003"]["source_path"] == \
        "greek_latin/perseus/greek/data/tlg0086/tlg003/tlg0086.tlg003.perseus-grc1.xml"
    assert works["grc.tlg2000.tlg001"]["source_path"] == \
        "greek_latin/first1k/greek/data/tlg2000/tlg001/tlg2000.tlg001.1st1K-grc1.xml"
    assert "elsewhere" not in json.dumps(works)


def test_title_alias_can_be_switched_off(corpora, tmp_path):
    overrides = {
        "authors": {"tlg0527": {"author_cs": "Septuaginta", "aliases": ["septuagint"], "tradition": ["judaism"],
                                "no_title_alias": True}},
        "works": {"grc.tlg0086.tlg011": {"name_cs": "Aristotelés: Listy", "no_title_alias": True},
                  "grc.tlg2000.tlg001": {"name_cs": "Plótínos: Enneady", "aliases": ["ennead"]}},
    }
    _, works, _ = run(corpora, tmp_path / "out", overrides)
    amos = works["grc.tlg0527.tlg037"]
    assert amos["aliases"] == ["septuagint"] and amos["tradition"] == ["judaism"]      # bez „Amos"
    assert not works["grc.tlg0086.tlg011"].get("aliases")                              # bez „Epistulae"
    assert works["grc.tlg2000.tlg001"]["aliases"] == ["Enneades", "ennead"]            # jinde název zůstává
    assert not any("no_title_alias" in w for w in works.values())
    # bez výjimek se chová jako dřív
    _, plain, _ = run(corpora, tmp_path / "out2", {})
    assert plain["grc.tlg0527.tlg037"]["aliases"] == ["Amos"]


def test_missing_clone_is_only_a_warning(corpora, tmp_path, capsys):
    perseus, _ = corpora
    writer = ib.Writer(None, True)
    stats = {"tei": 0, "tei_duplicate": 0}
    ib.ingest_perseus(tmp_path / "nowhere", {}, writer, "2026-01-01T00:00:00Z", stats, set(), False, "first1k", set())
    assert stats["tei"] == 0
    err = capsys.readouterr().err
    assert "first1k nenalezen" in err and "run_git_wget.sh --only=first1k" in err


# --- kurátorské výjimky a směrování -----------------------------------------------

@pytest.fixture(scope="module")
def overrides():
    return yaml.safe_load((REGISTRY / "perseus_overrides.yaml").read_text(encoding="utf-8"))


def test_septuagint_is_reached_by_its_name_only(overrides):
    lxx = {k: v for k, v in overrides["works"].items() if ".tlg0527." in k}
    assert len(lxx) == 55 and all(v["name_cs"].startswith("Septuaginta: ") for v in lxx.values())
    author = overrides["authors"]["tlg0527"]
    assert author["no_title_alias"] is True and author["tradition"] == ["judaism", "christianity"]
    # holá jména knih patří hebrejskému originálu; alias smí mít jen knihy, které hebrejská Bible nemá
    with_alias = {k.rsplit(".", 1)[1] for k, v in lxx.items() if v.get("aliases")}
    assert with_alias == {"tlg020", "tlg021", "tlg023", "tlg024", "tlg025", "tlg026", "tlg033", "tlg034",
                          "tlg035", "tlg050", "tlg052", "tlg058", "tlg059"}


def test_first1k_names_do_not_derive_generic_aliases(overrides):
    """Název s pomlčkou nebo závorkou by směrování rozdělilo na části a „O vzniku
    a zániku" či „Přísloví" by pak chytaly běžné otázky."""
    new = {k: v for k, v in overrides["works"].items()
           if k.split(".")[1] in ("tlg0527", "tlg0544", "tlg2000") or "Aristotelés: " in v.get("name_cs", "")}
    assert len(new) == 55 + 2 + 1 + 39
    keys = {k: v["name_cs"] for k, v in new.items()}
    assert not any(" — " in n or "(" in n for n in keys.values())
    index = dict(build_alias_index(keys))
    for wid, w in new.items():                          # + aliasy z registru, jak je přidává server
        for a in w.get("aliases") or []:
            index.setdefault(fold(a), ())
            index[fold(a)] = tuple(sorted(set(index[fold(a)]) | {wid}))
    index = sorted(index.items(), key=lambda kv: -len(kv[0]))
    for q in ("Co říká buddhismus o vzniku a zániku světa?", "Jaká přísloví zná čínská tradice?",
              "Jan Amos Komenský a jeho Labyrint světa", "Baruch Spinoza a jeho Etika", "Co je to fyzika?",
              "Do jaké kategorie patří Zhuangzi?", "Co učí Konfucius o vyjadřování?"):
        assert route(q, index) == [], q
    assert route("Co píše Plótínos v Enneadách o Jednu?", index) == ["grc.tlg2000.tlg001"]
    assert route("Jak pyrrhónská skepse zdržuje úsudek?", index) == ["grc.tlg0544.tlg001"]
    assert route("Co říká Sírachovec o moudrosti?", index) == ["grc.tlg0527.tlg034"]
    assert len(route("Co vyprávějí knihy Makabejské?", index)) == 4
