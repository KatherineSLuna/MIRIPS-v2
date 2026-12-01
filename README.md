# MIRIPS v2 — evidence review workspace

Local desktop software for bibliographic imports, duplicate review, human
screening, full-text tracking, exclusion reasons and project statistics.
English interface, IBM Plex Sans and the approved navy/slate palette.

**Scientific boundary:** the retained legacy engine is **not the official MIRIPS
v1.4.6 analytical implementation**. It does not reproduce its eight-domain
scoring, ranking, PRISMA or QUADAS-3. Generic projects do not run that engine.
See [scoring boundary](docs/scoring_boundary.md).

## Start normally

Requires Python 3.12, Tcl/Tk and a graphical desktop. From this folder:

```sh
python -m venv .venv
```

Activate with `source .venv/bin/activate` on macOS/Linux, or
`.venv\Scripts\Activate.ps1` in Windows PowerShell. Then:

```sh
python -m pip install -r requirements.txt
python main.py
```

The macOS launcher `ABRIR_MIRIPS_V2.command` opens the same normal application.
It never selects a project automatically. Native file dialogs follow the OS.

## Create or open a review

1. Choose **Create project** on the welcome screen.
2. Enter a name and choose a parent folder **outside the code repository**.
3. Set reviewer and eligibility criteria in **Projects and criteria**.
4. Import your own exports using **Bibliographic search**, or configure an
   available provider. New projects contain **zero preloaded articles,
   decisions, histories or example statistics**.
5. Review duplicate candidates, screen titles/abstracts and document retrieval
   and full-text eligibility. Exclusions need a reason; **Other** needs an
   explanation. **Uncertain** and **Skipped** are not exclusions.

**Open existing project** selects a folder containing `mirips_review.db`.
No globally remembered project or demonstration environment variable is used.
Counts and exports come only from the selected project. Back up or copy an
important old project before opening it; schema migrations preserve a backup.
**Import backup ZIP** restores into a new folder, never over an existing review.

## Optional demonstration

Choose **Open demo project** on the welcome screen and select a parent folder.
A new uniquely named `MIRIPS_demo_…` folder is created. Only this explicitly
marked project shows **DEMONSTRATION · FICTIONAL DATA**.

It contains 12 generated training records, not real publications. Screening
Overview and Results offer six fictional chart views: overview, illustrative
results, exclusion reasons, source counts, stage progress and workflow.
The fixed charts are separate from the editable training records; **Current
project statistics** shows the latter. Indices are arbitrary illustrations,
not MIRIPS scores. Online searches and retrieval are disabled in demo projects.

Demo status belongs to the project, not the process or environment. Opening a
normal project removes the fictional banners and chart views. Marked demo
records cannot be imported into a research project. Restored demo backups keep
their demo marker. Research exports never consult another project or the chart
fixtures.

## Privacy and operational limits

- No project databases, imported articles, credentials, research fixtures or
  official frozen results are distributed. Keep projects outside this checkout.
- API credentials stay separate from backups. Protected persistent storage uses
  Windows DPAPI; it is unavailable on macOS/Linux.
- Provider APIs require appropriate keys and entitlements. Scopus, Embase and
  Web of Science lack live institutional end-to-end certification. Existing
  file importers remain available. See [providers](docs/providers.md).
- Overview counts concern records/reports, not automatically independent studies
  or a certified PRISMA flow.
- Historical identifiers, schema values and export filenames are retained for
  compatibility. Investigator-authored text is not translated or recoded.
- This application is research-support software, not a clinical diagnostic device.

## Tests

```sh
python tools/test_runner.py
```

Tests use isolated credentials and temporary synthetic projects. Tk lifecycles
run in separate processes. Tests requiring private legacy reference assets are
explicitly skipped when those assets are unavailable; never add research data
to Git to enable them. See [release checks](docs/release_review.md).

## Attribution and licences

Eduardo Villanueva (**Lalitotaquitoo**) developed the original application during
his social service. The investigator has authorized modification and publication;
his contribution remains acknowledged. The app also reuses code from
[KatherineSLuna/MIRIPS](https://github.com/KatherineSLuna/MIRIPS).
See [NOTICE](NOTICE.md) and the Apache-2.0 [licence](LICENSE).
These licences do not grant redistribution rights for articles or private data.
Unmodified IBM Plex Sans is bundled under SIL Open Font License 1.1, with its
licence and provenance in `assets/fonts/ibm-plex-sans/`.
