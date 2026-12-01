from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from ..mirips_core.io import as_int, clean, competition_ranks, natural_key, read_csv, split_semicolon, write_csv, yes
from ..mirips_core.scoring_v1 import support_points


OUTPUT_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE",
    "TIER_DEFINITIVE", "K_TESTED", "K_SUPPORT", "K_TESTED_PUBLICATIONS",
    "K_SUPPORT_PUBLICATIONS", "TESTED_PMIDS", "SUPPORT_PMIDS",
    "SCORE_REPLICATION_SUPPORTING_COHORTS", "PUBLICATION_REPLICATION_SUPPORT_POINTS",
    "PUBLICATION_ADJUSTED_MIRIPS", "PUBLICATION_ADJUSTED_RANK", "DELTA_PUBLICATION_SCORE",
    "DELTA_PUBLICATION_RANK", "N_EFF_TOTAL", "N_COUNTRIES", "N_INDEPENDENT_SITES",
    "AUC_MIRIPS", "SCORE_TIMING_BLOOD_SAMPLE", "SCORE_CLINICAL_DESIGN",
]

CHANGELOG_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "RANK_DEFINITIVE", "PUBLICATION_ADJUSTED_RANK",
    "DELTA_PUBLICATION_RANK", "MIRIPS_TOTAL_DEFINITIVE", "PUBLICATION_ADJUSTED_MIRIPS",
    "DELTA_PUBLICATION_SCORE", "K_TESTED", "K_TESTED_PUBLICATIONS", "K_SUPPORT",
    "K_SUPPORT_PUBLICATIONS", "COHORT_VS_PUBLICATION_SUPPORT_RELATION",
    "SCORE_REPLICATION_SUPPORTING_COHORTS", "PUBLICATION_REPLICATION_SUPPORT_POINTS",
    "TESTED_PMIDS", "SUPPORT_PMIDS", "TOP20_DEFINITIVE_RECORD", "FRAGILITY_LOSS_GE4",
    "FRAGILITY_RANK_LOSS_GE5", "FRAGILITY_SUPPORT_PUBLICATIONS_LE2",
    "FRAGILITY_SINGLE_SUPPORT_PUBLICATION", "FRAGILITY_SAME_SCORE", "CHANGE_SUMMARY",
]

COMPARISON_FIELDS = [
    "canonical_miRNA", "MAIN_RANK_DEFINITIVE", "MAIN_MIRIPS_TOTAL_DEFINITIVE",
    "MAIN_TIER_DEFINITIVE", "MAIN_K_TESTED_PUBLICATIONS", "MAIN_K_SUPPORT_PUBLICATIONS",
    "MAIN_TESTED_PMIDS", "MAIN_SUPPORT_PMIDS", "MAIN_PUBLICATION_REPLICATION_SUPPORT_POINTS",
    "MAIN_PUBLICATION_ADJUSTED_MIRIPS", "MAIN_PUBLICATION_ADJUSTED_RANK",
    "HC_RANK_DEFINITIVE", "HC_MIRIPS_TOTAL_DEFINITIVE", "HC_TIER_DEFINITIVE",
    "HC_K_TESTED_PUBLICATIONS", "HC_K_SUPPORT_PUBLICATIONS", "HC_TESTED_PMIDS",
    "HC_SUPPORT_PMIDS", "HC_PUBLICATION_REPLICATION_SUPPORT_POINTS",
    "HC_PUBLICATION_ADJUSTED_MIRIPS", "HC_PUBLICATION_ADJUSTED_RANK",
    "DELTA_MAIN_MINUS_HC_K_TESTED_PUBLICATIONS", "DELTA_MAIN_MINUS_HC_K_SUPPORT_PUBLICATIONS",
    "DELTA_MAIN_MINUS_HC_PUBLICATION_ADJUSTED_MIRIPS",
    "DELTA_MAIN_MINUS_HC_PUBLICATION_ADJUSTED_RANK", "EXPECTED_MAIN_HC_SEMANTIC_DIFFERENCE",
    "MAIN_HC_REVIEW_STATUS",
]


def _pmid_key(value: str) -> tuple[int, str]:
    text = clean(value)
    return (int(text), text) if text.isdigit() else (10**18, text)


def _mirna_key(value: str) -> tuple[object, ...]:
    # Frozen lexical convention: explicit arm suffixes precede legacy star
    # nomenclature when their shared stem is otherwise identical.
    return natural_key(value.replace("*", "~"))


def _row_pmids(row: dict[str, str]) -> list[str]:
    values = split_semicolon(row.get("PMIDs_CONTRIBUTING"))
    if not values:
        values = split_semicolon(row.get("SOURCE_PMID"))
    return values


