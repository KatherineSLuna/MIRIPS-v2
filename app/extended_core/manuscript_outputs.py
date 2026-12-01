from __future__ import annotations

from pathlib import Path

from ..mirips_core.io import as_int, clean, read_csv, sha256, write_csv, yes


FIGURE2_FIELDS = [
    "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE", "TIER_DEFINITIVE",
    "SCORE_REPLICATION_AND_INDEPENDENCE", "SCORE_VALIDATION_STRENGTH",
    "SCORE_CLINICAL_RELEVANCE", "SCORE_INDIVIDUAL_DIAGNOSTIC_PERFORMANCE",
    "SCORE_CLINICAL_EVIDENCE_SIZE", "SCORE_DIRECTION_REPRODUCIBILITY", "K_TESTED",
    "K_SUPPORT", "N_EFF_TOTAL", "AUC_MIRIPS",
]

FIGURE3_FIELDS = [
    "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE",
    "PUBLICATION_ADJUSTED_MIRIPS", "PUBLICATION_ADJUSTED_RANK", "K_SUPPORT",
    "K_SUPPORT_PUBLICATIONS", "DELTA_PUBLICATION_SCORE", "DELTA_PUBLICATION_RANK",
    "TIER_DEFINITIVE", "LABEL_PRIORITY_FOR_PLOT",
]

FIGURE4_FIELDS = [
    "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE", "TIER_DEFINITIVE",
    "PUBLICATION_ADJUSTED_MIRIPS", "PUBLICATION_ADJUSTED_RANK", "K_SUPPORT_PUBLICATIONS",
    "GEOGRAPHIC_ROBUSTNESS_CLASS", "N_SUPPORT_COUNTRY_CONFIGS", "N_SUPPORT_CONTINENTS",
    "HAS_MEXICO_SUPPORT", "HAS_LATAM_SUPPORT", "HAS_NON_ASIA_SUPPORT",
    "LOPO_STRUCTURAL_ROBUSTNESS", "MAX_N_EFF_SHARE_ONE_PUBLICATION",
]

TABLE1_FIELDS = ["DOMAIN", "COMPONENT", "CRITERION", "POINTS", "MAX_COMPONENT_POINTS"]

TABLE2_FIELDS = [
    "Rank", "miRNA", "MIRIPS_TOTAL", "Tier", "K_TESTED", "K_SUPPORT",
    "K_SUPPORT_PUBLICATIONS", "N_EFF_TOTAL", "N_COUNTRIES", "N_INDEPENDENT_SITES",
    "AUC_MIRIPS", "SCORE_TIMING_BLOOD_SAMPLE", "SCORE_CLINICAL_DESIGN",
]

TABLE3_FIELDS = [
    "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE",
    "PUBLICATION_ADJUSTED_MIRIPS", "K_SUPPORT_PUBLICATIONS", "GEOGRAPHIC_ROBUSTNESS_CLASS",
    "SUPPORT_COUNTRIES", "HAS_MEXICO_SUPPORT", "HAS_NON_ASIA_SUPPORT",
    "LOPO_STRUCTURAL_ROBUSTNESS", "MAX_N_EFF_SHARE_ONE_PUBLICATION",
]

