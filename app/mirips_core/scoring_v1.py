from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import median

from .io import (
    as_decimal,
    as_int,
    clean,
    competition_ranks,
    decimal_text,
    natural_key,
    read_csv,
    split_semicolon,
    unique_order,
    write_csv,
    yes,
)


SCORE_FIELDS = [
    "RANK", "canonical_miRNA", "K_TESTED", "K_SUPPORT", "N_INDEPENDENT_SITES",
    "N_COUNTRIES", "VALIDATION_LEVEL_MAX", "HEALTHY_COMPARATOR",
    "BENIGN_PREMALIGNANT_COMPARATOR", "EARLY_GC_EVIDENCE", "PRETREATMENT_EVIDENCE",
    "DESIGN_LEVEL", "AUC_MIRIPS", "N_EFF_TOTAL", "N_EFF_UNRESOLVED_COHORTS",
    "REPRODUCIBILITY_CLASS", "SCORE_REPLICATION_SUPPORTING_COHORTS",
    "SCORE_REPLICATION_SITES", "SCORE_REPLICATION_COUNTRIES",
    "SCORE_REPLICATION_AND_INDEPENDENCE", "SCORE_VALIDATION_STRENGTH",
    "SCORE_COMPARATOR_QUALITY", "SCORE_EARLY_GC_EVIDENCE",
    "SCORE_TIMING_BLOOD_SAMPLE", "SCORE_CLINICAL_DESIGN", "SCORE_CLINICAL_RELEVANCE",
    "SCORE_INDIVIDUAL_DIAGNOSTIC_PERFORMANCE", "SCORE_CLINICAL_EVIDENCE_SIZE",
    "SCORE_DIRECTION_REPRODUCIBILITY", "MIRIPS_TOTAL", "TIER",
]

COMPONENT_EXTRA_FIELDS = [
    "TRACE_ROWS", "EFFECTIVE_COHORT_UNITS", "SUPPORTING_COHORT_UNITS",
    "N_EFF_CONTRIBUTING_UNITS", "N_EFF_SUPPRESSED_UNITS", "AUC_ELIGIBLE_COHORT_UNITS",
    "AUC_VALUES_USED", "SITE_KEYS_USED", "COUNTRY_KEYS_USED", "VALIDATION_LEVELS_OBSERVED",
    "COMPARATOR_CLASSES_OBSERVED", "TIMING_MAX_SOURCE_ROWS", "DESIGN_MAX_SOURCE_ROWS",
    "PANEL_CONTEXT_ROWS_IGNORED", "CONTEXT_LEDGER_ROWS_IGNORED", "SCORE_MAXIMUM_CALENDAR",
]

CHANGELOG_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "BASELINE_STATUS", "OLD_BASELINE_RANK",
    "NEW_DEFINITIVE_RANK", "DELTA_RANK", "OLD_BASELINE_MIRIPS_TOTAL",
    "NEW_DEFINITIVE_MIRIPS_TOTAL", "DELTA_MIRIPS_TOTAL", "OLD_BASELINE_TIER",
    "NEW_DEFINITIVE_TIER", "TIER_TRANSITION", "OLD_K_TESTED", "NEW_K_TESTED",
    "OLD_K_SUPPORT", "NEW_K_SUPPORT", "OLD_N_EFF_TOTAL", "NEW_N_EFF_TOTAL",
    "OLD_AUC_MIRIPS", "NEW_AUC_MIRIPS", "OLD_TIMING_SCORE", "NEW_TIMING_SCORE",
    "DELTA_TIMING_SCORE", "OLD_DESIGN_SCORE", "NEW_DESIGN_SCORE", "DELTA_DESIGN_SCORE",
    "CHANGE_DRIVERS",
]

VALIDATION_POINTS = {
    "NO_REPORTADO": 0,
    "NO_SEPARATE_VALIDATION": 0,
    "INTERNAL_COMBINED_PHASE": 4,
    "INTERNAL_SPLIT": 4,
    "INDEPENDENT_SAME_STUDY_PHASE": 7,
    "INDEPENDENT_SAME_CENTER": 7,
    "EXTERNAL_SAME_REGION": 7,
    "BLINDED_VERIFICATION": 7,
}

