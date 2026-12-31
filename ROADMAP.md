# ROADMAP — WorldLibraryProject

Multijazyčný korpus filozofických a posvátných textů v originálech (download pipeline + Git LFS) a RAG chatbot Knihovník/Právník s Chroma + Postgres, zdroj bundlů pro Kindlify.

Rozdíl mezi plánem a skutečným stavem k **31. 12. 2026**, ověřeno proti hlavní větvi repa. Co z repa ověřit nejde, je označené „neověřeno“.

## Stav

- Stav: aktivní
- Poslední commit 2026-12-29

## Zbývá

- [ ] Rozšíření korpusu: fáze 0 a zdroje GRETIL, Kanripo, Tanzil, hebrejská Bible, First1KGreek, latinlibrary jsou v `main`; zbývají CBETA, Deutsches Textarchiv, Sefaria/OpenITI/Ganjoor, tibetský kánon, Mezopotámie/Egypt, Ameriky (`PLAN-corpus-expansion.md` §4, fáze 1–7; „nahradit 26 překladů originály“ neověřeno)
- [ ] Obohacení nových děl (chunky, kapitoly) výplní na L40S nebo SPARKu; stávající korpus obohacen celý (`docs/lawyer/CURRENT_STATE.md` §10, `PLAN-corpus-expansion.md`)
- [ ] Migrace Chromy na SPARK: 10 položek definice hotovo nezaškrtnuto (count 231 526, `/status`, eval, zastavení Chromy na JODĚ, úklid swapu), část pravděpodobně provedena, neověřeno (`PLAN-spark-library-storage.md` §9)
- [ ] OCR skenů bez textové vrstvy (Tipiṭaka, BORI Mahábhárata), perzistentní paměť konverzací, napojení chatbota přes tunel (`rag/README.md` „TODO / známá omezení“; část zastaralá)
- [ ] Právník: eval a rozšíření vrstev zákonů nad 53 zákonů tier 1, agent a šablony smluv, nasazení pro Ol1nLLM (`docs/lawyer/CURRENT_STATE.md`, `docs/lawyer/AGENT.md`)
- [ ] Bundly pro Kindlify z Postgresu a integrace do Ol1nLLM (katalog, kapitoly) (`PLAN-kindlify-bundles.md`, `PLAN-ol1nllm-integration.md`; stav neověřen)

## Údržba

Po milníku odškrtni hotové, doplň nové a oprav datum. Podrobnosti patří do plánů, tady je jen výtah.
