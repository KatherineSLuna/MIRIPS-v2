from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from .io import as_int, clean, fixed_decimal, read_csv, split_semicolon, write_csv, yes
from .xlsx_read import read_sheet_records


OUTPUT_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE",
    "TIER_DEFINITIVE", "PUBLICATION_ADJUSTED_MIRIPS", "PUBLICATION_ADJUSTED_RANK",
    "K_SUPPORT_PUBLICATIONS", "SUPPORT_PMIDS", "GEOGRAPHIC_ROBUSTNESS_CLASS",
    "TOTAL_N_EFF_DEFINITIVE", "TOTAL_SUPPORT_N_EFF", "MAX_N_EFF_SHARE_ONE_PUBLICATION",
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

DETAIL_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "DELETION_ORDER", "REMOVED_PMID",
    "PUBLICATION_N_EFF", "TOTAL_SUPPORT_N_EFF_BEFORE", "REMAINING_SUPPORT_PUBLICATIONS",
    "REMAINING_SUPPORT_PMIDS", "REMAINING_COUNTRY_CONFIGS",
    "REMAINING_COUNTRY_CONFIGURATION_LIST", "REMAINING_CONTINENTS",
    "REMAINING_CONTINENT_LIST", "REMAINING_SUPPORT_N_EFF",
    "REMAINING_SUPPORT_N_EFF_SHARE", "IS_MIN_REMAINING_SUPPORT_PUBLICATIONS",
    "IS_MIN_REMAINING_COUNTRY_CONFIGS", "IS_MIN_REMAINING_CONTINENTS",
    "IS_MIN_REMAINING_SUPPORT_N_EFF", "IS_MOST_STRUCTURALLY_INFLUENTIAL",
    "LOPO_STRUCTURAL_ROBUSTNESS",
]

CHANGELOG_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "HISTORICAL_REFERENCE_STATUS",
    "HISTORICAL_MAX_N_EFF_SHARE_ONE_PUBLICATION", "DEFINITIVE_MAX_N_EFF_SHARE_ONE_PUBLICATION",
    "HISTORICAL_PUBLICATION_WITH_MAX_N_EFF_SHARE", "DEFINITIVE_PUBLICATION_WITH_MAX_N_EFF_SHARE",
    "HISTORICAL_LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS",
    "DEFINITIVE_LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS",
    "HISTORICAL_LOPO_MIN_REMAINING_COUNTRY_CONFIGS",
    "DEFINITIVE_LOPO_MIN_REMAINING_COUNTRY_CONFIGS",
    "HISTORICAL_LOPO_MIN_REMAINING_CONTINENTS", "DEFINITIVE_LOPO_MIN_REMAINING_CONTINENTS",
    "HISTORICAL_LOPO_STRUCTURAL_ROBUSTNESS", "DEFINITIVE_LOPO_STRUCTURAL_ROBUSTNESS",
    "LOPO_CLASS_TRANSITION", "HISTORICAL_SUPPORT_PMIDS", "DEFINITIVE_SUPPORT_PMIDS",
    "TOTAL_SUPPORT_N_EFF", "LOPO_MIN_REMAINING_SUPPORT_N_EFF",
    "MIRIPS_SCORE_RANK_TIER_PRESERVATION", "PUBLICATION_SENSITIVITY_PRESERVATION",
    "GEOGRAPHY_PRESERVATION", "MAIN_HC_LOPO_STATUS", "HISTORICAL_PARITY_SEMANTICS",
    "DEFINITIVE_LOPO_SEMANTICS", "CHANGE_SUMMARY",
]


def _row_pmids(row: dict[str, str]) -> list[str]:
    return split_semicolon(row.get("PMIDs_CONTRIBUTING")) or split_semicolon(row.get("SOURCE_PMID"))


def _parse_geography(value: object) -> dict[str, tuple[str, str]]:
    result: dict[str, tuple[str, str]] = {}
    for item in split_semicolon(value):
        if "=" not in item or "|" not in item:
            continue
        pmid, pair = item.split("=", 1)
        country, continent = pair.split("|", 1)
        result[pmid] = (country, continent)
    return result