def _change_summary(row: dict[str, object]) -> str:
    old_points = as_int(row.get("SCORE_REPLICATION_SUPPORTING_COHORTS"))
    new_points = as_int(row.get("PUBLICATION_REPLICATION_SUPPORT_POINTS"))
    old_rank = as_int(row.get("RANK_DEFINITIVE"))
    new_rank = as_int(row.get("PUBLICATION_ADJUSTED_RANK"))
    parts: list[str] = []
    if old_points != new_points:
        parts.append(f"replication score {old_points}->{new_points}")
    if old_rank != new_rank:
        parts.append(f"rank {old_rank}->{new_rank}")
    return "; ".join(parts) if parts else "score and rank unchanged"


def calculate(
    trace_rows: list[dict[str, str]],
    scores_by_set: dict[str, list[dict[str, str]]],
) -> tuple[dict[str, list[dict[str, object]]], list[dict[str, object]], list[dict[str, object]]]:
    grouped: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in trace_rows:
        grouped[(clean(row.get("ANALYSIS_SET")), clean(row.get("canonical_miRNA")))].append(row)

    outputs: dict[str, list[dict[str, object]]] = {}
    changelog: list[dict[str, object]] = []
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        calculated: list[dict[str, object]] = []
        for score in scores_by_set[analysis_set]:
            mirna = clean(score.get("canonical_miRNA"))
            rows = grouped[(analysis_set, mirna)]
            tested_pmids: set[str] = set()
            support_pmids: set[str] = set()
            for trace in rows:
                pmids = _row_pmids(trace)
                if yes(trace.get("COUNTS_TO_K_TESTED_EFFECTIVE")):
                    tested_pmids.update(pmids)
                if yes(trace.get("COUNTS_TO_SUPPORT_EFFECTIVE")):
                    support_pmids.update(pmids)
            tested = sorted(tested_pmids, key=_pmid_key)
            support = sorted(support_pmids, key=_pmid_key)
            publication_points = support_points(len(support))
            cohort_points = as_int(score.get("SCORE_REPLICATION_SUPPORTING_COHORTS"))
            total = as_int(score.get("MIRIPS_TOTAL"))
            adjusted = total - cohort_points + publication_points
            calculated.append({
                "ANALYSIS_SET": analysis_set,
                "canonical_miRNA": mirna,
                "RANK_DEFINITIVE": as_int(score.get("RANK")),
                "MIRIPS_TOTAL_DEFINITIVE": total,
                "TIER_DEFINITIVE": clean(score.get("TIER")),
                "K_TESTED": as_int(score.get("K_TESTED")),
                "K_SUPPORT": as_int(score.get("K_SUPPORT")),
                "K_TESTED_PUBLICATIONS": len(tested),
                "K_SUPPORT_PUBLICATIONS": len(support),
                "TESTED_PMIDS": "; ".join(tested),
                "SUPPORT_PMIDS": "; ".join(support),
                "SCORE_REPLICATION_SUPPORTING_COHORTS": cohort_points,
                "PUBLICATION_REPLICATION_SUPPORT_POINTS": publication_points,
                "PUBLICATION_ADJUSTED_MIRIPS": adjusted,
                "N_EFF_TOTAL": as_int(score.get("N_EFF_TOTAL")),
                "N_COUNTRIES": as_int(score.get("N_COUNTRIES")),
                "N_INDEPENDENT_SITES": as_int(score.get("N_INDEPENDENT_SITES")),
                "AUC_MIRIPS": clean(score.get("AUC_MIRIPS")),
                "SCORE_TIMING_BLOOD_SAMPLE": as_int(score.get("SCORE_TIMING_BLOOD_SAMPLE")),
                "SCORE_CLINICAL_DESIGN": as_int(score.get("SCORE_CLINICAL_DESIGN")),
            })
        calculated.sort(
            key=lambda row: (
                -as_int(row["PUBLICATION_ADJUSTED_MIRIPS"]),
                _mirna_key(clean(row["canonical_miRNA"])),
            )
        )
        adjusted_ranks = competition_ranks([as_int(row["PUBLICATION_ADJUSTED_MIRIPS"]) for row in calculated])
        for row, rank in zip(calculated, adjusted_ranks):
            row["PUBLICATION_ADJUSTED_RANK"] = rank
            row["DELTA_PUBLICATION_SCORE"] = as_int(row["PUBLICATION_ADJUSTED_MIRIPS"]) - as_int(row["MIRIPS_TOTAL_DEFINITIVE"])
            row["DELTA_PUBLICATION_RANK"] = rank - as_int(row["RANK_DEFINITIVE"])
            change = {
                "ANALYSIS_SET": row["ANALYSIS_SET"],
                "canonical_miRNA": row["canonical_miRNA"],
                "RANK_DEFINITIVE": row["RANK_DEFINITIVE"],
                "PUBLICATION_ADJUSTED_RANK": row["PUBLICATION_ADJUSTED_RANK"],
                "DELTA_PUBLICATION_RANK": row["DELTA_PUBLICATION_RANK"],
                "MIRIPS_TOTAL_DEFINITIVE": row["MIRIPS_TOTAL_DEFINITIVE"],
                "PUBLICATION_ADJUSTED_MIRIPS": row["PUBLICATION_ADJUSTED_MIRIPS"],
                "DELTA_PUBLICATION_SCORE": row["DELTA_PUBLICATION_SCORE"],
                "K_TESTED": row["K_TESTED"],
                "K_TESTED_PUBLICATIONS": row["K_TESTED_PUBLICATIONS"],
                "K_SUPPORT": row["K_SUPPORT"],
                "K_SUPPORT_PUBLICATIONS": row["K_SUPPORT_PUBLICATIONS"],
                "COHORT_VS_PUBLICATION_SUPPORT_RELATION": (
                    "PUBLICATION_LT_COHORT" if as_int(row["K_SUPPORT_PUBLICATIONS"]) < as_int(row["K_SUPPORT"])
                    else "PUBLICATION_EQ_COHORT"
                ),
                "SCORE_REPLICATION_SUPPORTING_COHORTS": row["SCORE_REPLICATION_SUPPORTING_COHORTS"],
                "PUBLICATION_REPLICATION_SUPPORT_POINTS": row["PUBLICATION_REPLICATION_SUPPORT_POINTS"],
                "TESTED_PMIDS": row["TESTED_PMIDS"],
                "SUPPORT_PMIDS": row["SUPPORT_PMIDS"],
                "TOP20_DEFINITIVE_RECORD": "YES" if as_int(row["RANK_DEFINITIVE"]) <= 20 else "NO",
                "FRAGILITY_LOSS_GE4": "YES" if as_int(row["DELTA_PUBLICATION_SCORE"]) <= -4 else "NO",
                "FRAGILITY_RANK_LOSS_GE5": "YES" if as_int(row["DELTA_PUBLICATION_RANK"]) >= 5 else "NO",
                "FRAGILITY_SUPPORT_PUBLICATIONS_LE2": "YES" if as_int(row["K_SUPPORT_PUBLICATIONS"]) <= 2 else "NO",
                "FRAGILITY_SINGLE_SUPPORT_PUBLICATION": "YES" if as_int(row["K_SUPPORT_PUBLICATIONS"]) == 1 else "NO",
                "FRAGILITY_SAME_SCORE": "YES" if as_int(row["DELTA_PUBLICATION_SCORE"]) == 0 else "NO",
            }
            change["CHANGE_SUMMARY"] = _change_summary(change)
            changelog.append(change)
        outputs[analysis_set] = calculated

    by_set = {
        analysis_set: {clean(row["canonical_miRNA"]): row for row in rows}
        for analysis_set, rows in outputs.items()
    }
    comparison: list[dict[str, object]] = []
    for mirna in sorted(by_set["MAIN"], key=_mirna_key):
        main = by_set["MAIN"][mirna]
        has_hc = mirna in by_set["HIGH_CONFIDENCE"]
        hc = by_set["HIGH_CONFIDENCE"].get(mirna, dict.fromkeys(main, ""))
        fields = ("K_TESTED_PUBLICATIONS", "K_SUPPORT_PUBLICATIONS", "SUPPORT_PMIDS", "PUBLICATION_ADJUSTED_MIRIPS")
        expected = ("YES" if any(main[k] != hc[k] for k in fields) else "NO") if has_hc else "NO_HC_EVIDENCE"
        comparison.append({
            "canonical_miRNA": mirna,
            "MAIN_RANK_DEFINITIVE": main["RANK_DEFINITIVE"],
            "MAIN_MIRIPS_TOTAL_DEFINITIVE": main["MIRIPS_TOTAL_DEFINITIVE"],
            "MAIN_TIER_DEFINITIVE": main["TIER_DEFINITIVE"],
            "MAIN_K_TESTED_PUBLICATIONS": main["K_TESTED_PUBLICATIONS"],
            "MAIN_K_SUPPORT_PUBLICATIONS": main["K_SUPPORT_PUBLICATIONS"],
            "MAIN_TESTED_PMIDS": main["TESTED_PMIDS"],
            "MAIN_SUPPORT_PMIDS": main["SUPPORT_PMIDS"],
            "MAIN_PUBLICATION_REPLICATION_SUPPORT_POINTS": main["PUBLICATION_REPLICATION_SUPPORT_POINTS"],
            "MAIN_PUBLICATION_ADJUSTED_MIRIPS": main["PUBLICATION_ADJUSTED_MIRIPS"],
            "MAIN_PUBLICATION_ADJUSTED_RANK": main["PUBLICATION_ADJUSTED_RANK"],
            "HC_RANK_DEFINITIVE": hc["RANK_DEFINITIVE"],
            "HC_MIRIPS_TOTAL_DEFINITIVE": hc["MIRIPS_TOTAL_DEFINITIVE"],
            "HC_TIER_DEFINITIVE": hc["TIER_DEFINITIVE"],
            "HC_K_TESTED_PUBLICATIONS": hc["K_TESTED_PUBLICATIONS"],
            "HC_K_SUPPORT_PUBLICATIONS": hc["K_SUPPORT_PUBLICATIONS"],
            "HC_TESTED_PMIDS": hc["TESTED_PMIDS"],
            "HC_SUPPORT_PMIDS": hc["SUPPORT_PMIDS"],
            "HC_PUBLICATION_REPLICATION_SUPPORT_POINTS": hc["PUBLICATION_REPLICATION_SUPPORT_POINTS"],
            "HC_PUBLICATION_ADJUSTED_MIRIPS": hc["PUBLICATION_ADJUSTED_MIRIPS"],
            "HC_PUBLICATION_ADJUSTED_RANK": hc["PUBLICATION_ADJUSTED_RANK"],
            "DELTA_MAIN_MINUS_HC_K_TESTED_PUBLICATIONS": as_int(main["K_TESTED_PUBLICATIONS"]) - as_int(hc["K_TESTED_PUBLICATIONS"]),
            "DELTA_MAIN_MINUS_HC_K_SUPPORT_PUBLICATIONS": as_int(main["K_SUPPORT_PUBLICATIONS"]) - as_int(hc["K_SUPPORT_PUBLICATIONS"]),
            "DELTA_MAIN_MINUS_HC_PUBLICATION_ADJUSTED_MIRIPS": as_int(main["PUBLICATION_ADJUSTED_MIRIPS"]) - as_int(hc["PUBLICATION_ADJUSTED_MIRIPS"]),
            "DELTA_MAIN_MINUS_HC_PUBLICATION_ADJUSTED_RANK": as_int(main["PUBLICATION_ADJUSTED_RANK"]) - as_int(hc["PUBLICATION_ADJUSTED_RANK"]),
            "EXPECTED_MAIN_HC_SEMANTIC_DIFFERENCE": expected,
            "MAIN_HC_REVIEW_STATUS": "COMPUTED_COMPARISON" if has_hc else "NO_HC_EVIDENCE",
        })
        if not has_hc:
            for key in comparison[-1]:
                if key.startswith("DELTA_"):
                    comparison[-1][key] = ""
    return outputs, comparison, changelog


