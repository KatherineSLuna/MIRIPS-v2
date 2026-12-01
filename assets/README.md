# Referencias locales, no publicadas

La aplicación requiere estos archivos de la revisión autorizada:

```text
assets/
  mirips_v1_known_articles.csv
  scoring_v1/
    MIRIPS_SCORE_COHORT_TRACE_EXTENDED146_DEFINITIVE_v1.csv
    MIRIPS_EXTENDED146_CONTEXT_LINEAGE_LEDGER_v1.csv
    MIRIPS_SCORE_MAIN_EXTENDED146_DEFINITIVE_v1.csv
    MIRIPS_SCORE_HIGH_CONFIDENCE_EXTENDED146_DEFINITIVE_v1.csv
```

En la instalación local de la investigadora ya se conservan. Para otra instalación, pide a la responsable una copia autorizada y colócala con estos nombres. No se reconstruyen mediante IA ni se descargan del repositorio al abrir la aplicación.

La biblioteca de artículos y la traza por cohortes cumplen funciones diferentes. Se verifica que la biblioteca tenga 142 PMID únicos y que el motor reproduzca exactamente ambos archivos de puntajes originales antes de exportar ampliaciones.

Los CSV están excluidos de Git. El ejecutable portable empaqueta esos datos para su uso local: no lo publiques como release sin autorización específica. `LICENSE_MIRIPS.txt` corresponde al código, no concede licencia sobre los CSV.

Desde v2.1, `assets/analysis_v1/` contiene además `inputs/` (las cinco entradas CSV de `data/public/` y `frozen_source_hashes.json`), `reference/` (los 30 CSV de `results/public_reference/`) y `protocol/` (config v1.0, spec v1.0 y QA definitivo). Proceden de la copia autorizada del repositorio original y toda esa carpeta está excluida de Git. La traza y el contexto deben coincidir con `scoring_v1/`. La compilación exige esos archivos y la app verifica los 30 resultados antes de presentar una ampliación.
