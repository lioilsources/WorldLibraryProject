"""Adaptéry zdrojů (rag/sources) a registr po souborech (works.d).

Fixture tests/fixtures/tanzil je doslovný výřez z Tanzilu: Fátiha celá,
z ostatních súr první dvě áje, licenční blok, metadata prvních tří súr.
"""

import json
import unicodedata
from pathlib import Path

import pytest

import ingest_books as ib
import sources
from sources import tanzil

FIX = Path(__file__).parent / "fixtures" / "tanzil"
QURAN = FIX / "quran-uthmani.txt"


def test_tanzil_chapters_are_suras():
    chs = tanzil.extract(QURAN)
    assert len(chs) == 114
    assert [c.ref for c in chs] == [str(i) for i in range(1, 115)]
    assert chs[0].heading == "Súra 1 — الفاتحة (Al-Faatiha)"
    assert chs[113].heading == "Súra 114"           # bez metadat jen číslo
    assert len(chs[0].text.split("\n")) == 7


def test_tanzil_text_is_verbatim_with_aya_markers():
    chs = tanzil.extract(QURAN)
    src = [line.split("|", 2)[2] for line in QURAN.read_text(encoding="utf-8").splitlines()
           if line[:1].isdigit()]
    lines = [ln for c in chs for ln in c.text.split("\n")]
    assert len(lines) == len(src)
    for out, orig in zip(lines, src):
        body, marker = out.rsplit(" ﴿", 1)
        assert body == orig                        # licence: text se nemění
        assert marker.endswith("﴾")
    assert chs[0].text.split("\n")[6].endswith("﴿٧﴾")
    assert "PLEASE DO NOT REMOVE" not in "".join(c.text for c in chs)


def test_tanzil_rejects_broken_input(tmp_path):
    bad = tmp_path / "q.txt"
    bad.write_text("1|1|a\n1|3|b\n", encoding="utf-8")
    with pytest.raises(ValueError):
        tanzil.extract(bad)
    bad.write_text("1|1|a\nnesmysl\n", encoding="utf-8")
    with pytest.raises(ValueError):
        tanzil.extract(bad)


def test_unknown_adapter():
    with pytest.raises(KeyError):
        sources.get("nic")
    assert sources.get("tanzil").CLEAN is False


def test_ingest_adapter_skips_clean_and_chunks_by_sura(tmp_path):
    entry = {"id": "ar.quran", "group": "islam", "title": "القرآن", "lang_original": "ar",
             "lang_corpus": "ar", "tradition": ["islam"], "source": {"adapter": "tanzil"}}
    writer = ib.Writer(tmp_path, stats_only=False)
    stats = {"adapter": 0}
    st = ib.ingest_adapter(QURAN, Path("islam/quran/quran-uthmani.txt"), entry, writer, "t", stats)
    writer.close()
    assert stats["adapter"] == 1 and st["chapters"] == 114
    chunks = [json.loads(x) for x in (tmp_path / "books.jsonl").read_text(encoding="utf-8").splitlines()]
    work = json.loads((tmp_path / "works.jsonl").read_text(encoding="utf-8"))
    assert work["tradition"] == ["islam"]
    assert chunks[0]["id"] == "ar.quran:0001:0000" and chunks[0]["lang"] == "ar"
    # chunk nekříží súru a nese vokalizaci beze změny
    assert all(c["chapter_id"].startswith("ar.quran:") for c in chunks)
    first = QURAN.read_text(encoding="utf-8").split("\n")[0].split("|", 2)[2]
    assert chunks[0]["text"].startswith(unicodedata.normalize("NFC", first))
    assert unicodedata.is_normalized("NFC", chunks[0]["text"])


