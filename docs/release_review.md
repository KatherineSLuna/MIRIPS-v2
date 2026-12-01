# Clean-start release verification

Version 2.1.2 retains the approved IBM Plex Sans typography and slate palette.
Normal startup opens the welcome screen, with no project loaded. Demonstration
status is stored only on an explicitly created, separate fictional project.
Legacy demonstration environment variables cannot activate it.

Release checks cover clean startup, zero-record projects, reopening existing
reviews, demo/research switching, exclusion reasons, isolated exports, restored
demo markers, rejection of marked example imports, six demo chart views, font
resolution and minimum/default window layouts. The engine remains unchanged.

The release tree excludes Git history, private assets, databases, article files,
exports, credentials and local launch wrappers that opened preloaded projects.
Only code, public documentation/licences, fonts and synthetic test code are
published. Existing local repositories, frozen research data and remotes are
preserved.

Private-reference regression tests must be explicitly skipped on a public clone
without the authorized assets. Skips are not claims of scientific validation.
Windows DPAPI and institutional-provider access have platform/entitlement
limitations. See the final local verification report for executed counts;
remote CI results must be distinguished from those local checks.

No official MIRIPS score, ranking, PRISMA, QUADAS-3 or ratification is changed.
