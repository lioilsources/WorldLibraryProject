"""Aliasy hebrejské Bible z registru jdou do směrování chatu jako kmeny od
hranice slova (server._build_alias_index_pg bere každý alias od tří znaků).
Zkratky knih („gen", „dan", „mal", „prov") by proto chytaly běžnou češtinu
a otázku o něčem jiném by zúžily na jednu biblickou knihu."""

from pathlib import Path

import pytest

import ingest_books as ib
from retrieval import fold, route

REGISTRY = Path(__file__).parent.parent / "registry"


@pytest.fixture(scope="module")
def index():
    merged: dict[str, set[str]] = {}
    for wid, w in ib.load_works(REGISTRY).items():
        if w.get("group") != "bible":
            continue
        for alias in w.get("aliases") or []:
            if len(alias) >= 3:
                merged.setdefault(fold(alias), set()).add(wid)
    return sorted(((a, tuple(sorted(ws))) for a, ws in merged.items()), key=lambda kv: -len(kv[0]))


@pytest.mark.parametrize("question,expected", [
    ("Jak začíná Genesis?", ["he.wlc01"]),
    ("Co říká Žalm 23 o pastýři?", ["he.wlc19"]),
    ("O čem mluví žalmy?", ["he.wlc19"]),
    ("Co se stane Jóbovi?", ["he.wlc18"]),
    ("Co říká Kazatel o marnosti?", ["he.wlc21"]),
    ("Co se píše v Písni písní?", ["he.wlc22"]),
    ("Co stojí v první Samuelově o Saulovi?", ["he.wlc09"]),
    ("Co stojí v Samuelových knihách?", ["he.wlc09", "he.wlc10"]),
    ("Co učí Tóra o sobotě?", ["he.wlc01", "he.wlc02", "he.wlc03", "he.wlc04", "he.wlc05"]),
    ("Co říká Exodus v Tóře o desateru?", ["he.wlc02"]),
])
def test_kniha_se_najde_pod_ceskym_jmenem(index, question, expected):
    assert route(question, index) == expected


def test_tanach_miri_na_vsech_39_knih(index):
    assert len(route("Které knihy má Tanach?", index)) == 39


@pytest.mark.parametrize("question", [
    "Malý lev není daný, provoz generace nahoře láme hospodu.",
    "Jan Amos Komenský a jeho Labyrint světa",
    "Jaká přísloví zná čínská tradice?",
    "Je meditace jen rutina?",
    "Co je to královská cesta a kdo jsou soudci?",
])
def test_bezna_cestina_na_bibli_nemiri(index, question):
    assert route(question, index) == []