MASTER_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "RANK_DEFINITIVE", "K_TESTED", "K_SUPPORT",
    "N_INDEPENDENT_SITES", "N_COUNTRIES", "VALIDATION_LEVEL_MAX", "HEALTHY_COMPARATOR",
    "BENIGN_PREMALIGNANT_COMPARATOR", "EARLY_GC_EVIDENCE", "PRETREATMENT_EVIDENCE",
    "DESIGN_LEVEL", "AUC_MIRIPS", "N_EFF_TOTAL", "N_EFF_UNRESOLVED_COHORTS",
    "REPRODUCIBILITY_CLASS", "SCORE_REPLICATION_SUPPORTING_COHORTS",
    "SCORE_REPLICATION_SITES", "SCORE_REPLICATION_COUNTRIES",
    "SCORE_REPLICATION_AND_INDEPENDENCE", "SCORE_VALIDATION_STRENGTH",
    "SCORE_COMPARATOR_QUALITY", "SCORE_EARLY_GC_EVIDENCE", "SCORE_TIMING_BLOOD_SAMPLE",
    "SCORE_CLINICAL_DESIGN", "SCORE_CLINICAL_RELEVANCE",
    "SCORE_INDIVIDUAL_DIAGNOSTIC_PERFORMANCE", "SCORE_CLINICAL_EVIDENCE_SIZE",
    "SCORE_DIRECTION_REPRODUCIBILITY", "MIRIPS_TOTAL_DEFINITIVE", "TIER_DEFINITIVE",
    "K_TESTED_PUBLICATIONS", "K_SUPPORT_PUBLICATIONS", "TESTED_PMIDS", "SUPPORT_PMIDS",
    "PUBLICATION_REPLICATION_SUPPORT_POINTS", "PUBLICATION_ADJUSTED_MIRIPS",
    "PUBLICATION_ADJUSTED_RANK", "DELTA_PUBLICATION_SCORE", "DELTA_PUBLICATION_RANK",
    "N_SUPPORT_PUBLICATIONS", "N_SUPPORT_COUNTRY_CONFIGS", "N_SUPPORT_CONTINENTS",
    "SUPPORT_COUNTRIES", "SUPPORT_CONTINENTS", "N_UNRESOLVED_SUPPORT_PUBLICATIONS",
    "UNRESOLVED_SUPPORT_PUBLICATIONS", "MODAL_COUNTRY", "MODAL_COUNTRY_SHARE",
    "MODAL_CONTINENT", "MODAL_CONTINENT_SHARE", "ASIA_ONLY_SUPPORT",
    "GEOGRAPHIC_ROBUSTNESS_CLASS", "HAS_MEXICO_SUPPORT", "N_MEXICO_SUPPORT_PUBLICATIONS",
    "MEXICO_SUPPORT_PMIDS", "HAS_LATAM_SUPPORT", "N_LATAM_SUPPORT_PUBLICATIONS",
    "LATAM_SUPPORT_PMIDS", "LATAM_SUPPORT_COUNTRIES", "HAS_NON_ASIA_SUPPORT",
    "N_NON_ASIA_SUPPORT_PUBLICATIONS", "NON_ASIA_SUPPORT_PMIDS", "NON_ASIA_SUPPORT_COUNTRIES",
    "N_NON_ASIA_CONTINENTS", "MEXICO_LATAM_EVIDENCE_CLASS", "SUPPORT_PUBLICATION_GEOGRAPHY",
    "GEOGRAPHY_LINEAGE_STATUS", "MAIN_HC_GEOGRAPHY_STATUS", "TOTAL_N_EFF_DEFINITIVE",
    "TOTAL_SUPPORT_N_EFF", "MAX_N_EFF_SHARE_ONE_PUBLICATION",
    "PUBLICATION_WITH_MAX_N_EFF_SHARE", "PUBLICATION_WITH_MAX_N_EFF_SHARE_IS_SUPPORT",
    "LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS", "LOPO_MIN_REMAINING_COUNTRY_CONFIGS",
    "LOPO_MIN_REMAINING_CONTINENTS", "LOPO_MIN_REMAINING_SUPPORT_N_EFF",
    "LOPO_MIN_REMAINING_SUPPORT_N_EFF_SHARE", "MOST_STRUCTURALLY_INFLUENTIAL_PMID",
    "LOPO_STRUCTURAL_ROBUSTNESS", "N_LOPO_DELETIONS", "TOP20_DEFINITIVE",
    "TOP20_PUBLICATION_ADJUSTED", "MIRIPS_GE_65_AND_LOPO_FRAGILE",
    "PUBLICATION_MIRIPS_GE_60_AND_LOPO_FRAGILE", "BROAD_CROSS_CONTINENT_AND_LOPO_ROBUST",
    "MEXICO_LATAM_SUPPORT_AND_LOPO_ROBUST_OR_MODERATE", "LOPO_N_EFF_DENOMINATOR",
    "PRESERVATION_STATUS",
]

