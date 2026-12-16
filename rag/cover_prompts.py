#!/usr/bin/env python3
"""Prompty k obálkám děl pro Kindlify → works.cover_prompt / cover_palette.

LLM ke každému dílu napíše anglický popis motivu (40–70 slov: scéna nebo
symbol z díla, kompozice, žádný text, žádné portréty skutečných lidí).
Styl obálky podle kultury a epochy originálu (`style_for`: řecká váza,
pompejská freska, byzantská mozaika, čínská tuš, …) sem nepíše — skládá
ho až `--dump` do finálního promptu pro obrazový model, takže změna stylu
znamená jen nový dump, ne nový běh LLM. Sloupec `cover_palette` drží klíč
stylu z posledního běhu LLM, jen pro přehled. Plán: PLAN-covers.md
v Kindlify.

    python3 cover_prompts.py --llm-url http://localhost:8005/v1 --model qwen36 --priority 3
    python3 cover_prompts.py --dump covers_prompts.jsonl --priority 3   # bez LLM, jen SELECT

Resume přes `cover_input_sha` ("cover-v1:<sha1(vstup)>"): hotová díla se
přeskakují, dílo se změněnou anotací se přegeneruje.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).parent))
from enrich_chunks import LANG_NAME, load_dotenv  # noqa: E402
from export_bundle import slugify  # noqa: E402
from llm_batch import LLMBatch, input_sha  # noqa: E402

PROMPT_VERSION = "cover-v1"

# Shared by every style: what makes the series one series.
COMMON = ("book cover illustration, strong central composition, generous empty margins, "
          "no text, no letters, no lettering, no inscriptions, no signature, no border")

# Style by epoch and culture of the original (Olin's decision 2026-12-16; the
# first run was one woodcut series for everything). Each entry carries its palette.
STYLES = {
    "greek": "Ancient Greek red-figure vase painting rendered as a flat rectangular panel, terracotta orange "
             "figures with fine black line detail on a glossy black ground, no ornamental border",
    "roman": "Roman fresco in the Pompeian style, flat matte plaster colors of cinnabar red, ochre and "
             "green earth, soft brushwork, slightly weathered wall surface",
    "christian": "Byzantine mosaic of small glass and stone tesserae, shimmering gold ground, "
                 "deep blue and crimson accents, solemn frontal figures",
    "modern": "Copperplate engraving of the 17th to 19th century, fine cross-hatched black lines on "
              "off-white paper, restrained hand-tinted color washes",
    "hebrew": "Ancient Near Eastern wall painting in the manner of the Dura-Europos synagogue frescoes, "
              "flat figures, lapis blue, ochre and dark red on plaster",
    "pali": "Ancient Indian Buddhist cave mural in the manner of Ajanta, warm earth pigments, "
            "saffron, malachite green and deep maroon, graceful flowing outlines",
    "sanskrit": "Indian Rajput miniature painting, jewel-like opaque watercolor, flat saffron, indigo and "
                "vermilion fields, fine gold detail",
    "chinese": "Chinese ink wash painting on silk, shan shui landscape tradition, black ink in graded "
               "washes with touches of vermilion and pale mineral green, no seals, no calligraphy",
    "norse": "Early medieval Norse and Anglo-Saxon carved wood relief with interlace knotwork, "
             "dark oak, slate blue and rust red paint traces",
    "egyptian": "Ancient Egyptian tomb wall painting, flat profile figures, turquoise, sandstone yellow, "
                "red ochre and black on limestone plaster",
    "persian": "Achaemenid Persian stone relief combined with glazed brick colors, lapis blue, "
               "turquoise, fire orange and gold",
    "islamic": "Islamic geometric tile mosaic and arabesque ornament, no figures, emerald green, "
               "cobalt blue, turquoise and gold on cream",
    "woodcut": "Woodcut, bold carved black linework, visible wood grain texture, limited flat colors "
               "of black ink with one muted red on cream paper",
}
LANG_STYLE = {"grc": "greek", "lat": "roman", "he": "hebrew", "pi": "pali", "sa": "sanskrit",
              "zh": "chinese", "lzh": "chinese", "ang": "norse", "non": "norse", "de": "modern",
              "egy": "egyptian", "ae": "persian", "ar": "islamic"}
# Greek and Latin works of the Bible, the Church and Byzantium.
CHRISTIAN_AUTHORS = {"septuaginta", "new testament", "barnabae epistula", "clement of alexandria",
                     "eusebius of caesarea", "basil, saint, bishop of caesarea", "john of damascus, saint",
                     "zonaras", "procopius", "tertullian", "pseudo-tertullian", "jerome, saint",
                     "minucius felix, marcus", "prudentius"}
MODERN_AUTHORS = {"rené descartes", "benedictus de spinoza"}


def style_for(lang: str | None, author: str | None = None) -> str:
    """Style key by the original's culture, refined by epoch through the author."""
    a = (author or "").lower()
    if a in CHRISTIAN_AUTHORS:
        return "christian"
    if a in MODERN_AUTHORS:
        return "modern"
    return LANG_STYLE.get((lang or "").lower(), "woodcut")


