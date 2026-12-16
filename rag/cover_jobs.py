#!/usr/bin/env python3
"""Joby pro `cover_images.py` z dumpu promptů (`cover_prompts.py --dump`).

    python3 cover_jobs.py prompts.jsonl --pilot > pilot.jsonl        # 24 děl × 2 seedy
    python3 cover_jobs.py prompts.jsonl --index …/index.json \\
        --chunk 180 --out-dir batches/                             # celá dávka po dávkách

Jméno jobu = asset Kindlify + seed (`zh_daodejing_s1`), takže export najde
obrázek podle jména bundlu.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

W, H = 832, 1248
NEG = ("text, letters, words, writing, title, inscription, calligraphy, seal stamp, watermark, "
       "signature, logo, frame, border, "
       "photograph, photorealistic, 3d render, modern objects, blurry, deformed hands, extra fingers")

# Pilot napříč tradicemi: známá díla i jedno málo známé (2. list Timotejovi),
# aby bylo vidět, jak dopadne motiv z méně jasné anotace.
PILOT = [
    "grc.tlg0012.tlg001", "grc.tlg0006.tlg003", "grc.tlg0011.tlg004", "grc.tlg0003.tlg001",
    "grc.tlg0059.tlg030", "grc.tlg0031.tlg016",
    "lat.phi0448.phi001", "lat.phi0550.phi001", "lat.phi0690.phi001", "lat.phi0690.phi003",
    "lat.phi0474.phi049",
    "pi.kn.dhammapada", "pi.dn.mahavagga", "pi.abh.kathavatthu",
    "sa.mbh01", "sa.mbh06",
    "zh.daodejing", "zh.lunyu", "zh.mengzi",
    "ang.beowulf_gummere", "non.edda_poetic", "egy.pyramid_texts_allen", "ae.avesta_darmesteter",
    "de.hegel_werke03",
]


def job(row: dict, seed: int) -> dict:
    return {"name": f"{row['asset']}_s{seed}", "work_id": row["work_id"], "asset": row["asset"],
            "seed": seed, "w": W, "h": H, "steps": 20, "prompt": row["prompt"], "neg": NEG,
            "prompt_sha": row.get("prompt_sha", "")}


def main() -> int:
    p = argparse.ArgumentParser(description="Joby obálek pro ComfyUI")
    p.add_argument("prompts", type=Path)
    p.add_argument("--pilot", action="store_true", help="24 děl z PILOT, seedy 1 a 2")
    p.add_argument("--index", type=Path, help="jen díla z index.json Kindlify")
    p.add_argument("--per-style", type=int, default=0, help="pilot stylů: N děl z každého stylu")
    p.add_argument("--seeds", default="1", help="čárkami oddělené seedy (celá dávka)")
    p.add_argument("--chunk", type=int, default=0, help="rozdělit do souborů po N jobech")
    p.add_argument("--out-dir", type=Path)
    a = p.parse_args()

    rows = {r["work_id"]: r for r in map(json.loads, a.prompts.read_text(encoding="utf-8").splitlines()) if r}
    if a.pilot:
        missing = [w for w in PILOT if w not in rows]
        if missing:
            print(f"CHYBA: bez promptu: {missing}", file=sys.stderr); return 2
        jobs = [job(rows[w], s) for w in PILOT for s in (1, 2)]
    else:
        keep = rows.values()
        if a.index:
            assets = {e["asset"] for e in json.loads(a.index.read_text(encoding="utf-8"))["bundles"]}
            keep = [r for r in keep if r["asset"] in assets]
        if a.per_style:
            # Spread over the list so a style's sample is not just its first author.
            by_style: dict[str, list] = {}
            for r in keep:
                by_style.setdefault(r.get("style", ""), []).append(r)
            keep = [rs[i * len(rs) // a.per_style] for rs in by_style.values()
                    for i in range(min(a.per_style, len(rs)))]
        jobs = [job(r, int(s)) for r in keep for s in a.seeds.split(",")]

    lines = [json.dumps(j, ensure_ascii=False) for j in jobs]
    if a.chunk and a.out_dir:
        a.out_dir.mkdir(parents=True, exist_ok=True)
        for i in range(0, len(lines), a.chunk):
            (a.out_dir / f"batch_{i // a.chunk + 1:02d}.jsonl").write_text("\n".join(lines[i:i + a.chunk]) + "\n")
        print(f"{len(lines)} jobů → {a.out_dir} po {a.chunk}", file=sys.stderr)
    else:
        sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
