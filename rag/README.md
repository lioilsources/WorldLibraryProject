# RAG chatbot nad světovou knihovnou

Personalizovaný chatbot pro povídání o knihách z `downloads/`. Návrh
vychází z [EduRAG](https://github.com/lioilsources/EduRAG) (sdílí jeho
JSONL kontrakt a embedding model), LLM a vektorovou DB zajišťuje
[AiStack](https://github.com/lioilsources/AiStack).

## Architektura

**Tahle sekce je z 1. vlny a je zastaralá** — Chroma dnes běží na SPARKu, ne
na JODĚ (přesun 2026-09-12, `PLAN-spark-library-storage.md`), a k tomu
přibyl Postgres + hybridní retrieval. Aktuální rozložení je v „2. vlna" níž;
tahle sekce zůstává pro historii jednotlivých kroků `make ingest`/`make embed`.

```
M2 (orchestrátor)         JODA (Ubuntu + Docker)         SPARK (AiStack)
─────────────────         ──────────────────────         ───────────────
run_pipeline.sh           library_postgres :5433          LiteLLM gateway :4000
ingest_books.py           (deploy/joda)                   ├─ translate (Qwen3-32B-AWQ)
  → books.jsonl ──rsync──────────────────────────▶       ├─ swarm-director (on-demand)
                                                          └─ ...
                                                          library_chroma :8007 (deploy/spark)
                                                          embed_books.py ──▶ Chroma (lokálně)
                                                          server.py :8090 ◀── klient
```

- **M2**: stáhne korpus, vytáhne text z TXT/PDF, rozseká na chunky a
  `books.jsonl` pošle rsyncem na SPARK.
- **JODA**: samostatný Ubuntu server s Dockerem (žádné sdílené disky, 3,8 GB
  RAM) — role je jen Postgres (`deploy/joda`, viz „2. vlna").
- **SPARK**: AiStack drží LLM park za LiteLLM (:4000); tady běží i Chroma
  (`deploy/spark`), `embed_books.py` a chatbot `server.py` (:8090 — 8080 má
  Go gateway).

## Výběr modelu (z AiStack parku)

| LiteLLM role | Model | Kdy použít |
|---|---|---|
| **`translate`** | Qwen3-32B-AWQ | **výchozí** — nejlepší čeština + multilingvální (sanskrt, pálí, čínština), ~20 GB |
| `swarm-director` | Nemotron-3-Super-120B-A12B-NVFP4 | hluboké filozofické rozbory; on-demand (`make up-swarm-director`, +60 GB) |
| `lab` | gpt-oss-120b | silné reasoning, slabší čeština |
| `swarm-nano` | Nemotron-3-Nano-30B-A3B | rychlé odpovědi, slabší humanitní hloubka |

Model jde přepnout za běhu per dotaz (`"model": "swarm-director"` v
requestu) nebo flagem `--llm-model`. Thinking mód vypíná LiteLLM config.

**Embeddingy**: výchozí je lokální `multilingual-e5-large` (nejlepší
cross-lingual čeština↔angličtina, nutný pro dotazy česky nad anglickými
překlady). Alternativně AiStack `swarm-embed` (e5-mistral-7b) přes
`--embed-url http://localhost:8005/v1 --embed-model intfloat/e5-mistral-7b-instruct`
— ale indexovat a dotazovat se musí stejným modelem, takže volbu udělej
před `make embed`.

## Kde může chatbot běžet

AiStack je vystavený přes Cloudflare tunel na **https://llm.ol1n.com**
(→ Go gateway :8080 → LiteLLM :4000), takže `server.py` nemusí běžet na
SPARKu:

- **Na SPARKu** (výchozí): `--llm-url http://localhost:4000/v1` — přímo
  na LiteLLM, bez auth.
- **Na M2 / jinde**: `LLM_URL=https://llm.ol1n.com/v1 make serve` +
  Cloudflare Access service token v env:
  `CF_ACCESS_CLIENT_ID` a `CF_ACCESS_CLIENT_SECRET` (server je pošle
  jako `CF-Access-Client-Id/Secret` hlavičky).

Pozor: Chroma na SPARKu (`$SPARK_HOST:8007`) i Postgres na JODĚ
(`$JODA_HOST:5433`) jsou jen v LAN — retrieval tedy vyžaduje, aby server
běžel v domácí síti (M2 stačí; embedding jednoho dotazu zvládne i MPS/CPU).
Přes internet by musely oba porty do tunelu.

## Právník — druhá instance nad zákony ČR

Persona ⚖️ Právník v Ol1nLLM (plán a ověření zdrojů:
`Ol1nLLM/docs/plan-pravnik.md`). **Nestaví nový server**: tentýž `server.py`
s jiným vstupem, jinou databází a jinou kolekcí, jako uživatelský unit
`law-chat` na SPARKu (**port 8098** — 8091 drží gen-queue):

```
e-Sbírka (sbr-cache REST, stránky 0-based, pořadí = dokument)
   │ ingest_law.py --tier 1            registry/law/tier1.yaml (53 zákonů, aliasy, zkratky)
   ▼
law/{works,chapters,books}.jsonl       tentýž kontrakt jako knihy; chunk = §, dělený po odstavcích
   │ load_pg.py --dsn LAW_PG_DSN       JODA :5433, databáze `law` (schéma z rag/sql)
   │ embed_books.py --collection law_v1   Chroma na SPARKu :8007
   ▼
server.py --port 8098 --prompt-file prompts/pravnik_cs.md --cite-registry … --channels vec --planner off
          --law-terms registry/law/legal_terms.yaml --sibling-window 1 --sibling-top 3
```

Dvě věci přidané 28. 9. 2026 po evalu (obě měřené, viz „Eval Právníka"):

- `--sibling-window 1 --sibling-top 3`: k prvním třem hitům se do kontextu přidá
  **přilehlý § téhož předpisu** (`pg_search.sibling_sections`, ±1 v pořadí §, ne
  v `ordinal` — mezi § stojí nadpisy dílů). Právní text se čte v okolí a eval
  ukázal, že 3 z 8 minutých otázek mají v top-5 přímo sousední §. V promptu jsou
  na vlastním řádku za `↳` s vlastním §, aby je model citoval správně.
- `--law-terms registry/law/legal_terms.yaml`: mapa laických pojmů → právní
  terminologie (`law_terms.py`). Termíny se přilepí k dotazu před embeddingem
  („kauce" → „jistota"), předpis smí doporučit jen jako **zálohu**, když si ho
  dotaz nejmenuje sám. Bez LLM, bez latence.

`make ingest-law` (M2) → `make sync-law` → na SPARKu `make load-pg-law pg-index-law
embed-law` → `make install-unit` (kopíruje i `law-chat.service`) → `make
restart-law-chat`. `LAW_PG_DSN` je v `rag/.env` (M2 i SPARK).

Co je jinak než u knihovny a proč (změřeno 23. 9. 2026, `eval/eval_law.py`,
28 otázek nad vrstvou 1, `eval/results/law_20260923-*.json`):

- **Intent `cite`** (`cite.py`, `--cite-registry`): dotaz, který jmenuje
  ustanovení („§ 51 odst. 1 ZP", „čl. 10 Listiny"), jde deterministicky do
  Postgresu, ne do vektoru — **100 %** správný § i předpis. Zkratky (OZ, ZP,
  TZ…) jsou celé tokeny, ne kmenové aliasy: kmen „zp" by od hranice slova
  chytil „zpět".
- **Jen vektor** (`--channels vec`): ref-hit@8 **91 %** (MRR 0,75) proti
  hybridu s fulltextem 74 % a čistému fulltextu 35 %. Postgres `simple` bez
  českého stemmingu tahá do RRF šum („výpovědní doba" → § 67 ZP); přesné
  odkazy, kde by fulltext pomohl, řeší `cite`.
- **Plánovač vypnutý** (`--planner off --rewrite off`): knihovní plánovač
  překládá termíny do jazyků tradic (u zákonů vyšlo „Vertragsende,
  Arbeitsverhältnis") a stojí ~10 s na první token. Katalogové otázky („které
  zákony znáš") tím zatím padají do obyčejného hledání — právní plánovač je
  follow-up.
- `--max-per-work 6` (knihovna 2): otázka na nájem má pět § v jednom zákoně.
- `--no-translate-excerpts`: korpus je česky; appka bez `excerpt_cs` ukáže originál.
- Název zdroje v appce: `title` = „262/2006 Sb. (§ 51 odst. 1–3)" — pozici
  z konce `title` čte appka beze změny (`retriever.py` ho skládá z
  `ref_start/ref_end`, když vypadají jako § nebo čl.).

Co se v ingestu zahazuje a proč: část `novela` předpisů (citace textu
vkládaného do *jiných* zákonů — 1,1 % fragmentů, v konsolidovaném znění
cílového zákona už jsou), poznámky pod čarou na konci dokumentu, prefix a
podpisy. Přílohy a preambule zůstávají (Listina je celá v příloze usnesení).
Pořadí fragmentů se nebere z `id` (vložené novelou mají vyšší), ale ze
surového pořadí stránek 0..N, které je pořadím dokumentu.

### Eval Právníka

`make eval-law` → `eval/eval_law.py` proti `eval/golden_law.jsonl` (67 otázek:
65 měřitelných se `area`, 2 katalogové; `cite` větev musí být 1,00, cokoli míň
je bug). Dva režimy:

- `--service URL` (default cíle) — content otázky přes `GET /search` běžícího
  `law-chat`, tj. **přesně produkční konfigurace** a bez druhého embedderu
  v paměti SPARKu (při obohacení knihovny tam bývá volné jen ~2 GB ze 121).
  Jde to i z M2 přes LAN; `cite` větev potřebuje jen PG.
- `--mode vec|fts|hybrid` — vlastní embedder + Chroma, na izolaci kanálů.

`eval/check_golden_law.py` ověří, že každý očekávaný § v korpusu existuje —
spustit po každém rozšíření zlatého standardu.

Druhá sada `eval/golden_law_v2.jsonl` (18 otázek) je psaná **až po** mapě pojmů
a jinými slovy — kontrola, že mapa není ušitá na míru první sadě (stejný princip
jako `golden_v2.jsonl` u knihovny). Spouští se `--golden eval/golden_law_v2.jsonl`.

Naměřeno 28. 9. 2026 (65 otázek, `--channels vec`, `--max-per-work 6`):

| konfigurace | ref-hit@8 | MRR@8 | ref-hit@5 | § v promptu @8 |
|---|---|---|---|---|
| baseline (stav 23. 9.) | 0,860 | 0,618 | 0,825 | 0,860 |
| `--sibling-window 1` | 0,860 | 0,618 | — | **0,912** |
| `--law-terms` | 0,895 | 0,702 | 0,877 | — |
| **oboje (nasazeno)** | **0,895** | **0,702** | **0,877** | **0,947** |

`ref-hit` je § **mezi hity**, „§ v promptu" (`ref_hit_ctx`) i mezi přilehlými §,
které expanze přidá do kontextu — měří se zvlášť schválně, aby se recall nedal
vylepšit nafouknutím kontextu. Na holdout sadě: 0,611 → 0,667 ref-hit
(0,778 v promptu), tj. **expanze se přenáší, mapa pojmů skoro ne** — její
zisk na první sadě je z velké části fitovaný. Rozbor v `docs/lawyer/CURRENT_STATE.md`.

Co pořád nesedí: insolvence 0,00 (§ 390 „kdy" vytlačí § 389 „kdo"), daňové 0,667,
nájem 0,714, autorské se trefí až na 5. místě (MRR 0,20).

## Zprovoznění

### 0. Data (M2)

Korpus je v gitu jako Git LFS pointery — nejdřív `git lfs pull`, nebo
`./run_pipeline.sh` pro čerstvé stažení.

### 1. SPARK — Chroma

```bash
# na SPARKu, z tohohle repa:
docker compose -f deploy/spark/docker-compose.library.yaml up -d   # :8007
```

### 2. M2 — ingest

```bash
cd rag && pip install pymupdf
make ingest            # TXT + PDF → books.jsonl
make ingest-txt        # jen TXT (rychlý start, čistá data)
rsync -avz --progress books.jsonl spark:~/deploy/WorldLibraryProject/rag/
```

Skript hlásí LFS pointery bez obsahu a PDF bez textové vrstvy (skeny
z archive.org — potřebují OCR, viz TODO).

### 3. SPARK — embedding

```bash
cd rag && pip install -r requirements.txt
make embed             # CHROMA_URL má výchozí http://127.0.0.1:8007 (lokální, na SPARKu)
```

Idempotentní — už vložené chunky přeskakuje, jde navázat po přerušení.

### 4. SPARK — chatbot

AiStack musí mít nahozený gateway a translate: `make up-llm up-translate`.

```bash
make serve             # chatbot na :8090
```

### 5. Povídání — webové UI (mobil i desktop)

Otevři v prohlížeči **`http://<IP-SPARKu>:8090/`**. Na telefonu v domácí
síti to funguje hned, bez tunelu a bez appky — stránku jde přidat na
plochu jako webovou aplikaci.

UI umí: streamované odpovědi (token po tokenu), citace `[1]` provázané
se sbalitelnou sekcí zdrojů, seznam děl (tlačítko „Díla" = `GET /works`),
přepnutí modelu (`rychlejší` = translate, `hluboký rozbor` =
swarm-director) a počtu úryvků, historii konverzace přes `session_id`
v `localStorage` a tlačítko „Nová" pro reset. Zdroj je
`static/chat.html` — čte se při každém requestu, takže úpravy vzhledu
nevyžadují restart serveru.

Pozn.: generování trvá jednotky minut (viz pasti v
`PLAN-ol1nllm-integration.md`), proto UI ukazuje běžící stopky. Méně
úryvků = rychlejší odpověď.

### 5b. Povídání přes API

```bash
curl -s localhost:8090/chat -H 'Content-Type: application/json' \
  -d '{"message": "Co říká Tao te ťing o nečinnosti?"}' | jq

# hluboký rozbor přes director (musí běžet: make up-swarm-director)
curl -s localhost:8090/chat -H 'Content-Type: application/json' \
  -d '{"message": "Srovnej wu-wej s Kantovou autonomií vůle.",
       "model": "swarm-director", "session_id": "..."}' | jq
```

Odpověď obsahuje `session_id` — pošli ho v dalším dotazu a chatbot si
pamatuje kontext konverzace. `POST /reset` paměť smaže. Swagger UI na
`/docs`, stav na `/status`.

## 2. vlna: katalog, kapitoly, hybridní retrieval (srpen 2026)

```
M2      ingest_books.py (registry + kapitoly + Perseus TEI) → books.jsonl / works.jsonl / chapters.jsonl
JODA    library_postgres :5433   katalog děl, kapitoly, chunky + fulltext, obohacení, témata
SPARK   library_chroma   :8007   books_v2 (pasáže ≤ 450 tokenů) + books_gloss (české glosy, zatím prázdné)
        load_pg.py → PG;  embed_books.py → Chroma;  enrich_*.py (translate/director) → PG
        server.py: plánovač (LLM) → katalog z PG | hybrid (vec + gloss + fts + fts_cs → RRF) → LLM
```

Chroma knihovny byla do 2026-09-12 na JODĚ (SSD, `deploy/joda`) vedle
Postgresu; legacy `swarm-chromadb` (:8006, kolekce `books`, „režim bez PG")
tam běžela taky, ale nic ji nepoužívalo a je zrušená. Přesun na SPARK
(`deploy/spark`, `PLAN-spark-library-storage.md`) ulevil JODĚ, která má
jen 3,8 GB RAM a index se jí stránkoval ze swapu.

- **Registr** (`registry/`): `works.yaml` — kurátorská metadata 93 dnešních děl (název_cs, autor,
  `lang_original` vs `lang_corpus` — poctivě, u překladů `en`), `topics.yaml` — 33 témat pro
  constrained labeling, `perseus_overrides.yaml` — české názvy a aliasy kanonických antických děl
  a autorů. `validate.py` před ingestem. Nová díla patří do `works.d/<skupina>.yaml` (načítá se
  spolu s `works.yaml`, totéž `work_id` dvakrát je chyba) — registr upravuje víc strojů a jeden
  soubor dával konflikty. Pole `tradition` (seznam z `retrieval.TRADITIONS`) odděluje tradici od
  skupiny: dotaz na buddhismus míří na díla s tradicí `buddhism` v jakékoli skupině; dílo bez
  pole dědí `GROUP_TRADITIONS` své skupiny. V Postgresu sloupec `works.tradition`
  (`sql/0006`, NULL = výchozí).
- **Adaptéry zdrojů** (`sources/`): strukturovaný originál (TEI, číslované verše) → kapitoly
  bez detektoru. Dílo ho zapne `source: {adapter: <jméno>}` v registru; adaptér má
  `extract(file, entry)`, volitelně `scan_works(root)` a příznak `CLEAN` (False = text jde do
  korpusu doslova, jen NFC). Dnes `perseus` (obal nad `perseus_tei.py`), `tanzil` (Korán, súra =
  kapitola, verše se značkou ﴿n﴾), `kanripo` (čínská klasika, org-mode) a `gretil` (sanskrt v IAST:
  TEI s kapitolou podle typu divu nebo podle `xml:id`, Mahábhárata BORI z HTML jen kritický text;
  strofa na řádek s číslem `‖ n`) a `dta` (Deutsches Textarchiv: první vydání v TEI, kapitola = `div`,
  velký `div` se rozpadne na pod-`div`y; ſ a nadepsané e převede, pravopis nechá) a `latinlibrary`
  (The Latin Library: stránky HTML složené do TXT, kapitola = stránka zdroje, klíč = číslo části).
  Nový zdroj = modul v `sources/` + řádek v `ADAPTERS` + test
  na fixtuře v `tests/fixtures/<zdroj>/`.
- **Kapitoly** (`chapters.py`): detektory per tradice (čínské 第…章, pálijské vagga › sutta,
  Mahábhárata SECTION, Gutenberg CHAPTER s obsahem, Hegel z osnovy PDF, Rgvéd HYMN, PDF bookmarks
  pro Avestu a Texty pyramid; `md_heading` čte `#`/`##`/`###` v textech, které jsme sami převedli
  ze strukturovaného zdroje — hebrejská Bible z OSIS, kapitola = `## פרק N`). Perseus má kapitoly v TEI (`perseus_tei.py`, jen originály).
  Chunk nikdy nekříží kapitolu; velikost per jazyk (pálí 1 100 zn., čínština 500 — měřeno
  tokenizerem e5, limit 512: dřív bylo 100 % pálijských chunků nad limit).
- **First1KGreek** (řečtina, kterou Perseus nemá: Septuaginta, zbytek Aristotela, Sextos Empeirikos,
  Plótínos) má stejnou strukturu CTS/TEI a jde stejným parserem. Data v repu ani v LFS nejsou: klon na
  připnutém commitu si stroj stáhne do `$UPSTREAM_DIR/first1k` (`./run_git_wget.sh --only=first1k`,
  záznam v `git_wget_sources.txt`) a `ingest_books.py --perseus` ho čte odtamtud (jinou cestu dá
  `--first1k`). Dílo, které má i Perseus, se z First1KGreek přeskočí. Bez klonu ingest jen varuje
  a díla z First1KGreek ve výstupu chybí.
- **ID**: `work_id` slug (`zh.daodejing`, `grc.tlg0012.tlg001`), kapitola `…:0008`, chunk
  `…:0008:0001` — nezávislé na cestě souboru. Vše NFC.
- **Embedding**: pasáže ≤ 450 tokenů s prefixem „Dílo › Kapitola", fp16 na CUDA (95 pasáží/s).
  Chroma knihovny běží na SPARKu (NVMe, `deploy/spark`) — než se přesunula
  z JODY, na jejím /media (HDD) dávala 2 upserty/s.
- **Retrieval** (`retriever.py`, `pg_search.py`, `hybrid.py`): kanály vektor-originál, vektor-glosy,
  fulltext-originál (prefixy termínů, bigramy pro čínštinu), fulltext-glosy → Reciprocal Rank
  Fusion → filtr balastu (`looks_tabular`, `quality = 0`) → diverzita. Bez plánu bere termíny
  pro fulltext přímo z dotazu („無為" → kapitoly 37 a 48 Tao te ťingu, „Milinda" → Otázky
  krále Milindy).
- **Plánovač** (`planner.py`): jeden LLM roundtrip → intent (`catalog | work_overview | chapters |
  chapter_detail | read | content | mixed | smalltalk`), tradice/témata/dílo/kapitola, délka,
  přepis do jazyků korpusu (termíny + HyDE). Selhání = prázdný plán = obsahové hledání. Cache v PG.
- **Katalog** (`catalog.py`): deterministický kontext z DB podle intentu (tabulka děl s autorem,
  jazykem originálu, „v korpusu: originál / překlad", tématy a anotací v délce podle počtu; antika
  po autorech; fragmenty se jen sečtou), přehled díla, seznam kapitol, obsah kapitoly, čtení dál.
  Do systémového promptu už nejde celý katalog, jen index tradic (7 551 → 1 805 znaků).
- **Obohacení** (`enrich_chunks.py`, `enrich_chapters.py`, `enrich_works.py` přímo na
  swarm-director :8012, jen v profilu director — o profilu rozhoduje spark-broker přes `sparkctl`, viz globální CLAUDE.md): gloss_cs, klíčová slova cs/en/orig, otázky, entity, témata, kvalita;
  summary kapitol a děl ve 3 délkách. Resume přes `input_sha`, fallback model se zahazuje.
- **Endpointy navíc**: `GET /works` (filtry group/topic/author/lang/q, `detail`),
  `GET /works/{id}/chapters`, `GET /works/{id}/chunks` (čtení dál), `GET /search` (bez LLM),
  `POST /plan`, `/status` s `pg` a `mode`. Finální SSE event nese `intent`, `plan` a payload
  `catalog | work | chapters | chapter`.
- **Provoz**: `rag/.env` (`PG_DSN`, `CHROMA_URL`, `COLLECTION`) čte server, embed i eval;
  `--pg-dsn` prázdné = rollback na režim jen s Chromou. Makefile: `pg-*`, `ingest-stats`,
  `sync-spark`, `load-pg`, `pg-index`, `embed`, `embed-gloss`, `enrich-*`, `eval MODE=…`.

## Kvalita vyhledávání

Dotaz je česky, korpus v pálí, sanskrtu, čínštině a hebrejštině — a
multilingual-e5 v téhle situaci skoro nerozlišuje: **top-5 se u dotazu
liší o ~0,007 vzdálenosti**, takže o pořadí rozhoduje spíš podíl tradice
v korpusu než téma otázky. A pálijská Tipitaka je 60 z 92 děl, takže
„Co říká Tao te ťing o wu-wej?" vracelo pět pálijských svazků.

Proto `retrieval.py`:

- **Směrování na dílo** — když otázka dílo jmenuje, hledá se rovnou v něm
  (`where={"work": {"$in": [...]}}`). Aliasy jsou **kmeny bez diakritiky**
  („therigath" trefí „v Therígáthě" i „Therígáthá"), hledají se od hranice
  slova. Když sedí víc aliasů, platí jejich **průnik**, je-li neprázdný:
  „Bhagavadgíta z Mahábháraty" → Bhíšmaparva, kdežto „Tao te ťing
  a Zhuangzi" → obě díla.
- **Směrování na tradici** — otázka bez názvu díla („co učí hinduistické
  texty") aspoň zúží na skupinu. Tady se naopak **sjednocuje**, aby
  „srovnej buddhismus a hinduismus" sáhlo do obou.
- **Diverzita** — hledá se `top_k × --candidate-factor` kandidátů a z nich
  se bere top_k s nejvýš `--max-per-work` úryvky z jednoho díla, aby
  kontext nebyl pětkrát tentýž Šántiparva.

Vypnout: `--no-routing`, `--max-per-work 99`.

### Eval

`eval/eval_retrieval.py` měří retrieval **bez LLM** (běží v sekundách)
proti zlatému standardu `eval/golden.jsonl` (otázky se známým dílem
a tradicí):

```bash
.venv/bin/python3 eval/eval_retrieval.py --retrieve-mode full \
    --compare eval/results/baseline.json
```

Režimy `plain | route | diverse | full` izolují jednotlivé zásahy, takže
je vidět, co doopravdy pomohlo. Naměřeno (23 otázek, top-5, srpen 2026):

| režim | work-hit@5 | group-hit@5 | různých děl v top-5 |
|---|---|---|---|
| plain (stav před) | 0,61 | 0,67 | 2,33 |
| route | 1,00 | 0,96 | 1,50 |
| diverse | 0,61 | 0,67 | 2,79 |
| **full** | **1,00** | **1,00** | 1,62 |

Druhá sada `eval/golden_v2.jsonl` je psaná až po aliasech a jinými slovy
(skloňování, jiné varianty názvů) — kontrola, že tabulka není ušitá na
míru první sadě: 0,40 → 1,00 work-hit, 0,64 → 1,00 group-hit.

**Kandidáti se před výběrem čistí** (`looks_tabular`): rejstříky, obsahy
a konkordance vypadnou, protože jako citace neříkají nic a překladač z nich
dělá nesmysl. U dotazu na egyptské texty jich bylo 16 z 20 kandidátů.
Když by po filtru nezbylo nic, tabulka se vrátí — prázdný kontext je horší.

Pozor: **hit@5 měří jen to, že se trefí správná kniha**, ne že je
odpověď dobrá. Rozptyl vzdáleností (`mean_spread`) zůstává mizivý —
model pořád nerozlišuje, jen se ho na to teď tolik neptáme.

## Personalizace

- **Osobnost**: `prompts/librarian_cs.md`, přepínatelná přes
  `--prompt-file`. Výchozí je český „sečtělý knihovník" citující zdroje.
- **Katalog v promptu**: seznam děl se skládá ze `summaries.json` a jde
  do **každého** dotazu, takže se každý znak platí prefillem — anotace
  se krátí na první větu a u velkých skupin (Tipitaka, parvy) se vypouští
  úplně. Plné anotace zůstávají v `GET /works`.
- **České názvy**: `summaries.json` má u díla `name_cs` (kurátorské, ručně
  psané — `gen_summaries.py` je při `--force` nepřepíše). Používají se
  v katalogu i v hlavičkách úryvků, takže model cituje „Otázky krále
  Milindy", ne „Milindapañhapāḷi". Pálijské názvy začínají nikájí, takže
  se seznam sám seskupí po sbírkách.
- **Překlad úryvků**: ke každé odpovědi se `sources[].excerpt` překládá do
  češtiny (`excerpt_cs`) — pálijský nebo čínský doklad je jinak pro
  čtenáře nečitelný. Běží ve vlákně souběžně s generováním odpovědi
  (`--excerpt-model`, výchozí `translate`), takže odpověď nezdrží;
  vypíná `--no-translate-excerpts`. Když model úryvek jen opíše místo
  překladu (u pálijských veršů běžné, ověřeno i na angličtině), pozná to
  `is_echo()` a pole se neposílá — v appce je pak jen originál.

**Korpus jsou originály, ne překlady** — na tom projekt stojí, jde právě
o to, jak si model poradí s cizojazyčným úryvkem. Nepoužitelné dílo se
proto opravuje lepším zdrojem v původním jazyce, nebo vyhazuje; české
překlady do knihovny nepatří. Překládá se až výstup (odpověď a `excerpt_cs`).
- **Paměť**: posledních `--history-turns` (výchozí 10) párů
  otázka/odpověď per session, drží se v RAM serveru.
- **Model**: per dotaz nebo `--llm-model` (viz tabulka výše).

## Bundly pro Kindlify (čtečka)

`export_bundle.py` vyexportuje dílo z Postgresu do bundlu, který čte
[Kindlify](https://github.com/lioilsources/Kindlify) — Flutter čtečka,
co jedno dílo nezobrazuje lineárně, ale jako strom uzlů s word cloudem
místo obsahu. Druhá cesta ke stejnému korpusu: Knihovník odpovídá na
otázku napříč knihovnou, Kindlify nechá projít jedno dílo offline.

```bash
make bundles BUNDLE_ARGS="--work zh.daodejing"          # jedno dílo do build/bundles
make bundles                                            # všechna kanonická (priorita 1)
make bundles BUNDLE_OUT=../../Kindlify/assets/bundles   # rovnou do assetů appky
```

Co odkud pochází:

| Bundle | Postgres |
|---|---|
| `manifest.tree` | `chapters` (ordinal, level, parent_id) — kořen je dílo |
| `label` uzlu | `heading_cs`, jinak `heading`, jinak `ref` |
| `summaries[uzel].cs` | `works.summary_long` / `chapters.summary_medium` (fallback na kratší) |
| `words[uzel].terms` | `chunk_enrichment` — `keywords_cs` (`word`), `keywords_orig` (`orig`), `entities` (`entity`) |
| `score` termu | TF-IDF přes uzly díla, normalizované na 0.3–1.0 |

Žádný LLM ani GPU — export je jen přerovnání. Kvalita cloudu proto stojí
na obohacení: **bez `enrich_chunks` vypadne bundle jen s kurátorskými
klíčovými slovy**, bez `enrich_chapters` bez souhrnů kapitol. Termy se
sčítají zdola nahoru, takže vnitřní uzly (parva → sekce) mají cloud
i tehdy, když chunky visí až na listech; `quality = 0` (patičky,
rejstříky) se nepočítá stejně jako v retrievalu.

`pipelineVersion` nese otisk obsahu (`pg-1+<sha>`), podle kterého appka
pozná, že má knihu reimportovat — pouhý re-export beze změny ji tedy
nepřepíše. Formát je kontrakt s Dart modelem `BookBundle.fromJson`;
hlídá ho `validate_bundle()` a `tests/test_export_bundle.py`, aby se
rozchod poznal při exportu, ne až pádem importu v telefonu.

Zatím se neexportuje text díla: `byteStart`/`byteEnd` jsou 0, protože
Postgres drží text v chuncích, ne offsety do zdrojového souboru. Až
bude v Kindlify čtenářský mód, přibalí se text chunků.

## TODO / známá omezení

- **OCR**: většina PDF (zejm. Tipiṭaka, BORI Mahábhárata) jsou skeny bez
  textové vrstvy — ingest je zatím přeskakuje a vypíše seznam. AiStack
  OCR stack (TrOCR Kurrent) je na ručně psané matriky, na knižní skeny
  bude potřeba jiná cesta (např. `ocrmypdf`).
- Paměť konverzací je jen v RAM — restart serveru ji smaže.
- Perseus submoduly (řečtina/latina, TEI XML) zatím nejsou napojené.
- Bundly pro Kindlify neobsahují text díla (viz výše) a locale jen `cs`.
- Chatbot jde případně zaregistrovat do AiStack `litellm_config.yaml`
  / Go gatewaye, aby byl dostupný přes Cloudflare tunel.
