"""perseus_tei: aparát, škrty a poznámky zmizí z textu všechny a výsledek
nezávisí na pořadí značek v `_DROP_TAGS` (dřív na PYTHONHASHSEED)."""

import pytest

import perseus_tei as pt

TEI = ('<TEI xmlns="http://www.tei-c.org/ns/1.0"><teiHeader/><text xml:lang="lat"><body>'
       '<div type="edition"><div type="textpart" subtype="chapter" n="1"><p>{body}</p></div></div>'
       '</body></text></TEI>')

# poznámka v poznámce a škrt ve škrtu dřív ukončily průchod: „n3" a „semper"
# (Cicero, Pro Sestio 140) pak v textu zůstaly
BODY = ('alpha <note>n1 <note>n2</note> n1b</note> beta <note>n3</note> gamma '
        '<del>d1 <del>d2</del></del> delta <del>semper<note>secl. Hermann</note></del> ipse populus')
CLEAN = "alpha beta gamma delta ipse populus"


def chapter_text(tmp_path, body: str) -> str:
    f = tmp_path / "phi0474.phi022.perseus-lat2.xml"
    f.write_text(TEI.format(body=body), encoding="utf-8")
    chapters, _ = pt.extract(f)
    assert len(chapters) == 1
    return " ".join(chapters[0].text.split())


def test_nested_notes_and_deletions_are_all_removed(tmp_path):
    assert chapter_text(tmp_path, BODY) == CLEAN


@pytest.mark.parametrize("first", [("note", "del"), ("del", "note")])
def test_result_does_not_depend_on_tag_order(tmp_path, monkeypatch, first):
    rest = [t for t in sorted(pt._DROP_TAGS) if t not in first]
    for order in (list(first) + rest, rest + list(first)):
        monkeypatch.setattr(pt, "_DROP_TAGS", order)
        assert chapter_text(tmp_path, BODY) == CLEAN


def test_text_after_removed_element_is_kept(tmp_path):
    assert chapter_text(tmp_path, 'a<note>x</note> b <del>y</del>c <app><rdg>z</rdg></app> d') == "a b c d"