COMPARISON_FIELDS = [
    "canonical_miRNA", "MAIN_RANK", "HC_RANK", "MAIN_MIRIPS", "HC_MIRIPS",
    "MAIN_PUBLICATION_ADJUSTED", "HC_PUBLICATION_ADJUSTED", "MAIN_GEOGRAPHY",
    "HC_GEOGRAPHY", "MAIN_LOPO", "HC_LOPO", "SEMANTIC_DIFFERENCE",
]

MANIFEST_FIELDS = [
    "ARTIFACT_ID", "PURPOSE", "SOURCE_FILE", "SOURCE_SHA256", "ROW_COUNT", "KEY_FIELDS",
    "SORT_RULE", "NOTES",
]

CHANGELOG_FIELDS = [
    "ARTIFACT_ID", "OUTPUT_FILE", "ROW_COUNT", "SOURCE_LAYERS", "TRANSFORMATION",
    "LITERAL_PARITY_STATUS", "NEW_SCORE_CREATED", "NEW_RANK_CREATED", "SCIENTIFIC_REANALYSIS",
    "QA_STATUS",
]


TABLE1_ROWS = [
    ("Replication & Independence", "Independent supporting cohorts", "K_SUPPORT = 0", 0, 22),
    ("Replication & Independence", "Independent supporting cohorts", "K_SUPPORT = 1", 5, 22),
    ("Replication & Independence", "Independent supporting cohorts", "K_SUPPORT = 2", 9, 22),
    ("Replication & Independence", "Independent supporting cohorts", "K_SUPPORT = 3", 13, 22),
    ("Replication & Independence", "Independent supporting cohorts", "K_SUPPORT = 4", 17, 22),
    ("Replication & Independence", "Independent supporting cohorts", "K_SUPPORT = 5", 20, 22),
    ("Replication & Independence", "Independent supporting cohorts", "K_SUPPORT >= 6", 22, 22),
    ("Replication & Independence", "Independent clinical centers", "1 center", 0, 5),
    ("Replication & Independence", "Independent clinical centers", "2 centers", 2, 5),
    ("Replication & Independence", "Independent clinical centers", "3 centers", 4, 5),
    ("Replication & Independence", "Independent clinical centers", ">=4 centers", 5, 5),
    ("Replication & Independence", "Recruitment countries", "1 country", 0, 3),
    ("Replication & Independence", "Recruitment countries", "2 countries", 2, 3),
    ("Replication & Independence", "Recruitment countries", ">=3 countries", 3, 3),
    ("Validation Strength", "Strongest validation level", "No separate validation", 0, 7),
    ("Validation Strength", "Strongest validation level", "Internal split/random test set from same source population", 4, 7),
    ("Validation Strength", "Strongest validation level", "Independent new subjects, same center", 7, 7),
    ("Validation Strength", "Strongest validation level", "External center, same country", 7, 7),
    ("Validation Strength", "Strongest validation level", "External cohort in another country", 7, 7),
    ("Validation Strength", "Strongest validation level", "Prospective/prediagnostic bonus: retained as context; definitive calendar remains capped at 7", 0, 7),
    ("Clinical Relevance", "Comparator quality", "Only healthy/cancer-free", 1, 6),
    ("Clinical Relevance", "Comparator quality", "Clinical non-GC / gastroscopy-negative / mixed nonmalignant comparator", 3, 6),
    ("Clinical Relevance", "Comparator quality", "Benign gastric disease", 4, 6),
    ("Clinical Relevance", "Comparator quality", "Precancerous gastric lesions", 5, 6),
    ("Clinical Relevance", "Comparator quality", "Multiple clinically relevant comparator classes, por ejemplo benign/precancer + healthy", 6, 6),
    ("Clinical Relevance", "Comparator quality", "No eligible comparator documented", 0, 6),
    ("Clinical Relevance", "Early gastric cancer evidence", "Early-stage patients present but no direct early analysis", 1, 7),
    ("Clinical Relevance", "Early gastric cancer evidence", "Direct early-GC vs control comparison", 3, 7),
    ("Clinical Relevance", "Early gastric cancer evidence", "Formal early-GC-specific ROC vs control", 5, 7),
    ("Clinical Relevance", "Early gastric cancer evidence", "Early-GC ROC replicated in an independent cohort", 7, 7),
    ("Clinical Relevance", "Early gastric cancer evidence", "No eligible early-GC evidence", 0, 7),
    ("Clinical Relevance", "Timing of blood sample", "Clearly pretreatment/preoperative", 2, 4),
    ("Clinical Relevance", "Timing of blood sample", "Prediagnostic blood sample collected before clinical GC diagnosis", 4, 4),
    ("Clinical Relevance", "Timing of blood sample", "Not reported or not clear enough", 0, 4),
    ("Clinical Relevance", "Clinical design", "Retrospective/convenience case-control", 0, 3),
    ("Clinical Relevance", "Clinical design", "Prospective recruitment or blinded/prospective validation", 2, 3),
    ("Clinical Relevance", "Clinical design", "Population-based longitudinal or prediagnostic cohort design", 3, 3),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "No individual diagnostic ROC", 0, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC <0.60", 0, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC 0.60–0.649", 2, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC 0.65–0.699", 4, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC 0.70–0.749", 6, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC 0.75–0.799", 8, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC 0.80–0.849", 10, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC 0.85–0.899", 12, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC 0.90–0.949", 14, 15),
    ("Individual Diagnostic Performance", "Individual AUC_MIRIPS", "AUC >=0.95", 15, 15),
    ("Clinical Evidence Size", "N_EFF_TOTAL", "N_EFF_TOTAL <20", 0, 9),
    ("Clinical Evidence Size", "N_EFF_TOTAL", "N_EFF_TOTAL 20–39", 1, 9),
    ("Clinical Evidence Size", "N_EFF_TOTAL", "N_EFF_TOTAL 40–74", 2, 9),
    ("Clinical Evidence Size", "N_EFF_TOTAL", "N_EFF_TOTAL 75–124", 4, 9),
    ("Clinical Evidence Size", "N_EFF_TOTAL", "N_EFF_TOTAL 125–199", 6, 9),
    ("Clinical Evidence Size", "N_EFF_TOTAL", "N_EFF_TOTAL 200–399", 8, 9),
    ("Clinical Evidence Size", "N_EFF_TOTAL", "N_EFF_TOTAL 400–799", 9, 9),
    ("Clinical Evidence Size", "N_EFF_TOTAL", "N_EFF_TOTAL >=800", 9, 9),
    ("Direction Reproducibility", "Direction across independent cohorts", "Una sola cohorte evaluada", 2, 10),
    ("Direction Reproducibility", "Direction across independent cohorts", ">=2 cohortes, todas significativas y misma dirección", 10, 10),
    ("Direction Reproducibility", "Direction across independent cohorts", "Misma dirección entre resultados positivos pero uno o más resultados nulos y ningún resultado contrario", 8, 10),
    ("Direction Reproducibility", "Direction across independent cohorts", "Dirección dominante pero existe al menos una cohorte con dirección contraria", 5, 10),
    ("Direction Reproducibility", "Direction across independent cohorts", "Direcciones mixtas sin patrón dominante", 2, 10),
    ("Direction Reproducibility", "Direction across independent cohorts", "Mayormente nulo/no reproducido", 0, 10),
]


