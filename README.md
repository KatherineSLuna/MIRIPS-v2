# MIRIPS v2 — systematic review workspace

**MIRIPS v2 is exclusively a tool for searching, managing and screening
publications in systematic reviews, on any research topic.** Researchers define
their own eligibility criteria and make the decisions.

The application does not score or prioritize biomarkers, rank miRNAs, implement
scientific scoring domains, or make automated scientific inclusion decisions.

## What the application does

- Search PubMed/MEDLINE, Europe PMC, Scopus, Embase and Web of Science through
  supported provider APIs, subject to keys and institutional entitlement.
- Import bibliographic exports and retain source/query provenance.
- Resolve confirmed duplicates and flag uncertain matches for human review.
- Support title/abstract screening, full-text retrieval and eligibility assessment.
- Require explicit exclusion reasons and justification for Other.
- Retain reviewer notes, decision history and stage-specific retrieval records.
- Display project-level statistics and exclusion summaries.
- Export records, decisions, provenance and audit history; create portable backups.
- Provide a general full-text reader without biomarker extraction or scoring.

Counts concern records and reports, not automatically independent clinical
studies or a certified PRISMA reconstruction. The software makes no claim to
complete or modify an external systematic review's scientific reporting.

## Start with a clean workspace

Requires Python 3.12, Tcl/Tk and a graphical desktop:

```sh
python -m venv .venv
```

Activate with `source .venv/bin/activate` on macOS/Linux, or
`.venv\Scripts\Activate.ps1` in Windows PowerShell, then:

```sh
python -m pip install -r requirements.txt
python main.py
```

The normal application opens a welcome screen with no project or sample data.
The optional macOS launcher `ABRIR_MIRIPS_V2.command` starts the same normal app.

1. Choose **Create project**, enter a name and choose a parent folder outside
   the code checkout.
2. Set your reviewer, protocol criteria and exclusion-reason catalogue in
   **Projects and criteria**.
3. Set provider-specific queries in **Bibliographic search** or import your own
   exports. No disease, biomarker, date range or research topic is preselected.
   Provider connection tests use the query you supply; configure it first.
4. Review duplicate candidates, then screen titles/abstracts and assess retrieved
   full texts. Uncertain and Skipped are not exclusions.
5. Use **Statistics**, **Screening Overview** and **Export and backup** to review
   and preserve your work.

**Open existing project** selects a folder containing `mirips_review.db`.
**Import backup ZIP** restores into a new folder, never over an existing project.
Back up important projects before upgrading. Original criteria, notes, identities,
decisions and reasons are not silently rewritten.

## Optional demonstration

Choose **Open demo project** explicitly. A new separate fictional workspace is
labelled **DEMONSTRATION · FICTIONAL DATA**. It contains training records and five
selection/workflow chart examples. There are no candidate scores or rankings.
Charts are separate from the editable training records; **Current project
statistics** shows the latter. Online searching is disabled in demonstration
projects. Normal projects cannot import the marked fictional records.

## Upgrade from the earlier application

The former Results/scoring workspace has been retired; Statistics shows
operational project counts instead. Saved links to the old Results page open
Statistics. Calculation engines, biomarker extraction forms, candidate-index
charts and topic-specific prescreening utilities are not part of the current
application tree or package. No replacement scoring engine is planned here.

Existing legacy data tables and previously saved output files are not deleted.
They are retained as opaque historical data, without interpretation or
recalculation. When present, `legacy_project_data.json` exports the historical
tables; complete backups also preserve the existing project files. Their
presence does not reactivate the removed functionality.

The original research code and frozen scientific analyses are separate and
were not modified. Previous Git commits remain historical provenance; this
update does not rewrite Git history.

## Privacy, design and provider limits

### Export names and compatibility

Exports use English primary names, including `new_records.csv`,
`title_abstract_decisions.csv`, `full_text_tracking.csv`,
`full_text_decisions.csv`, `search_provenance.csv`, `prisma_summary.json`
and `README.txt`. Every renamed file also has a byte-identical copy under its
previous name. The generated README lists all mappings. These compatibility
copies contain the same records; do not concatenate them as additional data.

Database schemas, column names, status IDs, stored reasons and earlier exports
are unchanged. The internal working file `estado_actual_screening.csv`, the
`revision_` export-folder prefix, attachment paths and backup member names
remain stable for existing projects. No historical file is renamed in place.

Application-authored labels, reports and error messages use British English.
Historical reasons and investigator-authored content retain their original text.

### Privacy and design

Projects, credentials, articles and scientific datasets are not distributed.
Keep project folders outside Git. API keys stay separate from project backups;
protected persistent storage uses Windows DPAPI and is unavailable on
macOS/Linux. Institutional API entitlements and every export variant have not
been certified end-to-end; see [provider limits](docs/providers.md).
File import and local attachment remain available.

The approved IBM Plex Sans typography, slate/navy palette and compact layout
are retained. Application labels are English; investigator-authored text,
bibliographic content and historical identifiers remain literal. Native file
dialogs follow the operating system.

## Tests and packaging

```sh
python tools/test_runner.py
```

Tests use isolated credentials and temporary synthetic reviews, including a
nonmedical topic and compatibility checks for existing data. No research inputs
are required. See [verification scope](docs/release_review.md).
The Windows packaging specification bundles code, fonts and licences only.

## Attribution and licences

Eduardo Villanueva (**Lalitotaquitoo**) developed the original application during
his social service. His contribution and the investigator's authorisation to
modify and publish the application remain acknowledged.
Reused bibliographic/screening code comes from
[KatherineSLuna/MIRIPS](https://github.com/KatherineSLuna/MIRIPS).

See [NOTICE](NOTICE.md) and the Apache-2.0 [licence](LICENSE).
These licences do not grant redistribution rights for articles or private data.
Unmodified IBM Plex Sans is bundled under SIL Open Font License 1.1, with its
licence and provenance in `assets/fonts/ibm-plex-sans/`.