VALIDATION_PRIORITY = [
    "NO_REPORTADO", "NO_SEPARATE_VALIDATION", "INTERNAL_COMBINED_PHASE", "INTERNAL_SPLIT",
    "INDEPENDENT_SAME_CENTER", "INDEPENDENT_SAME_STUDY_PHASE", "EXTERNAL_SAME_REGION",
    "BLINDED_VERIFICATION",
]


def support_points(k: int) -> int:
    if k <= 0:
        return 0
    if k == 1:
        return 5
    if k == 2:
        return 9
    if k == 3:
        return 13
    if k == 4:
        return 17
    if k == 5:
        return 20
    return 22


def site_points(k: int) -> int:
    return 0 if k <= 1 else 2 if k == 2 else 4 if k == 3 else 5


def country_points(k: int) -> int:
    return 0 if k <= 1 else 2 if k == 2 else 3


def auc_points(value: Decimal | None) -> int:
    if value is None or value < Decimal("0.60"):
        return 0
    if value < Decimal("0.65"):
        return 2
    if value < Decimal("0.70"):
        return 4
    if value < Decimal("0.75"):
        return 6
    if value < Decimal("0.80"):
        return 8
    if value < Decimal("0.85"):
        return 10
    if value < Decimal("0.90"):
        return 12
    if value < Decimal("0.95"):
        return 14
    return 15


def n_eff_points(value: int) -> int:
    # Definitive historical calendar: the >=400 bracket is capped at 9.
    if value < 20:
        return 0
    if value < 40:
        return 1
    if value < 75:
        return 2
    if value < 125:
        return 4
    if value < 200:
        return 6
    if value < 400:
        return 8
    return 9


def tier(score: int) -> str:
    if score >= 80:
        return "Tier A"
    if score >= 65:
        return "Tier B"
    if score >= 50:
        return "Tier C"
    if score >= 35:
        return "Tier D"
    return "Tier E"


