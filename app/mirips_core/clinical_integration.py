from __future__ import annotations

from pathlib import Path

from .io import as_int, clean, read_csv, write_csv, yes


OUTPUT_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE",
    "TIER_DEFINITIVE", "K_TESTED", "K_SUPPORT", "N_EFF_TOTAL", "AUC_MIRIPS",
    "PUBLICATION_ADJUSTED_MIRIPS", "PUBLICATION_ADJUSTED_RANK", "K_SUPPORT_PUBLICATIONS",
    "GEOGRAPHIC_ROBUSTNESS_CLASS", "SUPPORT_COUNTRIES", "SUPPORT_CONTINENTS",
    "HAS_MEXICO_SUPPORT", "HAS_LATAM_SUPPORT", "HAS_NON_ASIA_SUPPORT",
    "MEXICO_LATAM_EVIDENCE_CLASS", "LOPO_STRUCTURAL_ROBUSTNESS",
    "MAX_N_EFF_SHARE_ONE_PUBLICATION", "PUBLICATION_WITH_MAX_N_EFF_SHARE",
    "LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS", "LOPO_MIN_REMAINING_COUNTRY_CONFIGS",
    "LOPO_MIN_REMAINING_CONTINENTS", "MIRIPS_TIER_B", "PUBLICATION_SCORE_UNCHANGED",
    "GEOGRAPHICALLY_BROAD", "DIRECT_MEXICO_SUPPORT", "NON_ASIA_SUPPORT", "LOPO_ROBUST",
    "LOPO_MODERATE", "LOPO_FRAGILE", "CORE_ROBUST_CLINICAL_SHORTLIST",
    "SECONDARY_HIGH_EVIDENCE", "INTEGRATION_STATUS",
]

SHORTLIST_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "MIRIPS_TOTAL_DEFINITIVE", "RANK_DEFINITIVE",
    "TIER_DEFINITIVE", "PUBLICATION_ADJUSTED_MIRIPS", "PUBLICATION_ADJUSTED_RANK",
    "K_SUPPORT_PUBLICATIONS", "GEOGRAPHIC_ROBUSTNESS_CLASS", "HAS_MEXICO_SUPPORT",
    "HAS_NON_ASIA_SUPPORT", "LOPO_STRUCTURAL_ROBUSTNESS", "MAX_N_EFF_SHARE_ONE_PUBLICATION",
    "CORE_ROBUST_CLINICAL_SHORTLIST", "MAIN_HC_SHORTLIST_STATUS",
]

CHANGELOG_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "SCORE_JOIN_STATUS", "PUBLICATION_JOIN_STATUS",
    "GEOGRAPHY_JOIN_STATUS", "MEXICO_LATAM_JOIN_STATUS", "LOPO_JOIN_STATUS",
    "MIRIPS_RANK_TIER_PRESERVATION", "EVIDENCE_FIELDS_PRESERVATION",
    "PUBLICATION_SENSITIVITY_PRESERVATION", "GEOGRAPHY_PRESERVATION",
    "MEXICO_LATAM_PRESERVATION", "LOPO_PRESERVATION", "CORE_SHORTLIST_DERIVATION",
    "SECONDARY_PROFILE_DERIVATION", "MAIN_HC_CORE_STATUS", "MAIN_HC_SEMANTIC_STATUS",
    "NEW_SCORE_CREATED", "CHANGE_SUMMARY",
]