def test_works_d_is_merged_and_duplicates_fail(tmp_path):
    (tmp_path / "works.yaml").write_text("a.x:\n  path: a/x.txt\n", encoding="utf-8")
    (tmp_path / "works.d").mkdir()
    (tmp_path / "works.d" / "islam.yaml").write_text("ar.q:\n  path: islam/q.txt\n", encoding="utf-8")
    assert set(ib.load_works(tmp_path)) == {"a.x", "ar.q"}
    (tmp_path / "works.d" / "zz.yaml").write_text("a.x:\n  path: b.txt\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ib.load_works(tmp_path)


def test_registry_has_quran_via_adapter():
    works = ib.load_works(Path(__file__).parent.parent / "registry")
    q = works["ar.quran"]
    assert q["source"]["adapter"] == "tanzil" and q["lang_corpus"] == "ar"


# --- Kanripo ------------------------------------------------------------------

from sources import kanripo  # noqa: E402

KR = Path(__file__).parent / "fixtures" / "kanripo"


def test_kanripo_tls_chapters_from_org_headings():
    chs = kanripo.extract(KR / "tls")
    assert [(c.ref, c.heading) for c in chs] == [("1", "逍遙遊第一"), ("2", "齊物論第二")]
    first = chs[0].text
    assert first.startswith("北冥有魚，其名為鯤。鯤之大，不知其幾千里也。")
    assert "¶" not in first and "<pb:" not in first and "#" not in first
    # řádky odstavce spojené bez mezer, odstavce na řádek
    assert " " not in first and "\n" in first


def test_kanripo_strips_interlinear_notes():
    chs = kanripo.extract(KR / "nanhua")            # bez nadpisů → kapitola na svazek
    assert [c.ref for c in chs] == ["1"]
    text = chs[0].text
    assert "北⬤有魚其名爲鯤鯤之大不知其幾千里" in text
    assert "郭象" in text                           # titulková řádka zůstává, komentář ne
    assert "(" not in text and "音義曰" not in text and "司馬彪" not in text
    kept = kanripo.extract(KR / "nanhua", {"source": {"strip_notes": False}})[0].text
    assert "音義曰" in kept


def test_kanripo_chapter_and_drop_regex():
    src = {"chapter_re": "^　　[^　]+第[一二三四五六七八九十]+$",
           "drop_re": "^(欽定四庫全書|　*墨子卷)"}
    chs = kanripo.extract(KR / "mozi", {"source": src})
    assert [(c.ref, c.heading) for c in chs] == [("1", "親士第一")]
    assert chs[0].text.startswith("入國而不存其士則亡國矣")
    assert "四庫" not in chs[0].text


def test_adapter_dir_files_are_not_ingested_twice():
    entries = [{"id": "zh.x", "path": "chinese/kanripo/KR1", "source": {"adapter": "kanripo"}},
               {"id": "zh.y", "path": "chinese/y.txt"}]
    prefixes = ib.adapter_dirs(entries)
    assert "chinese/kanripo/KR1/KR1_001.txt".startswith(prefixes)
    assert not "chinese/kanripo/KR10/KR10_001.txt".startswith(prefixes)


# --- GRETIL -------------------------------------------------------------------

from sources import gretil  # noqa: E402

GR = Path(__file__).parent / "fixtures" / "gretil"


def test_gretil_mbh_keeps_only_critical_text():
    html = (GR / "mbh_sample_u.htm").read_text(encoding="utf-8")
    rows = list(gretil.mbh_lines(html))
    texts = [r[4] for r in rows]
    # hvězdičkové pasáže (*) a dodatky (@), i ve formátu knihy 10 s '<>'
    assert not any("dhanyo vo 'smy" in t or "dadāha bhagavān" in t or "...." in t for t in texts)
    # kniha 10 má místo tabulátoru '<>' a do textu se dostane
    assert (10, 1, 1, "a", "tatas te sahitā vīrāḥ prayātā dakṣiṇāmukhāḥ") in rows
    # rozbitý ref bez '*'/'@' (03,062.017010_0000) se taky vynechá
    assert "bṛhadaśva uvāca" not in texts
    assert "<" not in "".join(texts)


def test_gretil_mbh_chapter_verses_and_speakers(tmp_path):
    html = (GR / "mbh_sample_u.htm").read_text(encoding="utf-8")
    bhg = "\n".join(line for line in html.splitlines() if line.startswith("06,"))
    f = tmp_path / "mbh_06.txt"
    f.write_text(gretil.mbh_txt(bhg, 6, "0" * 40), encoding="utf-8")
    chs = gretil.extract(f, {"source": {"adapter": "gretil", "format": "mbh"}})
    assert [(c.ref, c.heading) for c in chs] == [("25", "adhyāya 25")]
    assert chs[0].text.split("\n") == [
        "arjuna uvāca",
        "jyāyasī cet karmaṇas te matā buddhir janārdana tat kiṃ karmaṇi ghore māṃ niyojayasi keśava ‖ 1",
        "vyāmiśreṇaiva vākyena buddhiṃ mohayasīva me tad ekaṃ vada niścitya yena śreyo 'ham āpnuyām ‖ 2",
        "śrībhagavān uvāca",
        "loke 'smin dvividhā niṣṭhā purā proktā mayānagha jñānayogena sāṃkhyānāṃ karmayogena yoginām ‖ 3",
        "na karmaṇām anārambhān naiṣkarmyaṃ puruṣo 'śnute na ca saṃnyasanād eva siddhiṃ samadhigacchati ‖ 4",
    ]


def test_gretil_tei_rigveda_suktas_without_accents():
    src = {"format": "tei", "chapter_div": "sūkta", "strip_orig": True}
    chs = gretil.extract(GR / "sa_Rgveda-sample.xml", {"source": src})
    assert [(c.ref, c.heading) for c in chs] == [
        ("1.1", "maṇḍala 1, sūkta 1"), ("1.2", "maṇḍala 1, sūkta 2"), ("10.191", "maṇḍala 10, sūkta 191")]
    first = chs[0].text.split("\n")[0]
    assert first == "agnim īḻe purohitaṁ yajñasya devam ṛtvijam | hotāraṁ ratnadhātamam || 1"
    assert "̱" not in chs[0].text and "̍" not in chs[0].text   # védské přízvuky pryč
    accented = gretil.extract(GR / "sa_Rgveda-sample.xml", {"source": dict(src, strip_orig=False)})
    assert "̱" in accented[0].text


def test_gretil_tei_ramayana_sargas_from_ids():
    src = {"format": "tei", "chapter_id_re": r"^R_\d+\.(\d+)\.", "chapter_name": "sarga"}
    chs = gretil.extract(GR / "sa_rAmAyaNa_5-sample.xml", {"source": src})
    assert [(c.ref, c.heading) for c in chs] == [("1", "sarga 1"), ("15", "sarga 15")]
    # strofa se třemi řádky (zdvojené xml:id 5.015.024cd ve zdroji) zůstane celá
    v24 = [ln for ln in chs[1].text.split("\n") if ln.endswith("‖ 24")]
    assert v24 and "latām akusumām iva" in v24[0] and "aśokavanikāmadhye" in v24[0]
    assert all(ln.endswith(("‖ 1", "‖ 2", "‖ 3")) for ln in chs[0].text.split("\n"))


def test_gretil_split_tei_keeps_header(tmp_path):
    out = gretil.split_tei(GR / "sa_rAmAyaNa_5-sample.xml", "kāṇḍa", tmp_path)
    assert [f.name for f in out] == ["sa_rAmAyaNa_5-sample_5.xml"]
    txt = out[0].read_text(encoding="utf-8")
    assert "<teiHeader" in txt and 'type="kāṇḍa"' in txt


def test_registry_gretil_works():
    works = ib.load_works(Path(__file__).parent.parent / "registry")
    mbh = [w for w in works if w.startswith("sa.mahabharata")]
    assert len(mbh) == 18 and all(works[w]["lang_corpus"] == "sa" for w in mbh)
    assert [works[f"sa.ram{i}"]["source"]["adapter"] for i in range(1, 8)] == ["gretil"] * 7
    assert works["sa.rigveda"]["source"]["strip_orig"] is True


# --- Deutsches Textarchiv ---------------------------------------------------

from sources import dta  # noqa: E402

DTA = Path(__file__).parent / "fixtures" / "dta" / "kant_sample.TEI-P5.xml"


def test_dta_small_divs_stay_whole():
    chs = dta.extract(DTA, {})
    assert [(c.ref, c.heading) for c in chs] == [
        ("1", "Zueignung"),
        ("2", "Vorrede."),
        ("3", "Einleitung. Von der Idee einer Critik der practischen Vernunft."),
        ("4", "Erster Theil. Elementarlehre."),
    ]
    # obsah a errata pryč, celý díl včetně podkapitol v jedné kapitole
    assert all("Inhalt" not in c.text and "Druckfehler" not in c.text for c in chs)
    assert "Analytik" in chs[3].text and "Dialectik" in chs[3].text


def test_dta_text_joins_lines_and_drops_page_furniture():
    vorrede = dta.extract(DTA, {})[1].text
    assert vorrede.split("\n") == [
        "Vorrede.",
        "Warum diese Critik nicht eine Critik der reinen practischen, sondern schlechthin der practischen "
        "Vernunft überhaupt betitelt wird [Man vergleiche die Einleitung.] , zeigt der Augenschein.",
    ]
    einleitung = dta.extract(DTA, {})[2].text
    assert "beschäfftigte sich" in einleitung          # spojovník + „ na začátku dalšího řádku
    raw = dta.extract(DTA, {"source": {"glyphs": False}})[2].text
    assert "beſchaͤfftigte" in raw


def test_dta_large_div_splits_into_subdivs_with_intro():
    chs = dta.extract(DTA, {"source": {"max_chars": 200}})
    part = [(c.ref, c.heading, c.level, c.parent_ref) for c in chs if c.ref.startswith("4")]
    assert part == [
        ("4.0", "Erster Theil. Elementarlehre.", 2, "4"),
        ("4.1", "Erstes Buch. Die Analytik.", 2, "4"),
        ("4.2", "Zweytes Buch. Dialectik.", 2, "4"),
    ]
    intro = next(c for c in chs if c.ref == "4.0").text
    assert intro == "Einleitender Satz des Theils."
    smaller = dta.extract(DTA, {"source": {"max_chars": 100}})
    assert [c.ref for c in smaller if c.ref.startswith("4.1")] == ["4.1.1", "4.1.2"]