def _median(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / Decimal(2)


def _direction(rows: list[dict[str, str]]) -> tuple[str, int]:
    if len(rows) == 1:
        return "SINGLE_COHORT_TESTED", 2
    support = [row for row in rows if yes(row.get("COUNTS_TO_SUPPORT_EFFECTIVE"))]
    if not support:
        return "MOSTLY_NULL_OR_NOT_REPRODUCED", 0
    directions: list[str] = []
    unresolved = False
    # The frozen implementation adjudicated direction from supporting units.
    # Non-supporting units contribute a null result, but their reported sign is
    # not treated as a contrary replicated direction. A supporting unit without
    # an interpretable sign is conservatively classified as mixed.
    for row in support:
        value = clean(row.get("DIRECTION")).upper()
        if value == "UP_BORDERLINE":
            value = "UP"
        if value in {"UP", "DOWN"}:
            directions.append(value)
        else:
            unresolved = True
    counts = Counter(directions)
    if unresolved:
        return "MIXED_NO_DOMINANT_PATTERN", 2
    if len(counts) == 1:
        if len(support) == len(rows):
            return "ALL_SIGNIFICANT_SAME_DIRECTION", 10
        return "CONSISTENT_DIRECTION_WITH_NULL_RESULTS", 8
    if len(counts) == 2 and counts["UP"] != counts["DOWN"]:
        return "DOMINANT_DIRECTION_WITH_CONTRARY_COHORT", 5
    return "MIXED_NO_DOMINANT_PATTERN", 2


def _validation(rows: list[dict[str, str]]) -> tuple[str, int, list[str]]:
    observed = unique_order(clean(row.get("VALIDATION_LEVEL")) for row in rows)
    if not observed:
        return "NO_REPORTADO", 0, []
    best = max(
        observed,
        key=lambda value: (
            VALIDATION_POINTS.get(value, 0),
            VALIDATION_PRIORITY.index(value) if value in VALIDATION_PRIORITY else -1,
        ),
    )
    return best, VALIDATION_POINTS.get(best, 0), observed


def _comparator(rows: list[dict[str, str]]) -> tuple[str, str, int, list[str]]:
    healthy = any(yes(row.get("HEALTHY_COMPARATOR")) for row in rows)
    benign = any(yes(row.get("BENIGN_PREMALIGNANT_COMPARATOR")) for row in rows)
    premalignant = any(yes(row.get("PREMALIGNANT_COMPARATOR")) for row in rows)
    clinical = any(yes(row.get("CLINICAL_NON_GC_COMPARATOR")) for row in rows)
    if healthy and benign:
        points = 6
    elif premalignant:
        points = 5
    elif benign:
        points = 4
    elif clinical:
        points = 3
    elif healthy:
        points = 1
    else:
        points = 0
    observed = unique_order(clean(row.get("COMPARATOR_CLASS")) for row in rows)
    return "YES" if healthy else "NO", "YES" if benign else "NO", points, observed


def _early(rows: list[dict[str, str]]) -> tuple[str, int]:
    if any(yes(row.get("FORMAL_EARLY_GC_ROC")) for row in rows):
        return "FORMAL_EARLY_GC_ROC_VS_CONTROL", 5
    if any(clean(row.get("EARLY_GC")).upper() == "YES" for row in rows):
        return "DIRECT_EARLY_GC_VS_CONTROL", 3
    return "NONE", 0


def _source_rows(rows: list[dict[str, str]], field: str, maximum: int) -> str:
    if maximum <= 0:
        return ""
    values = []
    for row in rows:
        if as_int(row.get(field)) == maximum:
            phase = clean(row.get("SOURCE_PHASE_ID")) or clean(row.get("COHORT_CLUSTER_ID"))
            values.append(f"{clean(row.get('SOURCE_PMID'))}:{phase}")
    return "; ".join(unique_order(values))


def score_group(rows: list[dict[str, str]], context_count: int = 0) -> dict[str, object]:
    tested = [row for row in rows if yes(row.get("COUNTS_TO_K_TESTED_EFFECTIVE"))]
    supporting = [row for row in tested if yes(row.get("COUNTS_TO_SUPPORT_EFFECTIVE"))]
    n_rows = [row for row in tested if yes(row.get("COUNTS_TO_N_EFF_EFFECTIVE"))]
    k_tested = len(tested)
    k_support = len(supporting)
    sites = unique_order(clean(row.get("SITE_EFFECTIVE_FOR_SCORE")) for row in tested)
    countries = unique_order(country for row in tested for country in split_semicolon(row.get("COUNTRIES_EFFECTIVE_FOR_SCORE")))
    validation, validation_score, validation_observed = _validation(tested)
    healthy, benign, comparator_score, comparator_observed = _comparator(tested)
    early, early_score = _early(tested)
    timing_score = max((as_int(row.get("TIMING_SCORE_EFFECTIVE")) for row in tested), default=0)
    timing = {4: "PREDIAGNOSTIC", 2: "PRETREATMENT_PREOPERATIVE"}.get(timing_score, "NONE")
    design_score = max((as_int(row.get("DESIGN_SCORE_EFFECTIVE")) for row in tested), default=0)
    design = "PROSPECTIVE_RECRUITMENT_OR_VALIDATION" if design_score == 2 else "POPULATION_BASED_LONGITUDINAL_PREDIAGNOSTIC" if design_score == 3 else "RETROSPECTIVE_CONVENIENCE_OR_UNREPORTED"
    auc_rows = [row for row in tested if as_decimal(row.get("COHORT_AUC_AGGREGATE")) is not None]
    auc_values = [as_decimal(row.get("COHORT_AUC_AGGREGATE")) for row in auc_rows]
    auc_values = [value for value in auc_values if value is not None]
    auc = _median(auc_values)
    n_eff_total = sum(as_int(row.get("N_EFF")) for row in n_rows)
    n_eff_unresolved = sum(1 for row in n_rows if as_decimal(row.get("N_EFF")) is None)
    reproducibility, direction_score = _direction(tested)
    replication_support = support_points(k_support)
    replication_sites = site_points(len(sites))
    replication_countries = country_points(len(countries))
    replication_total = replication_support + replication_sites + replication_countries
    clinical_total = comparator_score + early_score + timing_score + design_score
    diagnostic_score = auc_points(auc)
    evidence_size_score = n_eff_points(n_eff_total)
    total = replication_total + validation_score + clinical_total + diagnostic_score + evidence_size_score + direction_score
    panel_context = sum(1 for row in rows if clean(row.get("PANEL_AUC_CONTEXT_ONLY")) not in {"", "NA"})
    result: dict[str, object] = {
        "canonical_miRNA": clean(rows[0].get("canonical_miRNA")),
        "K_TESTED": k_tested,
        "K_SUPPORT": k_support,
        "N_INDEPENDENT_SITES": len(sites),
        "N_COUNTRIES": len(countries),
        "VALIDATION_LEVEL_MAX": validation,
        "HEALTHY_COMPARATOR": healthy,
        "BENIGN_PREMALIGNANT_COMPARATOR": benign,
        "EARLY_GC_EVIDENCE": early,
        "PRETREATMENT_EVIDENCE": timing,
        "DESIGN_LEVEL": design,
        "AUC_MIRIPS": decimal_text(auc),
        "N_EFF_TOTAL": n_eff_total,
        "N_EFF_UNRESOLVED_COHORTS": n_eff_unresolved,
        "REPRODUCIBILITY_CLASS": reproducibility,
        "SCORE_REPLICATION_SUPPORTING_COHORTS": replication_support,
        "SCORE_REPLICATION_SITES": replication_sites,
        "SCORE_REPLICATION_COUNTRIES": replication_countries,
        "SCORE_REPLICATION_AND_INDEPENDENCE": replication_total,
        "SCORE_VALIDATION_STRENGTH": validation_score,
        "SCORE_COMPARATOR_QUALITY": comparator_score,
        "SCORE_EARLY_GC_EVIDENCE": early_score,
        "SCORE_TIMING_BLOOD_SAMPLE": timing_score,
        "SCORE_CLINICAL_DESIGN": design_score,
        "SCORE_CLINICAL_RELEVANCE": clinical_total,
        "SCORE_INDIVIDUAL_DIAGNOSTIC_PERFORMANCE": diagnostic_score,
        "SCORE_CLINICAL_EVIDENCE_SIZE": evidence_size_score,
        "SCORE_DIRECTION_REPRODUCIBILITY": direction_score,
        "MIRIPS_TOTAL": total,
        "TIER": tier(total),
        "TRACE_ROWS": len(rows),
        "EFFECTIVE_COHORT_UNITS": k_tested,
        "SUPPORTING_COHORT_UNITS": k_support,
        "N_EFF_CONTRIBUTING_UNITS": len(n_rows),
        "N_EFF_SUPPRESSED_UNITS": sum(
            1 for row in tested if not yes(row.get("COUNTS_TO_N_EFF_EFFECTIVE"))
        ),
        "AUC_ELIGIBLE_COHORT_UNITS": len(auc_values),
        "AUC_VALUES_USED": "; ".join(decimal_text(value) for value in auc_values),
        "SITE_KEYS_USED": "; ".join(sites),
        "COUNTRY_KEYS_USED": "; ".join(countries),
        "VALIDATION_LEVELS_OBSERVED": "; ".join(validation_observed),
        "COMPARATOR_CLASSES_OBSERVED": "; ".join(comparator_observed),
        "TIMING_MAX_SOURCE_ROWS": _source_rows(tested, "TIMING_SCORE_EFFECTIVE", timing_score),
        "DESIGN_MAX_SOURCE_ROWS": _source_rows(tested, "DESIGN_SCORE_EFFECTIVE", design_score),
        "PANEL_CONTEXT_ROWS_IGNORED": panel_context,
        "CONTEXT_LEDGER_ROWS_IGNORED": context_count,
        "SCORE_MAXIMUM_CALENDAR": 91,
    }
    return result


def calculate_scores(trace_rows: list[dict[str, str]], context_rows: list[dict[str, str]] | None = None) -> dict[str, list[dict[str, object]]]:
    grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in trace_rows:
        grouped[(clean(row.get("ANALYSIS_SET")), clean(row.get("canonical_miRNA")))].append(row)
    # The frozen component audit reports ignored context rows per miRNA for
    # both analysis sets, including rows explicitly marked not applicable to a
    # score set. Those rows remain lineage context and are never score inputs.
    context_counts_by_mirna: Counter[str] = Counter()
    for row in context_rows or []:
        context_counts_by_mirna[clean(row.get("canonical_miRNA"))] += 1
    result: dict[str, list[dict[str, object]]] = {}
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        rows = [
            score_group(group, context_counts_by_mirna[mirna])
            for (aset, mirna), group in grouped.items()
            if aset == analysis_set
        ]
        rows.sort(key=lambda row: (-int(row["MIRIPS_TOTAL"]), natural_key(str(row["canonical_miRNA"]))))
        ranks = competition_ranks([int(row["MIRIPS_TOTAL"]) for row in rows])
        for row, rank in zip(rows, ranks):
            row["RANK"] = rank
        result[analysis_set] = rows
    return result


def _build_changelog(
    scores: dict[str, list[dict[str, object]]],
    baseline_by_set: dict[str, list[dict[str, str]]],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    comparisons = [
        ("K_TESTED", "K_TESTED"), ("K_SUPPORT", "K_SUPPORT"), ("N_EFF", "N_EFF_TOTAL"),
        ("AUC", "AUC_MIRIPS"), ("TIMING", "SCORE_TIMING_BLOOD_SAMPLE"),
        ("DESIGN", "SCORE_CLINICAL_DESIGN"), ("COUNTRIES", "N_COUNTRIES"),
        ("SITES", "N_INDEPENDENT_SITES"),
    ]
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        baseline = {clean(row["canonical_miRNA"]): row for row in baseline_by_set[analysis_set]}
        for new in scores[analysis_set]:
            mirna = clean(new["canonical_miRNA"]); old = baseline.get(mirna)
            if old is None:
                rows.append({
                    "ANALYSIS_SET": analysis_set, "canonical_miRNA": mirna,
                    "BASELINE_STATUS": "NEW_IN_DEFINITIVE_EXTENDED146", "OLD_BASELINE_RANK": "NA",
                    "NEW_DEFINITIVE_RANK": new["RANK"], "DELTA_RANK": "NA",
                    "OLD_BASELINE_MIRIPS_TOTAL": "NA", "NEW_DEFINITIVE_MIRIPS_TOTAL": new["MIRIPS_TOTAL"],
                    "DELTA_MIRIPS_TOTAL": "NA", "OLD_BASELINE_TIER": "NA", "NEW_DEFINITIVE_TIER": new["TIER"],
                    "TIER_TRANSITION": "NEW_IN_DEFINITIVE_EXTENDED146", "OLD_K_TESTED": "NA", "NEW_K_TESTED": new["K_TESTED"],
                    "OLD_K_SUPPORT": "NA", "NEW_K_SUPPORT": new["K_SUPPORT"], "OLD_N_EFF_TOTAL": "NA",
                    "NEW_N_EFF_TOTAL": new["N_EFF_TOTAL"], "OLD_AUC_MIRIPS": "NA", "NEW_AUC_MIRIPS": new["AUC_MIRIPS"],
                    "OLD_TIMING_SCORE": "NA", "NEW_TIMING_SCORE": new["SCORE_TIMING_BLOOD_SAMPLE"],
                    "DELTA_TIMING_SCORE": "NA", "OLD_DESIGN_SCORE": "NA", "NEW_DESIGN_SCORE": new["SCORE_CLINICAL_DESIGN"],
                    "DELTA_DESIGN_SCORE": "NA", "CHANGE_DRIVERS": "NEWLY_RANKABLE_AFTER_RESCUE_OR_NEW47_INTEGRATION",
                })
                continue
            drivers = [label for label, field in comparisons if clean(old.get(field)) != clean(new.get(field))]
            rows.append({
                "ANALYSIS_SET": analysis_set, "canonical_miRNA": mirna,
                "BASELINE_STATUS": "PRESENT_IN_FROZEN_BASELINE99_SCORE",
                "OLD_BASELINE_RANK": old["RANK"], "NEW_DEFINITIVE_RANK": new["RANK"],
                "DELTA_RANK": as_int(new["RANK"]) - as_int(old["RANK"]),
                "OLD_BASELINE_MIRIPS_TOTAL": old["MIRIPS_TOTAL"], "NEW_DEFINITIVE_MIRIPS_TOTAL": new["MIRIPS_TOTAL"],
                "DELTA_MIRIPS_TOTAL": as_int(new["MIRIPS_TOTAL"]) - as_int(old["MIRIPS_TOTAL"]),
                "OLD_BASELINE_TIER": old["TIER"], "NEW_DEFINITIVE_TIER": new["TIER"],
                "TIER_TRANSITION": "NO_CHANGE" if old["TIER"] == new["TIER"] else f"{old['TIER']} -> {new['TIER']}",
                "OLD_K_TESTED": old["K_TESTED"], "NEW_K_TESTED": new["K_TESTED"],
                "OLD_K_SUPPORT": old["K_SUPPORT"], "NEW_K_SUPPORT": new["K_SUPPORT"],
                "OLD_N_EFF_TOTAL": old["N_EFF_TOTAL"], "NEW_N_EFF_TOTAL": new["N_EFF_TOTAL"],
                "OLD_AUC_MIRIPS": old["AUC_MIRIPS"], "NEW_AUC_MIRIPS": new["AUC_MIRIPS"],
                "OLD_TIMING_SCORE": old["SCORE_TIMING_BLOOD_SAMPLE"], "NEW_TIMING_SCORE": new["SCORE_TIMING_BLOOD_SAMPLE"],
                "DELTA_TIMING_SCORE": as_int(new["SCORE_TIMING_BLOOD_SAMPLE"]) - as_int(old["SCORE_TIMING_BLOOD_SAMPLE"]),
                "OLD_DESIGN_SCORE": old["SCORE_CLINICAL_DESIGN"], "NEW_DESIGN_SCORE": new["SCORE_CLINICAL_DESIGN"],
                "DELTA_DESIGN_SCORE": as_int(new["SCORE_CLINICAL_DESIGN"]) - as_int(old["SCORE_CLINICAL_DESIGN"]),
                "CHANGE_DRIVERS": "; ".join(drivers) if drivers else "NO_SCORE_CHANGE",
            })
    return rows


def run(
    trace_path: Path,
    context_path: Path,
    output_dir: Path,
    baseline_main_path: Path | None = None,
    baseline_hc_path: Path | None = None,
) -> dict[str, Path]:
    trace = read_csv(trace_path)
    context = read_csv(context_path)
    scores = calculate_scores(trace, context)
    paths: dict[str, Path] = {}
    for analysis_set, filename in [
        ("MAIN", "MIRIPS_SCORE_MAIN_EXTENDED146_DEFINITIVE_v1.csv"),
        ("HIGH_CONFIDENCE", "MIRIPS_SCORE_HIGH_CONFIDENCE_EXTENDED146_DEFINITIVE_v1.csv"),
    ]:
        path = output_dir / filename
        write_csv(path, scores[analysis_set], SCORE_FIELDS)
        paths[analysis_set] = path
    component_rows = []
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        for row in scores[analysis_set]:
            component_rows.append({"ANALYSIS_SET": analysis_set, **row})
    component_path = output_dir / "MIRIPS_EXTENDED146_DEFINITIVE_SCORE_COMPONENT_AUDIT_v1.csv"
    write_csv(component_path, component_rows, ["ANALYSIS_SET", *SCORE_FIELDS, *COMPONENT_EXTRA_FIELDS])
    paths["COMPONENT_AUDIT"] = component_path
    if baseline_main_path is not None and baseline_hc_path is not None:
        changelog_path = output_dir / "MIRIPS_EXTENDED146_DEFINITIVE_SCORE_CHANGELOG_v1.csv"
        write_csv(
            changelog_path,
            _build_changelog(scores, {"MAIN": read_csv(baseline_main_path), "HIGH_CONFIDENCE": read_csv(baseline_hc_path)}),
            CHANGELOG_FIELDS,
        )
        paths["CHANGELOG"] = changelog_path
    return paths