SYSTEM = ("You are an art director for a series of classic-literature book covers. You describe ONE image "
          "for each work: a scene, object or symbol that a reader of the work would recognise. "
          "Never describe text, letters, titles or portraits of real historical people. Never show maps, "
          "scrolls or books with visible writing, inscribed steles, tablets or signs: the image model fills "
          "them with garbled letters. Return ONLY JSON.")

USER = """Work: "{name}" (original title {title}; {author}; tradition {group}; original language {lang}; {period}; form {form})
Summary (Czech): {summary}
Keywords (Czech): {keywords}

Write the cover motif in English, 40–70 words: what is shown, the composition (foreground/background),
one or two concrete details from the work. No style words (the series style is added later),
no text or lettering, no maps, no written scrolls, books, steles or inscriptions,
no faces of real historical persons (show figures from behind, small, or as symbols).

Return JSON: {{"motif": "..."}}"""

WORD_RE = re.compile(r"\w+")
# Obrazový model píše text, kdykoli o něm prompt mluví — i v negaci.
TEXT_WORDS = re.compile(r"\b(text|letters?|lettering|inscriptions?|titles?|words?|captions?|writing)\b", re.I)


def clean_motif(raw) -> str | None:
    """Motiv z odpovědi LLM, nebo None, když je k ničemu."""
    if not isinstance(raw, str):
        return None
    motif = " ".join(raw.split()).strip().strip('"')
    n = len(WORD_RE.findall(motif))
    if n < 15 or n > 110:
        return None
    # Zmínka o textu v motivu vede k písmenkům na obálce; styl má vlastní zákaz.
    motif = TEXT_WORDS.sub("", motif)
    return " ".join(motif.split())


def full_prompt(motif: str, style: str) -> str:
    return f"{STYLES[style]}, {COMMON}. {motif}"


def asset_for(work_id: str) -> str:
    """Jméno obálky v Kindlify: assets/covers/<asset>.webp (= jméno bundlu)."""
    return slugify(work_id).replace("-", "_")


def dump(conn, out: Path, priority: int | None) -> int:
    where, params = ["cover_prompt IS NOT NULL"], []
    if priority:
        where.append("priority <= %s"); params.append(priority)
    with conn.cursor() as cur:
        cur.execute(f"SELECT id, cover_prompt, lang_original, author FROM works WHERE {' AND '.join(where)} "
                    "ORDER BY priority, id", params)
        rows = cur.fetchall()
    with out.open("w", encoding="utf-8") as f:
        for wid, motif, lang, author in rows:
            style = style_for(lang, author)
            prompt = full_prompt(motif, style)
            f.write(json.dumps({"work_id": wid, "asset": asset_for(wid), "style": style, "prompt": prompt,
                                "prompt_sha": hashlib.sha1(prompt.encode()).hexdigest()[:12]},
                               ensure_ascii=False) + "\n")
    print(f"{len(rows)} promptů → {out}")
    return 0