def _classify(k_support: int, min_countries: int, max_n_eff_share: Decimal) -> str:
    # Frozen rules from MIRIPS_PUBLICATION_GEOGRAPHIC_ROBUSTNESS_v1.xlsx/README.
    if k_support >= 5 and min_countries >= 2 and max_n_eff_share <= Decimal("0.50"):
        return "ROBUST"
    if k_support >= 3 and (k_support - 1) >= 2 and max_n_eff_share <= Decimal("0.67"):
        return "MODERATE"
    return "FRAGILE"


def calculate(
    trace_rows: list[dict[str, str]],
    scores_by_set: dict[str, list[dict[str, str]]],
    publication_by_set: dict[str, list[dict[str, str]]],
    geography_by_set: dict[str, list[dict[str, str]]],
) -> tuple[dict[str, list[dict[str, object]]], list[dict[str, object]]]:
    trace_groups: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in trace_rows:
        trace_groups[(clean(row.get("ANALYSIS_SET")), clean(row.get("canonical_miRNA")))].append(row)
    outputs: dict[str, list[dict[str, object]]] = {}
    all_detail: list[dict[str, object]] = []
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        publication = {clean(row["canonical_miRNA"]): row for row in publication_by_set[analysis_set]}
        geography = {clean(row["canonical_miRNA"]): row for row in geography_by_set[analysis_set]}
        set_rows: list[dict[str, object]] = []
        for score in scores_by_set[analysis_set]:
            mirna = clean(score["canonical_miRNA"])
            pub = publication[mirna]
            geo = geography[mirna]
            support_pmids = split_semicolon(pub.get("SUPPORT_PMIDS"))
            support_set = set(support_pmids)
            trace = trace_groups[(analysis_set, mirna)]
            publication_n_eff = {pmid: 0 for pmid in support_pmids}
            for item in trace:
                if not yes(item.get("COUNTS_TO_N_EFF_EFFECTIVE")):
                    continue
                for pmid in _row_pmids(item):
                    if pmid in support_set:
                        publication_n_eff[pmid] += as_int(item.get("N_EFF"))
            total_support_n_eff = sum(publication_n_eff.values())
            geo_by_pmid = _parse_geography(geo.get("SUPPORT_PUBLICATION_GEOGRAPHY"))
            deletion_rows: list[dict[str, object]] = []
            for deletion_order, removed in enumerate(support_pmids, start=1):
                remaining = [pmid for pmid in support_pmids if pmid != removed]
                countries = sorted({geo_by_pmid.get(pmid, ("UNRESOLVED", "UNRESOLVED"))[0] for pmid in remaining if geo_by_pmid.get(pmid, ("UNRESOLVED", "UNRESOLVED"))[0] != "UNRESOLVED"})
                continents = sorted({geo_by_pmid.get(pmid, ("UNRESOLVED", "UNRESOLVED"))[1] for pmid in remaining if geo_by_pmid.get(pmid, ("UNRESOLVED", "UNRESOLVED"))[1] != "UNRESOLVED"})
                remaining_n_eff = total_support_n_eff - publication_n_eff[removed]
                remaining_share = (
                    Decimal(remaining_n_eff) / Decimal(total_support_n_eff)
                    if total_support_n_eff else Decimal(0)
                )
                deletion_rows.append({
                    "ANALYSIS_SET": analysis_set,
                    "canonical_miRNA": mirna,
                    "DELETION_ORDER": deletion_order,
                    "REMOVED_PMID": removed,
                    "PUBLICATION_N_EFF": publication_n_eff[removed],
                    "TOTAL_SUPPORT_N_EFF_BEFORE": total_support_n_eff,
                    "REMAINING_SUPPORT_PUBLICATIONS": len(remaining),
                    "REMAINING_SUPPORT_PMIDS": "; ".join(remaining),
                    "REMAINING_COUNTRY_CONFIGS": len(countries),
                    "REMAINING_COUNTRY_CONFIGURATION_LIST": "; ".join(countries),
                    "REMAINING_CONTINENTS": len(continents),
                    "REMAINING_CONTINENT_LIST": "; ".join(continents),
                    "REMAINING_SUPPORT_N_EFF": remaining_n_eff,
                    "REMAINING_SUPPORT_N_EFF_SHARE": fixed_decimal(remaining_share, 4),
                })
            if deletion_rows:
                min_support = min(as_int(row["REMAINING_SUPPORT_PUBLICATIONS"]) for row in deletion_rows)
                min_countries = min(as_int(row["REMAINING_COUNTRY_CONFIGS"]) for row in deletion_rows)
                min_continents = min(as_int(row["REMAINING_CONTINENTS"]) for row in deletion_rows)
                min_n_eff = min(as_int(row["REMAINING_SUPPORT_N_EFF"]) for row in deletion_rows)
                influential = min(
                    deletion_rows,
                    key=lambda row: (
                        as_int(row["REMAINING_COUNTRY_CONFIGS"]),
                        as_int(row["REMAINING_CONTINENTS"]),
                        as_int(row["REMAINING_SUPPORT_N_EFF"]),
                        as_int(row["DELETION_ORDER"]),
                    ),
                )["REMOVED_PMID"]
                # Historical max() behavior retained the last source-order PMID
                # when N_EFF contributions tied.
                maximum_pmid = max(
                    support_pmids,
                    key=lambda pmid: (publication_n_eff[pmid], support_pmids.index(pmid)),
                )
                maximum_share = Decimal(publication_n_eff[maximum_pmid]) / Decimal(total_support_n_eff) if total_support_n_eff else Decimal(0)
            else:
                min_support = min_countries = min_continents = min_n_eff = 0
                influential = maximum_pmid = ""
                maximum_share = Decimal(0)
            robustness = _classify(len(support_pmids), min_countries, maximum_share)
            for detail in deletion_rows:
                detail["IS_MIN_REMAINING_SUPPORT_PUBLICATIONS"] = "YES" if as_int(detail["REMAINING_SUPPORT_PUBLICATIONS"]) == min_support else "NO"
                detail["IS_MIN_REMAINING_COUNTRY_CONFIGS"] = "YES" if as_int(detail["REMAINING_COUNTRY_CONFIGS"]) == min_countries else "NO"
                detail["IS_MIN_REMAINING_CONTINENTS"] = "YES" if as_int(detail["REMAINING_CONTINENTS"]) == min_continents else "NO"
                detail["IS_MIN_REMAINING_SUPPORT_N_EFF"] = "YES" if as_int(detail["REMAINING_SUPPORT_N_EFF"]) == min_n_eff else "NO"
                detail["IS_MOST_STRUCTURALLY_INFLUENTIAL"] = "YES" if detail["REMOVED_PMID"] == influential else "NO"
                detail["LOPO_STRUCTURAL_ROBUSTNESS"] = robustness
                all_detail.append(detail)
            min_n_eff_share = Decimal(min_n_eff) / Decimal(total_support_n_eff) if total_support_n_eff else Decimal(0)
            broad = clean(geo["GEOGRAPHIC_ROBUSTNESS_CLASS"]) in {"BROAD_CROSS_CONTINENT", "BROAD_BUT_ASIA_DOMINANT"}
            mexico_or_latam = yes(geo.get("HAS_MEXICO_SUPPORT")) or yes(geo.get("HAS_LATAM_SUPPORT"))
            set_rows.append({
                "ANALYSIS_SET": analysis_set,
                "canonical_miRNA": mirna,
                "RANK_DEFINITIVE": score["RANK"],
                "MIRIPS_TOTAL_DEFINITIVE": score["MIRIPS_TOTAL"],
                "TIER_DEFINITIVE": score["TIER"],
                "PUBLICATION_ADJUSTED_MIRIPS": pub["PUBLICATION_ADJUSTED_MIRIPS"],
                "PUBLICATION_ADJUSTED_RANK": pub["PUBLICATION_ADJUSTED_RANK"],
                "K_SUPPORT_PUBLICATIONS": len(support_pmids),
                "SUPPORT_PMIDS": "; ".join(support_pmids),
                "GEOGRAPHIC_ROBUSTNESS_CLASS": geo["GEOGRAPHIC_ROBUSTNESS_CLASS"],
                "TOTAL_N_EFF_DEFINITIVE": score["N_EFF_TOTAL"],
                "TOTAL_SUPPORT_N_EFF": total_support_n_eff,
                "MAX_N_EFF_SHARE_ONE_PUBLICATION": fixed_decimal(maximum_share, 4),
                "PUBLICATION_WITH_MAX_N_EFF_SHARE": maximum_pmid,
                "PUBLICATION_WITH_MAX_N_EFF_SHARE_IS_SUPPORT": "YES" if maximum_pmid else "NA_NO_SUPPORT_PUBLICATION",
                "LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS": min_support,
                "LOPO_MIN_REMAINING_COUNTRY_CONFIGS": min_countries,
                "LOPO_MIN_REMAINING_CONTINENTS": min_continents,
                "LOPO_MIN_REMAINING_SUPPORT_N_EFF": min_n_eff,
                "LOPO_MIN_REMAINING_SUPPORT_N_EFF_SHARE": fixed_decimal(min_n_eff_share, 4),
                "MOST_STRUCTURALLY_INFLUENTIAL_PMID": influential,
                "LOPO_STRUCTURAL_ROBUSTNESS": robustness,
                "N_LOPO_DELETIONS": len(deletion_rows),
                "TOP20_DEFINITIVE": "YES" if as_int(score["RANK"]) <= 20 else "NO",
                "TOP20_PUBLICATION_ADJUSTED": "YES" if as_int(pub["PUBLICATION_ADJUSTED_RANK"]) <= 20 else "NO",
                "MIRIPS_GE_65_AND_LOPO_FRAGILE": "YES" if as_int(score["MIRIPS_TOTAL"]) >= 65 and robustness == "FRAGILE" else "NO",
                "PUBLICATION_MIRIPS_GE_60_AND_LOPO_FRAGILE": "YES" if as_int(pub["PUBLICATION_ADJUSTED_MIRIPS"]) >= 60 and robustness == "FRAGILE" else "NO",
                "BROAD_CROSS_CONTINENT_AND_LOPO_ROBUST": "YES" if broad and robustness == "ROBUST" else "NO",
                "MEXICO_LATAM_SUPPORT_AND_LOPO_ROBUST_OR_MODERATE": "YES" if mexico_or_latam and robustness in {"ROBUST", "MODERATE"} else "NO",
                "LOPO_N_EFF_DENOMINATOR": "TOTAL_SUPPORT_N_EFF",
                "PRESERVATION_STATUS": "MIRIPS_RANK_TIER_PUBLICATION_AND_GEOGRAPHY_UNCHANGED",
            })
        outputs[analysis_set] = set_rows
    return outputs, all_detail


