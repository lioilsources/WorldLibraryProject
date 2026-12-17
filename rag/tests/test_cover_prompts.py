"""Prompty k obálkám — čistá logika bez LLM a bez Postgresu."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from cover_prompts import COMMON, STYLES, asset_for, clean_motif, full_prompt, style_for  # noqa: E402

MOTIF = ("A small bronze-armoured warrior seen from behind on a rocky shore, facing a fleet of black "
         "ships with tall curved prows, smoke rising from a burning camp in the distance, a single "
         "eagle circling above the masts under a low sun")


def test_styl_podle_kultury_a_epochy():
    assert style_for("grc", "Homer") == "greek"
    assert style_for("LAT", "Cicero, Marcus Tullius") == "roman"
    assert style_for("grc", "New Testament") == "christian"
    assert style_for("lat", "Tertullian") == "christian"
    assert style_for("lat", "René Descartes") == "modern"
    assert style_for("lzh") == style_for("zh") == "chinese"
    assert style_for("xx") == style_for(None) == "woodcut"
    assert all(k in STYLES for k in ("greek", "roman", "christian", "modern", "hebrew", "pali", "sanskrit",
                                     "chinese", "norse", "egyptian", "persian", "islamic"))


def test_motiv_se_cisti_a_hlida_delku():
    assert clean_motif(MOTIF) == MOTIF
    assert clean_motif("  " + MOTIF.replace(" ", "\n", 3) + "  ") == MOTIF
    assert clean_motif("too short motif") is None
    assert clean_motif(" ".join(["word"] * 120)) is None
    assert clean_motif(None) is None
    assert clean_motif({"x": 1}) is None


def test_zminka_o_textu_z_motivu_zmizi():
    m = clean_motif(MOTIF + ", with an inscription and the title lettering on a scroll")
    assert m is not None
    for w in ("inscription", "title", "lettering"):
        assert w not in m.lower()


def test_finalni_prompt_ma_styl_spolecny_zaklad_a_motiv():
    p = full_prompt(MOTIF, "greek")
    assert p.startswith(STYLES["greek"])
    assert COMMON in p and MOTIF in p
    assert "red-figure" in p and "no text" in p.lower()


def test_asset_odpovida_jmenu_bundlu():
    assert asset_for("zh.daodejing") == "zh_daodejing"
    assert asset_for("grc/tlg0031/tlg016") == "grc_tlg0031_tlg016"