def main() -> int:
    load_dotenv(Path(__file__).parent / ".env")
    p = argparse.ArgumentParser(description="Prompty k obálkám děl")
    p.add_argument("--dsn", default=os.getenv("PG_DSN"))
    p.add_argument("--llm-url", default="http://localhost:8005/v1")
    p.add_argument("--model", default="qwen36")
    p.add_argument("--accept-model", action="append")
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--priority", type=int, default=None)
    p.add_argument("--work")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--force", action="store_true", help="přegenerovat i hotová")
    p.add_argument("--redo", help="přegenerovat díla, jejichž cover_prompt odpovídá regexu (POSIX, bez ohledu na velikost)")
    p.add_argument("--dump", type=Path, help="jen zapsat JSONL finálních promptů pro obrazový model")
    args = p.parse_args()
    if not args.dsn:
        print("CHYBA: PG_DSN", file=sys.stderr); return 2

    if args.dump:
        with psycopg.connect(args.dsn) as conn:
            return dump(conn, args.dump, args.priority)

    llm = LLMBatch(args.llm_url, args.model, workers=args.workers, max_tokens=300, temperature=0.7,
                   accept_models=set(args.accept_model or [args.model]))

    with psycopg.connect(args.dsn) as conn_r, psycopg.connect(args.dsn) as conn_w:
        where, params = ["summary_medium IS NOT NULL"], []
        if args.redo:
            where.append("cover_prompt ~* %s"); params.append(args.redo)
        elif not args.force:
            where.append("(cover_input_sha IS NULL OR cover_input_sha NOT LIKE %s)"); params.append(PROMPT_VERSION + ":%")
            # Hand-written motifs (cover_model 'manual') survive a changed summary.
            where.append("cover_model IS DISTINCT FROM 'manual'")
        if args.priority:
            where.append("priority <= %s"); params.append(args.priority)
        if args.work:
            where.append("id = %s"); params.append(args.work)
        cols = ["id", "title", "name_cs", "author", "author_cs", "group", "lang_original", "period", "form",
                "summary_medium", "keywords_cs"]
        with conn_r.cursor() as cur:
            cur.execute(f"""SELECT {', '.join('"group"' if c == 'group' else c for c in cols)} FROM works
                            WHERE {' AND '.join(where)} ORDER BY priority, id {'LIMIT %s' if args.limit else ''}""",
                        params + ([args.limit] if args.limit else []))
            items = [dict(zip(cols, r)) for r in cur.fetchall()]
        print(f"děl k obálce: {len(items)}")

        def messages_for(item):
            body = f"{item['name_cs'] or item['title']}|{item['summary_medium']}|{','.join(item['keywords_cs'] or [])}"
            item["_sha"] = input_sha(PROMPT_VERSION, body)
            return [{"role": "system", "content": SYSTEM},
                    {"role": "user", "content": USER.format(
                        name=item["name_cs"] or item["title"], title=item["title"],
                        author=item["author_cs"] or item["author"] or "unknown author", group=item["group"],
                        lang=LANG_NAME.get(item["lang_original"], item["lang_original"]),
                        period=item.get("period") or "period unknown", form=item.get("form") or "?",
                        summary=item["summary_medium"], keywords=", ".join(item["keywords_cs"] or []) or "-")}]

        def on_result(item, parsed, model):
            motif = clean_motif((parsed or {}).get("motif"))
            if not motif:
                return False
            with conn_w.cursor() as cur:
                cur.execute("""UPDATE works SET cover_prompt = %s, cover_palette = %s, cover_model = %s,
                               cover_input_sha = %s, cover_at = now() WHERE id = %s""",
                            (motif, style_for(item["lang_original"], item["author"]), model,
                             PROMPT_VERSION + ":" + item["_sha"], item["id"]))
            conn_w.commit()
            return True

        with conn_w.cursor() as cur:
            cur.execute("INSERT INTO enrich_runs (kind, model, note) VALUES ('covers', %s, %s) RETURNING id",
                        (args.model, f"priority={args.priority} work={args.work} limit={args.limit} force={args.force}"))
            run_id = cur.fetchone()[0]
        conn_w.commit()
        stats = llm.run(items, messages_for, on_result, label="covers", report_every=25)
        with conn_w.cursor() as cur:
            cur.execute("UPDATE enrich_runs SET finished_at = now(), done = %s, failed = %s, rejected_fallback = %s WHERE id = %s",
                        (stats.done, stats.failed, stats.rejected_fallback, run_id))
        conn_w.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