def _historical(path: Path) -> dict[str, dict[str, str]]:
    rows = read_csv(path) if path.suffix.lower() == ".csv" else read_sheet_records(path, "ALL_193")
    return {clean(row.get("canonical_miRNA")): row for row in rows}


def build_changelog(outputs: dict[str, list[dict[str, object]]], historical: dict[str, dict[str, str]]) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        for row in outputs[analysis_set]:
            mirna = clean(row["canonical_miRNA"])
            old = historical.get(mirna)
            old_class = clean(old.get("LOPO_STRUCTURAL_ROBUSTNESS")) if old else ""
            new_class = clean(row["LOPO_STRUCTURAL_ROBUSTNESS"])
            result.append({
                "ANALYSIS_SET": analysis_set,
                "canonical_miRNA": mirna,
                "HISTORICAL_REFERENCE_STATUS": "HISTORICAL_REFERENCE_AVAILABLE" if old else "NEW_DEFINITIVE_MIRNA_NO_HISTORICAL_REFERENCE",
                "HISTORICAL_MAX_N_EFF_SHARE_ONE_PUBLICATION": clean(old.get("MAX_N_EFF_SHARE_ONE_PUBLICATION")) if old else "",
                "DEFINITIVE_MAX_N_EFF_SHARE_ONE_PUBLICATION": row["MAX_N_EFF_SHARE_ONE_PUBLICATION"],
                "HISTORICAL_PUBLICATION_WITH_MAX_N_EFF_SHARE": clean(old.get("PUBLICATION_WITH_MAX_N_EFF_SHARE")) if old else "",
                "DEFINITIVE_PUBLICATION_WITH_MAX_N_EFF_SHARE": row["PUBLICATION_WITH_MAX_N_EFF_SHARE"],
                "HISTORICAL_LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS": clean(old.get("LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS")) if old else "",
                "DEFINITIVE_LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS": row["LOPO_MIN_REMAINING_SUPPORT_PUBLICATIONS"],
                "HISTORICAL_LOPO_MIN_REMAINING_COUNTRY_CONFIGS": clean(old.get("LOPO_MIN_REMAINING_COUNTRY_CONFIGS")) if old else "",
                "DEFINITIVE_LOPO_MIN_REMAINING_COUNTRY_CONFIGS": row["LOPO_MIN_REMAINING_COUNTRY_CONFIGS"],
                "HISTORICAL_LOPO_MIN_REMAINING_CONTINENTS": clean(old.get("LOPO_MIN_REMAINING_CONTINENTS")) if old else "",
                "DEFINITIVE_LOPO_MIN_REMAINING_CONTINENTS": row["LOPO_MIN_REMAINING_CONTINENTS"],
                "HISTORICAL_LOPO_STRUCTURAL_ROBUSTNESS": old_class,
                "DEFINITIVE_LOPO_STRUCTURAL_ROBUSTNESS": new_class,
                "LOPO_CLASS_TRANSITION": f"{old_class}->{new_class}" if old else f"NEW->{new_class}",
                "HISTORICAL_SUPPORT_PMIDS": clean(old.get("SUPPORT_PMIDS")) if old else "",
                "DEFINITIVE_SUPPORT_PMIDS": row["SUPPORT_PMIDS"],
                "TOTAL_SUPPORT_N_EFF": row["TOTAL_SUPPORT_N_EFF"],
                "LOPO_MIN_REMAINING_SUPPORT_N_EFF": row["LOPO_MIN_REMAINING_SUPPORT_N_EFF"],
                "MIRIPS_SCORE_RANK_TIER_PRESERVATION": "UNCHANGED",
                "PUBLICATION_SENSITIVITY_PRESERVATION": "UNCHANGED",
                "GEOGRAPHY_PRESERVATION": "UNCHANGED",
                "MAIN_HC_LOPO_STATUS": "EXPECTED_DIFFERENCE_MIR_421" if mirna == "miR-421" else "IDENTICAL_LOPO_SEMANTICS",
                "HISTORICAL_PARITY_SEMANTICS": "EXACT_WORKBOOK_REPRODUCTION_BEFORE_DEFINITIVE_RUN",
                "DEFINITIVE_LOPO_SEMANTICS": "SUPPORT_PUBLICATION_ONLY_WITH_TOTAL_SUPPORT_N_EFF_DENOMINATOR",
                "CHANGE_SUMMARY": "Historical comparison only; definitive MIRIPS inputs unchanged" if old else "New definitive miRNA; no historical LOPO comparator",
            })
    return result