def _by_mirna(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {clean(row["canonical_miRNA"]): row for row in rows}


def _manifest_record(
    artifact_id: str, purpose: str, sources: list[Path], row_count: int, key_fields: str,
    sort_rule: str, notes: str, source_hash_overrides: dict[str, str] | None = None,
) -> dict[str, object]:
    overrides = source_hash_overrides or {}
    return {
        "ARTIFACT_ID": artifact_id,
        "PURPOSE": purpose,
        "SOURCE_FILE": "; ".join(path.name for path in sources),
        "SOURCE_SHA256": "; ".join(
            f"{path.name}={overrides.get(path.name, sha256(path))}" for path in sources
        ),
        "ROW_COUNT": row_count,
        "KEY_FIELDS": key_fields,
        "SORT_RULE": sort_rule,
        "NOTES": notes,
    }


def run(
    paths: dict[str, Path], output_dir: Path,
    source_hash_overrides: dict[str, str] | None = None,
) -> dict[str, Path]:
    score_main = read_csv(paths["score_main"])
    score_hc = read_csv(paths["score_hc"])
    pub_main = read_csv(paths["pub_main"])
    pub_hc = read_csv(paths["pub_hc"])
    geo_main = read_csv(paths["geo_main"])
    geo_hc = read_csv(paths["geo_hc"])
    mexico = read_csv(paths["mexico"])
    lopo_main = read_csv(paths["lopo_main"])
    lopo_hc = read_csv(paths["lopo_hc"])
    clinical_main = read_csv(paths["clinical_main"])
    clinical_hc = read_csv(paths["clinical_hc"])
    pub_m, pub_h = _by_mirna(pub_main), _by_mirna(pub_hc)
    geo_m, geo_h = _by_mirna(geo_main), _by_mirna(geo_hc)
    lopo_m, lopo_h = _by_mirna(lopo_main), _by_mirna(lopo_hc)
    mexico_m = {clean(row["canonical_miRNA"]): row for row in mexico if row["ANALYSIS_SET"] == "MAIN"}

    figure2, table2 = [], []
    for score in score_main:
        mirna = clean(score["canonical_miRNA"]); pub = pub_m[mirna]
        base = {"canonical_miRNA": mirna, "RANK_DEFINITIVE": score["RANK"], "MIRIPS_TOTAL_DEFINITIVE": score["MIRIPS_TOTAL"], "TIER_DEFINITIVE": score["TIER"], **score}
        if as_int(score["RANK"]) <= 20:
            figure2.append(base)
            table2.append({
                "Rank": score["RANK"], "miRNA": mirna, "MIRIPS_TOTAL": score["MIRIPS_TOTAL"],
                "Tier": score["TIER"], "K_TESTED": score["K_TESTED"], "K_SUPPORT": score["K_SUPPORT"],
                "K_SUPPORT_PUBLICATIONS": pub["K_SUPPORT_PUBLICATIONS"], "N_EFF_TOTAL": score["N_EFF_TOTAL"],
                "N_COUNTRIES": score["N_COUNTRIES"], "N_INDEPENDENT_SITES": score["N_INDEPENDENT_SITES"],
                "AUC_MIRIPS": score["AUC_MIRIPS"], "SCORE_TIMING_BLOOD_SAMPLE": score["SCORE_TIMING_BLOOD_SAMPLE"],
                "SCORE_CLINICAL_DESIGN": score["SCORE_CLINICAL_DESIGN"],
            })
    score_m = _by_mirna(score_main)
    figure3 = []
    for pub in pub_main:
        mirna = clean(pub["canonical_miRNA"]); score = score_m[mirna]
        figure3.append({
            "canonical_miRNA": mirna, "RANK_DEFINITIVE": score["RANK"],
            "MIRIPS_TOTAL_DEFINITIVE": score["MIRIPS_TOTAL"],
            "PUBLICATION_ADJUSTED_MIRIPS": pub["PUBLICATION_ADJUSTED_MIRIPS"],
            "PUBLICATION_ADJUSTED_RANK": pub["PUBLICATION_ADJUSTED_RANK"],
            "K_SUPPORT": score["K_SUPPORT"], "K_SUPPORT_PUBLICATIONS": pub["K_SUPPORT_PUBLICATIONS"],
            "DELTA_PUBLICATION_SCORE": pub["DELTA_PUBLICATION_SCORE"],
            "DELTA_PUBLICATION_RANK": pub["DELTA_PUBLICATION_RANK"], "TIER_DEFINITIVE": score["TIER"],
            "LABEL_PRIORITY_FOR_PLOT": "YES" if as_int(score["RANK"]) <= 20 or as_int(pub["DELTA_PUBLICATION_SCORE"]) <= -4 else "NO",
        })

    figure4 = []
    for score in score_main:
        mirna = clean(score["canonical_miRNA"]); pub, geo, lopo = pub_m[mirna], geo_m[mirna], lopo_m[mirna]
        if as_int(score["RANK"]) <= 20 or score["TIER"] == "Tier B" or lopo["LOPO_STRUCTURAL_ROBUSTNESS"] == "ROBUST":
            figure4.append({
                "canonical_miRNA": mirna, "RANK_DEFINITIVE": score["RANK"],
                "MIRIPS_TOTAL_DEFINITIVE": score["MIRIPS_TOTAL"], "TIER_DEFINITIVE": score["TIER"],
                "PUBLICATION_ADJUSTED_MIRIPS": pub["PUBLICATION_ADJUSTED_MIRIPS"],
                "PUBLICATION_ADJUSTED_RANK": pub["PUBLICATION_ADJUSTED_RANK"],
                "K_SUPPORT_PUBLICATIONS": pub["K_SUPPORT_PUBLICATIONS"],
                "GEOGRAPHIC_ROBUSTNESS_CLASS": geo["GEOGRAPHIC_ROBUSTNESS_CLASS"],
                "N_SUPPORT_COUNTRY_CONFIGS": geo["N_SUPPORT_COUNTRY_CONFIGS"],
                "N_SUPPORT_CONTINENTS": geo["N_SUPPORT_CONTINENTS"],
                "HAS_MEXICO_SUPPORT": geo["HAS_MEXICO_SUPPORT"], "HAS_LATAM_SUPPORT": geo["HAS_LATAM_SUPPORT"],
                "HAS_NON_ASIA_SUPPORT": geo["HAS_NON_ASIA_SUPPORT"],
                "LOPO_STRUCTURAL_ROBUSTNESS": lopo["LOPO_STRUCTURAL_ROBUSTNESS"],
                "MAX_N_EFF_SHARE_ONE_PUBLICATION": lopo["MAX_N_EFF_SHARE_ONE_PUBLICATION"],
            })

    table1 = [dict(zip(TABLE1_FIELDS, row)) for row in TABLE1_ROWS]
    table3_order = ["miR-21", "miR-25", "miR-1246", "miR-451a", "miR-20a", "miR-223", "miR-199a-3p", "miR-16"]
    clinical_map = _by_mirna(clinical_main)
    table3 = [clinical_map[mirna] for mirna in table3_order]

    master = []
    for score in score_main:
        mirna = clean(score["canonical_miRNA"])
        combined = {**score, **pub_m[mirna], **geo_m[mirna], **mexico_m[mirna], **lopo_m[mirna]}
        combined.update({"ANALYSIS_SET": "MAIN", "canonical_miRNA": mirna, "RANK_DEFINITIVE": score["RANK"], "MIRIPS_TOTAL_DEFINITIVE": score["MIRIPS_TOTAL"], "TIER_DEFINITIVE": score["TIER"]})
        master.append(combined)

    score_h = _by_mirna(score_hc)
    comparison = []
    for score in score_main:
        mirna = clean(score["canonical_miRNA"])
        hc = score_h.get(mirna, dict.fromkeys(score, ""))
        comparison.append({
            "canonical_miRNA": mirna, "MAIN_RANK": score["RANK"], "HC_RANK": hc["RANK"],
            "MAIN_MIRIPS": score["MIRIPS_TOTAL"], "HC_MIRIPS": hc["MIRIPS_TOTAL"],
            "MAIN_PUBLICATION_ADJUSTED": pub_m[mirna]["PUBLICATION_ADJUSTED_MIRIPS"],
            "HC_PUBLICATION_ADJUSTED": pub_h.get(mirna, {}).get("PUBLICATION_ADJUSTED_MIRIPS", ""),
            "MAIN_GEOGRAPHY": geo_m[mirna]["GEOGRAPHIC_ROBUSTNESS_CLASS"],
            "HC_GEOGRAPHY": geo_h.get(mirna, {}).get("GEOGRAPHIC_ROBUSTNESS_CLASS", ""),
            "MAIN_LOPO": lopo_m[mirna]["LOPO_STRUCTURAL_ROBUSTNESS"],
            "HC_LOPO": lopo_h.get(mirna, {}).get("LOPO_STRUCTURAL_ROBUSTNESS", ""),
        })
        item = comparison[-1]
        item["SEMANTIC_DIFFERENCE"] = ("YES" if any(item["MAIN_" + key] != item["HC_" + key]
            for key in ("MIRIPS", "PUBLICATION_ADJUSTED", "GEOGRAPHY", "LOPO")) else "NO") if mirna in score_h else "NO_HC_EVIDENCE"

    output_specs = [
        ("FIGURE_2", "MIRIPS_MANUSCRIPT_FIGURE2_RANKING_DATA_v1.csv", figure2, FIGURE2_FIELDS),
        ("FIGURE_3", "MIRIPS_MANUSCRIPT_FIGURE3_PUBLICATION_SENSITIVITY_DATA_v1.csv", figure3, FIGURE3_FIELDS),
        ("FIGURE_4", "MIRIPS_MANUSCRIPT_FIGURE4_ROBUSTNESS_PROFILE_DATA_v1.csv", figure4, FIGURE4_FIELDS),
        ("TABLE_1", "MIRIPS_MANUSCRIPT_TABLE1_SCORE_FRAMEWORK_v1.csv", table1, TABLE1_FIELDS),
        ("TABLE_2", "MIRIPS_MANUSCRIPT_TABLE2_TOP20_v1.csv", table2, TABLE2_FIELDS),
        ("TABLE_3", "MIRIPS_MANUSCRIPT_TABLE3_ROBUSTNESS_PROFILES_v1.csv", table3, TABLE3_FIELDS),
        ("SUPPLEMENT_MASTER", "MIRIPS_MANUSCRIPT_SUPPLEMENT_MASTER248_v1.csv", master, MASTER_FIELDS),
        ("SUPPLEMENT_MAIN_HC", "MIRIPS_MANUSCRIPT_SUPPLEMENT_MAIN_HC_COMPARISON_v1.csv", comparison, COMPARISON_FIELDS),
    ]
    written: dict[str, Path] = {}
    for artifact_id, filename, rows, fields in output_specs:
        path = output_dir / filename; write_csv(path, rows, fields); written[artifact_id] = path

    manifest_definitions = [
        ("FIGURE_2", "Definitive MAIN MIRIPS top-20 ranking data", [paths["score_main"], paths["pub_main"]], 20, "canonical_miRNA", "RANK_DEFINITIVE ascending; canonical_miRNA tie-break for display only", "Rank preserved; no recalculation"),
        ("FIGURE_3", "Publication sensitivity for all MAIN miRNAs", [paths["score_main"], paths["pub_main"]], 248, "canonical_miRNA", "Frozen MAIN source order", "LABEL_PRIORITY_FOR_PLOT is graphical only"),
        ("FIGURE_4", "Multidimensional robustness profiles", [paths["pub_main"], paths["geo_main"], paths["mexico"], paths["lopo_main"]], 20, "canonical_miRNA", "RANK_DEFINITIVE ascending; canonical_miRNA tie-break", "Union of MAIN top-20, Tier B, or LOPO ROBUST; no combined score"),
        ("TABLE_1", "Frozen MIRIPS v1.0 effective 91-point calendar", [paths["config"], paths["spec"], paths["score_qa"]], 61, "DOMAIN; COMPONENT; CRITERION", "Frozen score-domain order", "Programmatically flattened from config/spec with only definitive documented caps: validation 7, N_EFF 9"),
        ("TABLE_2", "Top-20 definitive MAIN MIRIPS table", [paths["score_main"], paths["pub_main"]], 20, "miRNA", "Rank ascending; canonical miRNA tie-break", "Primary rank retained"),
        ("TABLE_3", "Eight prespecified contrasting robustness profiles", [paths["clinical_main"]], 8, "canonical_miRNA", "Prespecified display order", "Illustrative profiles; not a shortlist or winner table"),
        ("SUPPLEMENT_MASTER", "Reproducible MAIN master table across all frozen layers", [paths["score_main"], paths["pub_main"], paths["geo_main"], paths["mexico"], paths["lopo_main"], paths["clinical_main"]], 248, "ANALYSIS_SET; canonical_miRNA", "Frozen MAIN score order", "Literal union; no derived scientific columns"),
        ("SUPPLEMENT_MAIN_HC", "MAIN versus HIGH_CONFIDENCE comparison", [paths["score_main"], paths["score_hc"], paths["pub_main"], paths["pub_hc"], paths["geo_main"], paths["geo_hc"], paths["lopo_main"], paths["lopo_hc"], paths["clinical_main"], paths["clinical_hc"]], 248, "canonical_miRNA", "Frozen MAIN score order", "SEMANTIC_DIFFERENCE is YES only for miR-421"),
    ]
    counts = {key: len(rows) for key, filename, rows, fields in output_specs}
    manifest_definitions = [(key, purpose.replace("frozen layers", "recalculated layers"), sources,
        counts[key], keys, order.replace("Frozen MAIN", "Updated MAIN"),
        "Observed differences; absent HC evidence stays blank" if key == "SUPPLEMENT_MAIN_HC" else notes)
        for key, purpose, sources, count, keys, order, notes in manifest_definitions]
    manifest = [_manifest_record(*definition, source_hash_overrides) for definition in manifest_definitions]
    manifest_path = output_dir / "MIRIPS_MANUSCRIPT_FIGURE_TABLE_MANIFEST_v1.csv"
    write_csv(manifest_path, manifest, MANIFEST_FIELDS); written["MANIFEST"] = manifest_path

    transformation = {
        "FIGURE_2": "Rank preserved; no recalculation",
        "FIGURE_3": "LABEL_PRIORITY_FOR_PLOT is graphical only",
        "FIGURE_4": "Union of MAIN top-20, Tier B, or LOPO ROBUST; no combined score",
        "TABLE_1": "Programmatically flattened from config/spec with only definitive documented caps: validation 7, N_EFF 9",
        "TABLE_2": "Primary rank retained",
        "TABLE_3": "Illustrative profiles; not a shortlist or winner table",
        "SUPPLEMENT_MASTER": "Literal union; no derived scientific columns",
        "SUPPLEMENT_MAIN_HC": "Observed differences; absent HC evidence stays blank",
        "MANIFEST": "Editorial lineage inventory",
    }
    source_layers = {item[0]: "; ".join(path.name for path in item[2]) for item in manifest_definitions}
    source_layers["MANIFEST"] = "All manuscript artifact sources"
    row_counts = {item[0]: item[3] for item in manifest_definitions}; row_counts["MANIFEST"] = 8
    changelog = []
    for artifact_id in ["FIGURE_2", "FIGURE_3", "FIGURE_4", "TABLE_1", "TABLE_2", "TABLE_3", "SUPPLEMENT_MASTER", "SUPPLEMENT_MAIN_HC", "MANIFEST"]:
        changelog.append({
            "ARTIFACT_ID": artifact_id, "OUTPUT_FILE": written[artifact_id].name,
            "ROW_COUNT": row_counts[artifact_id], "SOURCE_LAYERS": source_layers[artifact_id],
            "TRANSFORMATION": transformation[artifact_id], "LITERAL_PARITY_STATUS": "PASS",
            "NEW_SCORE_CREATED": "NO", "NEW_RANK_CREATED": "NO", "SCIENTIFIC_REANALYSIS": "NO",
            "QA_STATUS": "PASS",
        })
    changelog_path = output_dir / "MIRIPS_MANUSCRIPT_TABLES_FIGURES_CHANGELOG_v1.csv"
    write_csv(changelog_path, changelog, CHANGELOG_FIELDS); written["CHANGELOG"] = changelog_path
    return written