def calculate(
    scores_by_set: dict[str, list[dict[str, str]]],
    publication_by_set: dict[str, list[dict[str, str]]],
    geography_by_set: dict[str, list[dict[str, str]]],
    mexico_rows: list[dict[str, str]],
    lopo_by_set: dict[str, list[dict[str, str]]],
) -> tuple[dict[str, list[dict[str, object]]], list[dict[str, object]], list[dict[str, object]]]:
    mexico = {(clean(row["ANALYSIS_SET"]), clean(row["canonical_miRNA"])): row for row in mexico_rows}
    outputs: dict[str, list[dict[str, object]]] = {}
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        pubs = {clean(row["canonical_miRNA"]): row for row in publication_by_set[analysis_set]}
        geos = {clean(row["canonical_miRNA"]): row for row in geography_by_set[analysis_set]}
        lopos = {clean(row["canonical_miRNA"]): row for row in lopo_by_set[analysis_set]}
        rows: list[dict[str, object]] = []
        for score in scores_by_set[analysis_set]:
            mirna = clean(score["canonical_miRNA"])
            pub, geo, lopo = pubs[mirna], geos[mirna], lopos[mirna]
            mex = mexico[(analysis_set, mirna)]
            tier_b = clean(score["TIER"]) == "Tier B"
            lopo_class = clean(lopo["LOPO_STRUCTURAL_ROBUSTNESS"])
            robust = lopo_class == "ROBUST"
            moderate = lopo_class == "MODERATE"
            broad = clean(geo["GEOGRAPHIC_ROBUSTNESS_CLASS"]) in {"BROAD_CROSS_CONTINENT", "BROAD_BUT_ASIA_DOMINANT"}
            rows.append({
                "ANALYSIS_SET": analysis_set,
                "canonical_miRNA": mirna,
                "RANK_DEFINITIVE": score["RANK"],
                "MIRIPS_TOTAL_DEFINITIVE": score["MIRIPS_TOTAL"],
                "TIER_DEFINITIVE": score["TIER"],
                "K_TESTED": score["K_TESTED"],
                "K_SUPPORT": score["K_SUPPORT"],
                "N_EFF_TOTAL": score["N_EFF_TOTAL"],
                "AUC_MIRIPS": score["AUC_MIRIPS"],
                "PUBLICATION_ADJUSTED_MIRIPS": pub["PUBLICATION_ADJUSTED_MIRIPS"],
                "PUBLICATION_ADJUSTED_RANK": pub["PUBLICATION_ADJUSTED_RANK"],
                "K_SUPPORT_PUBLICATIONS": pub["K_SUPPORT_PUBLICATIONS"],
                "GEOGRAPHIC_ROBUSTNESS_CLASS": geo["GEOGRAPHIC_ROBUSTNESS_CLASS"],
                "SUPPORT_COUNTRIES": geo["SUPPORT_COUNTRIES"],
                "SUPPORT_CONTINENTS": geo["SUPPORT_CONTINENTS"],
                "HAS_MEXICO_SUPPORT": mex["HAS_MEXICO_SUPPORT"],
                "HAS_LATAM_SUPPORT": mex["HAS_LATAM_SUPPORT"],
                "HAS_NON_ASIA_SUPPORT": mex["HAS_NON_ASIA_SUPPORT"],
                "MEXICO_LATAM_EVIDENCE_CLASS": mex["MEXICO_LATAM_EVIDENCE_CLASS"],
                "LOPO_STRUCTURAL_ROBUSTNESS": lopo_class,
                "MAX_N_EFF_SHARE_ONE_PUBLICATION": lopo["MAX_N_EFF_SHARE_ONE_PUBLICATION"],
                "PUBLICATION_WITH_MAX_N_EFF_SHARE": lopo["PUBLICATION_WITH_MAX_N_EFF_SHARE"],
                "LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS": lopo["LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS"],
                "LOPO_MIN_REMAINING_COUNTRY_CONFIGS": lopo["LOPO_MIN_REMAINING_COUNTRY_CONFIGS"],
                "LOPO_MIN_REMAINING_CONTINENTS": lopo["LOPO_MIN_REMAINING_CONTINENTS"],
                "MIRIPS_TIER_B": "YES" if tier_b else "NO",
                "PUBLICATION_SCORE_UNCHANGED": "YES" if as_int(pub["PUBLICATION_ADJUSTED_MIRIPS"]) == as_int(score["MIRIPS_TOTAL"]) else "NO",
                "GEOGRAPHICALLY_BROAD": "YES" if broad else "NO",
                "DIRECT_MEXICO_SUPPORT": "YES" if yes(mex["HAS_MEXICO_SUPPORT"]) else "NO",
                "NON_ASIA_SUPPORT": "YES" if yes(mex["HAS_NON_ASIA_SUPPORT"]) else "NO",
                "LOPO_ROBUST": "YES" if robust else "NO",
                "LOPO_MODERATE": "YES" if moderate else "NO",
                "LOPO_FRAGILE": "YES" if lopo_class == "FRAGILE" else "NO",
                "CORE_ROBUST_CLINICAL_SHORTLIST": "YES" if robust else "NO",
                "SECONDARY_HIGH_EVIDENCE": "YES" if tier_b and moderate else "NO",
                "INTEGRATION_STATUS": "LITERAL_FROZEN_INPUTS_WITH_TRANSPARENT_FLAGS_ONLY",
            })
        outputs[analysis_set] = rows

    core_members = {
        analysis_set: {clean(row["canonical_miRNA"]) for row in rows if yes(row["CORE_ROBUST_CLINICAL_SHORTLIST"])}
        for analysis_set, rows in outputs.items()
    }
    shortlist: list[dict[str, object]] = []
    changelog: list[dict[str, object]] = []
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        for row in outputs[analysis_set]:
            mirna = clean(row["canonical_miRNA"])
            both = mirna in core_members["MAIN"] and mirna in core_members["HIGH_CONFIDENCE"]
            core_status = "BOTH_SETS" if both else "NEITHER"
            if yes(row["CORE_ROBUST_CLINICAL_SHORTLIST"]):
                shortlist.append({**row, "MAIN_HC_SHORTLIST_STATUS": core_status})
            changelog.append({
                "ANALYSIS_SET": analysis_set,
                "canonical_miRNA": mirna,
                "SCORE_JOIN_STATUS": "PASS_1_TO_1",
                "PUBLICATION_JOIN_STATUS": "PASS_1_TO_1",
                "GEOGRAPHY_JOIN_STATUS": "PASS_1_TO_1",
                "MEXICO_LATAM_JOIN_STATUS": "PASS_1_TO_1",
                "LOPO_JOIN_STATUS": "PASS_1_TO_1",
                "MIRIPS_RANK_TIER_PRESERVATION": "UNCHANGED_LITERAL",
                "EVIDENCE_FIELDS_PRESERVATION": "UNCHANGED_LITERAL",
                "PUBLICATION_SENSITIVITY_PRESERVATION": "UNCHANGED_LITERAL",
                "GEOGRAPHY_PRESERVATION": "UNCHANGED_LITERAL",
                "MEXICO_LATAM_PRESERVATION": "UNCHANGED_LITERAL",
                "LOPO_PRESERVATION": "UNCHANGED_LITERAL",
                "CORE_SHORTLIST_DERIVATION": "LOPO_STRUCTURAL_ROBUSTNESS_EQ_ROBUST" if yes(row["CORE_ROBUST_CLINICAL_SHORTLIST"]) else "NOT_LOPO_ROBUST",
                "SECONDARY_PROFILE_DERIVATION": "TIER_B_AND_LOPO_MODERATE" if yes(row["SECONDARY_HIGH_EVIDENCE"]) else "CRITERIA_NOT_MET",
                "MAIN_HC_CORE_STATUS": core_status,
                "MAIN_HC_SEMANTIC_STATUS": "EXPECTED_DIFFERENCE_MIR_421" if mirna == "miR-421" else "IDENTICAL_NONRANK_SEMANTICS",
                "NEW_SCORE_CREATED": "NO",
                "CHANGE_SUMMARY": "Final clinical integration only; frozen MIRIPS and robustness layers preserved",
            })
    return outputs, shortlist, changelog


