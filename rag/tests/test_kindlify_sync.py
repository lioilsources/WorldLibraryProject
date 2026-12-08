"""Index bundlů pro Kindlify — čistě nad soubory, bez Postgresu."""

import json
import shutil
import subprocess

import pytest

from export_bundle import asset_name, build_bundle
from kindlify_sync import INDEX, build_index, export_covers
from test_export_bundle import CHAPTERS, CHUNK_ROWS, WORK


def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def test_index_drzi_rucni_label_dema_a_bere_exportovana_dila(tmp_path):
    demo = {"manifest": {"slug": "dao-de-jing", "title": "Tao Te Ťing", "sourceLanguage": "zh",
                         "pipelineVersion": "demo-1.2",
                         "tree": {"id": "root", "children": [{"id": "a", "children": []}]}}}
    write(tmp_path / "dao_de_jing.json", demo)
    write(tmp_path / INDEX, {"bundles": [{"asset": "dao_de_jing", "label": "Tao Te Ťing (demo)"}]})
    bundle = build_bundle(WORK, CHAPTERS, CHUNK_ROWS, generated_at="2026-10-01T00:00:00Z")
    write(tmp_path / asset_name(bundle["manifest"]["slug"]), bundle)
    (tmp_path / "rozbity.json").write_text("{", encoding="utf-8")

    entries = build_index(tmp_path)["bundles"]
    assert [e["asset"] for e in entries] == ["dao_de_jing", "zh_daodejing"]   # demo napřed
    assert entries[0]["label"] == "Tao Te Ťing (demo)"                       # ruční label přežije
    assert entries[0]["nodes"] == 2
    assert entries[1]["label"] == "Tao te ťing"
    assert entries[1]["slug"] == "zh-daodejing"
    assert entries[1]["pipelineVersion"].startswith("pg-2+")


def bundles_dir(tmp_path):
    out = tmp_path / "bundles"
    out.mkdir()
    return out


def test_index_bere_obalku_jen_kdyz_existuje_soubor(tmp_path):
    out = bundles_dir(tmp_path)
    bundle = build_bundle(WORK, CHAPTERS, CHUNK_ROWS, generated_at="2026-10-01T00:00:00Z")
    write(out / asset_name(bundle["manifest"]["slug"]), bundle)
    assert "cover" not in build_index(out)["bundles"][0]

    (tmp_path / "covers").mkdir()
    (tmp_path / "covers" / "zh_daodejing.webp").write_bytes(b"RIFF")
    assert build_index(out)["bundles"][0]["cover"] == "zh_daodejing.webp"


@pytest.mark.skipif(not shutil.which("magick"), reason="ImageMagick není nainstalovaný")
def test_export_covers_prevede_png_a_demo_si_vezme_obalku_dila(tmp_path):
    out = bundles_dir(tmp_path)
    src = tmp_path / "png"
    src.mkdir()
    subprocess.run(["magick", "-size", "832x1248", "xc:red", str(src / "zh_daodejing_s1.png")], check=True)

    written = export_covers(src, out, ["dao_de_jing", "zh_daodejing", "bez_obalky"])
    assert written == ["dao_de_jing", "zh_daodejing"]
    size = subprocess.check_output(["magick", "identify", "-format", "%wx%h",
                                    str(tmp_path / "covers" / "zh_daodejing.webp")], text=True)
    assert size == "400x600"
    assert export_covers(src, out, ["zh_daodejing"]) == []   # hotové se nepřepisuje