def run(trace_path: Path, main_score_path: Path, hc_score_path: Path, output_dir: Path) -> dict[str, Path]:
    outputs, comparison, changelog = calculate(
        read_csv(trace_path),
        {"MAIN": read_csv(main_score_path), "HIGH_CONFIDENCE": read_csv(hc_score_path)},
    )
    paths: dict[str, Path] = {}
    for analysis_set, filename in [
        ("MAIN", "MIRIPS_PUBLICATION_SENSITIVITY_MAIN_EXTENDED146_DEFINITIVE_v1.csv"),
        ("HIGH_CONFIDENCE", "MIRIPS_PUBLICATION_SENSITIVITY_HIGH_CONFIDENCE_EXTENDED146_DEFINITIVE_v1.csv"),
    ]:
        path = output_dir / filename
        write_csv(path, outputs[analysis_set], OUTPUT_FIELDS)
        paths[analysis_set] = path
    comparison_path = output_dir / "MIRIPS_PUBLICATION_SENSITIVITY_EXTENDED146_DEFINITIVE_COMPARISON_v1.csv"
    write_csv(comparison_path, comparison, COMPARISON_FIELDS)
    paths["COMPARISON"] = comparison_path
    changelog_path = output_dir / "MIRIPS_PUBLICATION_SENSITIVITY_EXTENDED146_DEFINITIVE_CHANGELOG_v1.csv"
    write_csv(changelog_path, changelog, CHANGELOG_FIELDS)
    paths["CHANGELOG"] = changelog_path
    return paths
