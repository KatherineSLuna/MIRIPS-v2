# Corpus histórico de screening y evidencia original

Son dos bibliotecas independientes:

- `HISTORICAL_SCREENING_CORPUS`: 2,299 registros del universo PubMed original.
- `ORIGINAL_MIRIPS_EVIDENCE`: las 142 publicaciones autorizadas que aportaron
  evidencia individual. Se mantiene la biblioteca existente; no se deduce de
  MAIN, de los scores ni del corpus de screening.

La primera vez, selecciona también el CSV autorizado de 142 desde **Buscar
artículos → Seleccionar CSV de 142 publicaciones…**. La aplicación verifica su
SHA-256 y que contenga exactamente 142 PMIDs presentes y únicos. Su ruta se
guarda únicamente en `meta.original_evidence_config` de la base local de la
revisión. En cada inicio se vuelve a validar el archivo externo. Si falta o
cambia, la aplicación muestra un aviso y permite seleccionarlo nuevamente; no
reconstruye la biblioteca ni utiliza el corpus de 2,299 como sustituto.

## Configuración local

En **Buscar artículos → Seleccionar CSV histórico…**, seleccionar el CSV
autorizado fuera de cualquier repositorio Git. La ruta se guarda solamente en
la base local de la revisión (`meta.screening_corpus_config`). El archivo se
abre para lectura, no se copia a `assets` ni se escriben decisiones en él.

Se exige SHA-256:

`d9dd1c23220a888fd94fa77ce455c9c03189495ff010047b5a09033c291d2405`

También se validan 2,299 filas, 2,299 PMIDs presentes y únicos, 2,216 DOI presentes
y únicos después de normalización, y títulos presentes. El hash se verifica
antes y después de leer, al importar y antes de confirmar el lote en SQLite.
Si falta el archivo, está alterado o no se ha configurado, la importación se
detiene con un mensaje. No se usa la biblioteca de 142 como sustituto.

El índice reconstruible ocupa la tabla `screening_corpus` de `mirips_review.db`
en la carpeta local de revisión, fuera de Git. Volver a seleccionar el CSV
válido reconstruye el índice mediante una transacción. La tabla preexistente
`historical_records` conserva los 142 sin reemplazos ni modificaciones.
El corpus real no es un fixture de pruebas ni se incluye en el ejecutable.

## Matching y decisiones

1. PMID normalizado idéntico.
2. DOI normalizado idéntico: prefijo `doi:`, URL del resolver y diferencias de
   mayúsculas no generan identidades diferentes.
3. Sin identificadores suficientes: título normalizado idéntico (al menos 20
   caracteres), año coincidente y autores compatibles; una revista presente
   en ambos registros debe coincidir. Autores compatibles significa al menos
   un token de autor compartido conforme al normalizador existente.

Los identificadores contradictorios o varias identidades candidatas nunca se
confirman automáticamente. Un título exacto con metadatos insuficientes queda
como `POSSIBLE_DUPLICATE`. Para títulos similares se conserva la búsqueda por
las tres primeras palabras significativas: similitud de SequenceMatcher ≥0.92,
al menos un apoyo bibliográfico y ninguna contradicción de metadatos. Ese
parecido solo propone una revisión, nunca fusiona registros.

Solo `NEW_RECORD` entra al nuevo screening. `ALREADY_SCREENED` expresa pertenencia
documental, nunca INCLUDE o EXCLUDE. Los campos heurísticos del CSV se ignoran.
`original_mirips_evidence` es YES/NO; ante una relación ambigua se conserva
UNCONFIRMED para no inventar una pertenencia. Una publicación original que no
aparece en el corpus sigue perteneciendo a los 142.

Una decisión previa se conserva como dato de auditoría aunque después se confirme
que el artículo pertenecía al corpus histórico. Esa decisión no se borra ni se
convierte en EXCLUDE, pero el registro deja de ser elegible para nueva extracción
y para el cálculo ampliado. La elegibilidad exige simultáneamente
`duplicate_status=NEW_RECORD` y una relación explícita de no pertenencia al corpus.

Los lotes nuevos acumulan todas las bases, identificadores de recuperación,
archivos, fechas y registros de importación. No borran decisiones anteriores.
Al configurar el corpus sobre una revisión existente, las decisiones humanas
se preservan. Los conflictos se listan en `existing_decisions_preserved` y la
pertenencia histórica impide devolverlos automáticamente al nuevo screening.
Las resoluciones humanas de duplicados sobreviven a reimportaciones y a la
reconstrucción del índice.

## Auditoría local y límites

**Exportar auditoría de bibliotecas…** produce JSON con todas las publicaciones
de evidencia, coincidencias, no encontradas, ambigüedades, discrepancias y la
procedencia disponible. También exporta el índice bibliográfico de screening
como CSV local. Las salidas deben permanecer fuera de Git.

La ausencia de coincidencia no demuestra el origen de una publicación:
sin documentación explícita su procedencia queda no determinada. La auditoría
no corrige identificadores, no modifica membresías y no recalcula MIRIPS.

Las funciones antiguas de importación a bajo nivel se conservan para pruebas y
compatibilidad; el flujo de importación de escritorio usa obligatoriamente el
corpus configurado. La aplicación sigue necesitando la biblioteca original
autorizada de 142 para inicializar una revisión real. No se crean sustitutos.

## Validación

`python -B -m unittest discover -s tests -p test_historical_corpus.py -v`

Las pruebas nuevas solo usan registros sintéticos y carpetas temporales. Las
pruebas científicas existentes no se cambian. La reproducción de los 30 CSV
originales requiere los assets autorizados completos; una prueba omitida por
ausencia de datos no acredita identidad científica.