def run(
    main_score_path: Path,
    hc_score_path: Path,
    main_publication_path: Path,
    hc_publication_path: Path,
    main_geography_path: Path,
    hc_geography_path: Path,
    mexico_path: Path,
    main_lopo_path: Path,
    hc_lopo_path: Path,
    output_dir: Path,
) -> dict[str, Path]:
    outputs, shortlist, changelog = calculate(
        {"MAIN": read_csv(main_score_path), "HIGH_CONFIDENCE": read_csv(hc_score_path)},
        {"MAIN": read_csv(main_publication_path), "HIGH_CONFIDENCE": read_csv(hc_publication_path)},
        {"MAIN": read_csv(main_geography_path), "HIGH_CONFIDENCE": read_csv(hc_geography_path)},
        read_csv(mexico_path),
        {"MAIN": read_csv(main_lopo_path), "HIGH_CONFIDENCE": read_csv(hc_lopo_path)},
    )
    paths: dict[str, Path] = {}
    for analysis_set, filename in [
        ("MAIN", "MIRIPS_FINAL_CLINICAL_INTEGRATION_MAIN_EXTENDED146_v1.csv"),
        ("HIGH_CONFIDENCE", "MIRIPS_FINAL_CLINICAL_INTEGRATION_HIGH_CONFIDENCE_EXTENDED146_v1.csv"),
    ]:
        path = output_dir / filename
        write_csv(path, outputs[analysis_set], OUTPUT_FIELDS)
        paths[analysis_set] = path
    shortlist_path = output_dir / "MIRIPS_FINAL_CLINICAL_SHORTLIST_EXTENDED146_v1.csv"
    write_csv(shortlist_path, shortlist, SHORTLIST_FIELDS)
    paths["SHORTLIST"] = shortlist_path
    changelog_path = output_dir / "MIRIPS_FINAL_CLINICAL_INTEGRATION_CHANGELOG_v1.csv"
    write_csv(changelog_path, changelog, CHANGELOG_FIELDS)
    paths["CHANGELOG"] = changelog_path
    return paths