def run(
    trace_path: Path,
    main_score_path: Path,
    hc_score_path: Path,
    main_publication_path: Path,
    hc_publication_path: Path,
    main_geography_path: Path,
    hc_geography_path: Path,
    historical_workbook_path: Path,
    output_dir: Path,
) -> dict[str, Path]:
    outputs, detail = calculate(
        read_csv(trace_path),
        {"MAIN": read_csv(main_score_path), "HIGH_CONFIDENCE": read_csv(hc_score_path)},
        {"MAIN": read_csv(main_publication_path), "HIGH_CONFIDENCE": read_csv(hc_publication_path)},
        {"MAIN": read_csv(main_geography_path), "HIGH_CONFIDENCE": read_csv(hc_geography_path)},
    )
    paths: dict[str, Path] = {}
    for analysis_set, filename in [
        ("MAIN", "MIRIPS_LOPO_MAIN_EXTENDED146_DEFINITIVE_v1.csv"),
        ("HIGH_CONFIDENCE", "MIRIPS_LOPO_HIGH_CONFIDENCE_EXTENDED146_DEFINITIVE_v1.csv"),
    ]:
        path = output_dir / filename
        write_csv(path, outputs[analysis_set], OUTPUT_FIELDS)
        paths[analysis_set] = path
    detail_path = output_dir / "MIRIPS_LOPO_PUBLICATION_DELETION_DETAIL_EXTENDED146_DEFINITIVE_v1.csv"
    write_csv(detail_path, detail, DETAIL_FIELDS)
    paths["DETAIL"] = detail_path
    changelog_path = output_dir / "MIRIPS_LOPO_EXTENDED146_DEFINITIVE_CHANGELOG_v1.csv"
    write_csv(changelog_path, build_changelog(outputs, _historical(historical_workbook_path)), CHANGELOG_FIELDS)
    paths["CHANGELOG"] = changelog_path
    return paths
