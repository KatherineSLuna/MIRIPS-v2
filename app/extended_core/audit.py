"""Extension-specific missing-data guards and observed (not hard-coded) audits."""
from ..mirips_core.io import read_csv, write_csv, as_int, yes
from ..mirips_core import lopo as original_lopo
from . import geographic_robustness as geography

SETS = ("MAIN", "HIGH_CONFIDENCE")


def rewrite(path, transform):
    rows = read_csv(path)
    if rows:
        fields = list(rows[0])
        for row in rows:
            transform(row)
        write_csv(path, rows, fields)


def guard_missing_data(trace, geo, robustness):
    missing_size = {(r["ANALYSIS_SET"], r["canonical_miRNA"]) for r in read_csv(trace)
        if yes(r.get("COUNTS_TO_SUPPORT_EFFECTIVE")) and yes(r.get("COUNTS_TO_N_EFF_EFFECTIVE"))
        and r.get("N_EFF", "") in ("", "NA", "N/A")}
    missing_geo = {(aset, r["canonical_miRNA"]) for aset in SETS for r in read_csv(geo[aset])
        if as_int(r["N_UNRESOLVED_SUPPORT_PUBLICATIONS"]) > 0}
    def guard(row):
        key = (row["ANALYSIS_SET"], row["canonical_miRNA"])
        if key not in missing_size | missing_geo:
            return
        row["LOPO_STRUCTURAL_ROBUSTNESS"] = "NOT_EVALUABLE_MISSING_DATA"
        for field in row:
            if field.endswith("_AND_LOPO_ROBUST") or field.endswith("_AND_LOPO_FRAGILE") or field.endswith("_AND_LOPO_ROBUST_OR_MODERATE"):
                row[field] = "NA"
            if key in missing_size and ("N_EFF" in field or "MOST_STRUCTURALLY_INFLUENTIAL" in field):
                row[field] = "NA"
    for aset in SETS:
        rewrite(robustness[aset], guard)
    rewrite(robustness["DETAIL"], guard)


def update_audit_labels(scores, pubs, geo, robustness, clinical, baseline):
    # Changelogs in the publication compare with an older 99-article baseline.
    # In V2 their comparator must be the complete, protected original result.
    for group, module, base_key in ((geo, geography, "geography"), (robustness, original_lopo, "lopo")):
        rows = []
        for aset in SETS:
            current = {key: read_csv(group[key]) if key == aset else [] for key in SETS}
            old = {r["canonical_miRNA"]: r for r in read_csv(baseline[base_key][aset])}
            rows.extend(module.build_changelog(current, old))
        write_csv(group["CHANGELOG"], rows, module.CHANGELOG_FIELDS)
    def labels(row):
        for field, value in tuple(row.items()):
            if field.startswith("MAIN_HC_") and field.endswith("STATUS"):
                # Detailed MAIN/HC tables contain the actual paired values.
                row[field] = "SEE_MAIN_HC_COMPARISON"
            if field == "HISTORICAL_PARITY_SEMANTICS":
                row[field] = "PROTECTED_V1_COMPARATOR"
            if field == "CHANGE_SUMMARY":
                row[field] = "V2 extension; original v1 retained separately; missing data not inferred"
            if field == "BASELINE_STATUS":
                row[field] = "NEW_IN_V2" if value.startswith("NEW_") else "PRESENT_IN_PROTECTED_V1"
            if field == "CHANGE_DRIVERS" and "NEW47" in value:
                row[field] = "NEW_HUMAN_CONFIRMED_EVIDENCE"
            if field == "HISTORICAL_REFERENCE_STATUS":
                row[field] = "PROTECTED_V1_COMPARATOR" if "NO_" not in value and "NOT_" not in value else "NO_V1_COMPARATOR"
    for group in (scores, pubs, geo, robustness, clinical):
        for path in group.values():
            rewrite(path, labels)
    members = {aset: {r["canonical_miRNA"] for r in read_csv(clinical[aset])
        if r["CORE_ROBUST_CLINICAL_SHORTLIST"] == "YES"} for aset in SETS}
    def integration(row):
        name = row["canonical_miRNA"]
        status = "BOTH_SETS" if all(name in members[a] for a in SETS) else "MAIN_ONLY" if name in members["MAIN"] else "HC_ONLY" if name in members["HIGH_CONFIDENCE"] else "NEITHER"
        for key in ("MAIN_HC_SHORTLIST_STATUS", "MAIN_HC_CORE_STATUS"):
            if key in row:
                row[key] = status
        if "INTEGRATION_STATUS" in row:
            row["INTEGRATION_STATUS"] = "RECALCULATED_LAYERS_WITH_ORIGINAL_RULES_AND_MISSING_DATA_GUARDS"
    for path in clinical.values():
        rewrite(path, integration)
