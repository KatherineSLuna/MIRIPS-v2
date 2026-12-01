from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from ..mirips_core.io import as_int, clean, fixed_decimal, read_csv, split_semicolon, write_csv, yes
from ..mirips_core.xlsx_read import read_sheet_records


COUNTRY_TO_CONTINENT = {
    "CHINA": "ASIA",
    "EGYPT": "AFRICA",
    "INDIA": "ASIA",
    "IRAN": "ASIA",
    "ITALY": "EUROPE",
    "JAPAN": "ASIA",
    "LITHUANIA": "EUROPE",
    "MEXICO": "LATIN_AMERICA",
    "MULTICOUNTRY_POLAND_GERMANY": "EUROPE",
    "POLAND": "EUROPE",
    "RUSSIA": "EUROPE",
    "SINGAPORE": "ASIA",
    "SOUTH KOREA": "ASIA",
    "SPAIN": "EUROPE",
    "TAIWAN": "ASIA",
    "TURKEY": "ASIA",
    "UNITED STATES": "NORTH_AMERICA",
}

LATAM_COUNTRIES = {"MEXICO", "ARGENTINA", "BOLIVIA", "BRAZIL", "CHILE", "COLOMBIA",
    "COSTA RICA", "CUBA", "DOMINICAN REPUBLIC", "ECUADOR", "EL SALVADOR", "GUATEMALA",
    "HAITI", "HONDURAS", "NICARAGUA", "PANAMA", "PARAGUAY", "PERU", "URUGUAY", "VENEZUELA"}
COUNTRY_TO_CONTINENT.update(dict.fromkeys(LATAM_COUNTRIES, "LATIN_AMERICA"))
COUNTRY_TO_CONTINENT.update({"CANADA": "NORTH_AMERICA", "AUSTRALIA": "OCEANIA",
    "NEW ZEALAND": "OCEANIA", "GERMANY": "EUROPE", "FRANCE": "EUROPE",
    "UNITED KINGDOM": "EUROPE", "PORTUGAL": "EUROPE", "NETHERLANDS": "EUROPE"})

OUTPUT_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE",
    "TIER_DEFINITIVE", "PUBLICATION_ADJUSTED_MIRIPS", "PUBLICATION_ADJUSTED_RANK",
    "K_SUPPORT_PUBLICATIONS", "N_SUPPORT_PUBLICATIONS", "SUPPORT_PMIDS",
    "N_SUPPORT_COUNTRY_CONFIGS", "N_SUPPORT_CONTINENTS", "SUPPORT_COUNTRIES",
    "SUPPORT_CONTINENTS", "N_UNRESOLVED_SUPPORT_PUBLICATIONS",
    "UNRESOLVED_SUPPORT_PUBLICATIONS", "MODAL_COUNTRY", "MODAL_COUNTRY_SHARE",
    "MODAL_CONTINENT", "MODAL_CONTINENT_SHARE", "ASIA_ONLY_SUPPORT",
    "GEOGRAPHIC_ROBUSTNESS_CLASS", "HAS_MEXICO_SUPPORT", "N_MEXICO_SUPPORT_PUBLICATIONS",
    "MEXICO_SUPPORT_PMIDS", "HAS_LATAM_SUPPORT", "N_LATAM_SUPPORT_PUBLICATIONS",
    "LATAM_SUPPORT_PMIDS", "LATAM_SUPPORT_COUNTRIES", "HAS_NON_ASIA_SUPPORT",
    "N_NON_ASIA_SUPPORT_PUBLICATIONS", "NON_ASIA_SUPPORT_PMIDS", "NON_ASIA_SUPPORT_COUNTRIES",
    "N_NON_ASIA_CONTINENTS", "MEXICO_LATAM_EVIDENCE_CLASS",
    "SUPPORT_PUBLICATION_GEOGRAPHY", "GEOGRAPHY_LINEAGE_STATUS",
]

MEXICO_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "RANK_DEFINITIVE", "MIRIPS_TOTAL_DEFINITIVE",
    "TIER_DEFINITIVE", "PUBLICATION_ADJUSTED_RANK", "PUBLICATION_ADJUSTED_MIRIPS",
    "K_SUPPORT_PUBLICATIONS", "SUPPORT_PMIDS", "SUPPORT_COUNTRIES", "SUPPORT_CONTINENTS",
    "N_UNRESOLVED_SUPPORT_PUBLICATIONS", "GEOGRAPHIC_ROBUSTNESS_CLASS",
    "HAS_MEXICO_SUPPORT", "N_MEXICO_SUPPORT_PUBLICATIONS", "MEXICO_SUPPORT_PMIDS",
    "HAS_LATAM_SUPPORT", "N_LATAM_SUPPORT_PUBLICATIONS", "LATAM_SUPPORT_PMIDS",
    "LATAM_SUPPORT_COUNTRIES", "HAS_NON_ASIA_SUPPORT", "N_NON_ASIA_SUPPORT_PUBLICATIONS",
    "NON_ASIA_SUPPORT_PMIDS", "NON_ASIA_SUPPORT_COUNTRIES", "N_NON_ASIA_CONTINENTS",
    "MEXICO_LATAM_EVIDENCE_CLASS", "MAIN_HC_GEOGRAPHY_STATUS",
]

CHANGELOG_FIELDS = [
    "ANALYSIS_SET", "canonical_miRNA", "HISTORICAL_REFERENCE_STATUS",
    "HISTORICAL_SUPPORT_PMIDS", "DEFINITIVE_SUPPORT_PMIDS", "ADDED_SUPPORT_PMIDS",
    "REMOVED_SUPPORT_PMIDS", "HISTORICAL_SUPPORT_COUNTRIES", "DEFINITIVE_SUPPORT_COUNTRIES",
    "HISTORICAL_GEOGRAPHIC_ROBUSTNESS_CLASS", "DEFINITIVE_GEOGRAPHIC_ROBUSTNESS_CLASS",
    "GEOGRAPHIC_CLASS_TRANSITION", "HAS_MEXICO_SUPPORT", "HAS_LATAM_SUPPORT",
    "HAS_NON_ASIA_SUPPORT", "MEXICO_LATAM_EVIDENCE_CLASS", "MIRIPS_DEFINITIVE_PRESERVATION",
    "PUBLICATION_SENSITIVITY_PRESERVATION", "MAIN_HC_GEOGRAPHY_STATUS", "CHANGE_SUMMARY",
]


def _pmid_key(value: str) -> tuple[int, str]:
    return (int(value), value) if value.isdigit() else (10**18, value)


def _row_pmids(row: dict[str, str]) -> list[str]:
    return split_semicolon(row.get("PMIDs_CONTRIBUTING")) or split_semicolon(row.get("SOURCE_PMID"))


def _configuration(values: set[str]) -> tuple[str, str]:
    if not values:
        return "UNRESOLVED", "UNRESOLVED"
    countries = sorted(values)
    country = countries[0] if len(countries) == 1 else " + ".join(countries)
    continents = {COUNTRY_TO_CONTINENT.get(item, "UNRESOLVED") for item in countries}
    continent = "UNRESOLVED" if "UNRESOLVED" in continents else (next(iter(continents)) if len(continents) == 1 else "MULTICONTINENT")
    return country, continent


def _modal(values: list[str]) -> tuple[str, str]:
    if not values:
        return "", "0"
    counts = Counter(values)
    maximum = max(counts.values())
    # Counter preserves first-seen order, reproducing the historical tie rule.
    modal = next(value for value in counts if counts[value] == maximum)
    return modal, fixed_decimal(Decimal(maximum) / Decimal(len(values)), 4)


def _geographic_class(n: int, countries: int, continents: int, asia_share: Decimal, asia_only: bool) -> str:
    if n == 0:
        return "NO_SUPPORT_PUBLICATION"
    if n == 1:
        return "SINGLE_PUBLICATION"
    if n == 2:
        return "TWO_PUBLICATIONS_ONLY"
    if n >= 5 and countries >= 3 and continents >= 2:
        return "BROAD_BUT_ASIA_DOMINANT" if asia_share > Decimal("0.80") else "BROAD_CROSS_CONTINENT"
    if countries >= 2 and continents >= 2:
        return "CROSS_CONTINENT_LIMITED"
    if asia_only:
        return "ASIA_CONCENTRATED"
    # The extension can contain several papers from one non-Asian region.
    # Do not label that new configuration "cross-continent".
    return "NON_ASIA_REGIONAL_SUPPORT"


def calculate(
    trace_rows: list[dict[str, str]],
    scores_by_set: dict[str, list[dict[str, str]]],
    publication_by_set: dict[str, list[dict[str, str]]],
) -> dict[str, list[dict[str, object]]]:
    trace_groups: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in trace_rows:
        trace_groups[(clean(row.get("ANALYSIS_SET")), clean(row.get("canonical_miRNA")))].append(row)
    result: dict[str, list[dict[str, object]]] = {}
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        publication = {clean(row["canonical_miRNA"]): row for row in publication_by_set[analysis_set]}
        rows_out: list[dict[str, object]] = []
        for score in scores_by_set[analysis_set]:
            mirna = clean(score["canonical_miRNA"])
            pub = publication[mirna]
            support_pmids = split_semicolon(pub.get("SUPPORT_PMIDS"))
            trace = trace_groups[(analysis_set, mirna)]
            geography: list[tuple[str, str, str]] = []
            for pmid in support_pmids:
                countries: set[str] = set()
                for item in trace:
                    if not yes(item.get("COUNTS_TO_SUPPORT_EFFECTIVE")) or pmid not in _row_pmids(item):
                        continue
                    countries.update(split_semicolon(item.get("COUNTRIES_EFFECTIVE_FOR_SCORE")))
                country, continent = _configuration(countries)
                geography.append((pmid, country, continent))
            country_values = [country for _, country, _ in geography]
            continent_values = [continent for _, _, continent in geography]
            resolved_countries = sorted({value for value in country_values if value != "UNRESOLVED"})
            resolved_continents = sorted({value for value in continent_values if value != "UNRESOLVED"})
            unresolved_ids = [pmid for pmid, country, continent in geography if "UNRESOLVED" in (country, continent)]
            unresolved = len(unresolved_ids)
            modal_country, modal_country_share = _modal(country_values)
            modal_continent, modal_continent_share = _modal(continent_values)
            resolved_continent_values = [value for value in continent_values if value != "UNRESOLVED"]
            asia_only = bool(resolved_continent_values) and all(value == "ASIA" for value in resolved_continent_values)
            asia_share = (
                Decimal(sum(value == "ASIA" for value in continent_values)) / Decimal(len(continent_values))
                if continent_values else Decimal(0)
            )
            mexico = [pmid for pmid, country, _ in geography if "MEXICO" in country.split(" + ")]
            latam = [pmid for pmid, country, _ in geography if any(item in LATAM_COUNTRIES for item in country.split(" + "))]
            latam_countries = sorted({item for _, country, _ in geography for item in country.split(" + ") if item in LATAM_COUNTRIES})
            non_asia = [(pmid, country, continent) for pmid, country, continent in geography if continent not in {"ASIA", "UNRESOLVED"}]
            non_asia_countries = sorted({country for _, country, _ in non_asia})
            non_asia_continents = sorted({continent for _, _, continent in non_asia})
            if mexico:
                evidence_class = "DIRECT_MEXICO_SUPPORT"
            elif latam:
                evidence_class = "LATAM_SUPPORT_NO_MEXICO"
            elif non_asia:
                evidence_class = "NON_ASIA_SUPPORT_NO_LATAM"
            elif asia_only:
                evidence_class = "ASIA_ONLY_RESOLVED_SUPPORT"
            else:
                evidence_class = "GEOGRAPHY_INSUFFICIENT_OR_UNRESOLVED"
            n_support = len(support_pmids)
            if unresolved == 0:
                lineage = "ALL_SUPPORT_PUBLICATIONS_RESOLVED"
            elif unresolved == n_support:
                lineage = "ALL_SUPPORT_PUBLICATIONS_UNRESOLVED"
            else:
                lineage = "PARTIALLY_UNRESOLVED"
            rows_out.append({
                "ANALYSIS_SET": analysis_set,
                "canonical_miRNA": mirna,
                "RANK_DEFINITIVE": score["RANK"],
                "MIRIPS_TOTAL_DEFINITIVE": score["MIRIPS_TOTAL"],
                "TIER_DEFINITIVE": score["TIER"],
                "PUBLICATION_ADJUSTED_MIRIPS": pub["PUBLICATION_ADJUSTED_MIRIPS"],
                "PUBLICATION_ADJUSTED_RANK": pub["PUBLICATION_ADJUSTED_RANK"],
                "K_SUPPORT_PUBLICATIONS": pub["K_SUPPORT_PUBLICATIONS"],
                "N_SUPPORT_PUBLICATIONS": n_support,
                "SUPPORT_PMIDS": "; ".join(support_pmids),
                "N_SUPPORT_COUNTRY_CONFIGS": len(resolved_countries),
                "N_SUPPORT_CONTINENTS": len(resolved_continents),
                "SUPPORT_COUNTRIES": "; ".join(resolved_countries),
                "SUPPORT_CONTINENTS": "; ".join(resolved_continents),
                "N_UNRESOLVED_SUPPORT_PUBLICATIONS": unresolved,
                "UNRESOLVED_SUPPORT_PUBLICATIONS": "; ".join(unresolved_ids),
                "MODAL_COUNTRY": modal_country,
                "MODAL_COUNTRY_SHARE": modal_country_share,
                "MODAL_CONTINENT": modal_continent,
                "MODAL_CONTINENT_SHARE": modal_continent_share,
                "ASIA_ONLY_SUPPORT": "YES" if asia_only else "NO",
                "GEOGRAPHIC_ROBUSTNESS_CLASS": "INCOMPLETE_GEOGRAPHY" if unresolved else _geographic_class(n_support, len(resolved_countries), len(resolved_continents), asia_share, asia_only),
                "HAS_MEXICO_SUPPORT": "YES" if mexico else "NO",
                "N_MEXICO_SUPPORT_PUBLICATIONS": len(mexico),
                "MEXICO_SUPPORT_PMIDS": "; ".join(mexico),
                "HAS_LATAM_SUPPORT": "YES" if latam else "NO",
                "N_LATAM_SUPPORT_PUBLICATIONS": len(latam),
                "LATAM_SUPPORT_PMIDS": "; ".join(latam),
                "LATAM_SUPPORT_COUNTRIES": "; ".join(latam_countries),
                "HAS_NON_ASIA_SUPPORT": "YES" if non_asia else "NO",
                "N_NON_ASIA_SUPPORT_PUBLICATIONS": len(non_asia),
                "NON_ASIA_SUPPORT_PMIDS": "; ".join(item[0] for item in non_asia),
                "NON_ASIA_SUPPORT_COUNTRIES": "; ".join(non_asia_countries),
                "N_NON_ASIA_CONTINENTS": len(non_asia_continents),
                "MEXICO_LATAM_EVIDENCE_CLASS": evidence_class,
                "SUPPORT_PUBLICATION_GEOGRAPHY": "; ".join(f"{pmid}={country}|{continent}" for pmid, country, continent in geography),
                "GEOGRAPHY_LINEAGE_STATUS": lineage,
            })
        result[analysis_set] = rows_out
    return result


def _historical_rows(path: Path) -> dict[str, dict[str, str]]:
    rows = read_csv(path) if path.suffix.lower() == ".csv" else read_sheet_records(path, "ALL_193")
    return {clean(row.get("canonical_miRNA")): row for row in rows}


def build_changelog(
    geography: dict[str, list[dict[str, object]]], historical: dict[str, dict[str, str]]
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        for current in geography[analysis_set]:
            mirna = clean(current["canonical_miRNA"])
            old = historical.get(mirna)
            definitive_pmids = split_semicolon(current["SUPPORT_PMIDS"])
            historical_pmids = split_semicolon(old.get("SUPPORT_PMIDS")) if old else []
            added = sorted(set(definitive_pmids) - set(historical_pmids), key=_pmid_key)
            removed = sorted(set(historical_pmids) - set(definitive_pmids), key=_pmid_key)
            old_class = clean(old.get("GEOGRAPHIC_ROBUSTNESS_CLASS")) if old else ""
            new_class = clean(current["GEOGRAPHIC_ROBUSTNESS_CLASS"])
            if not old:
                transition = f"NEW->{new_class}"
                summary = "NEW_DEFINITIVE_MIRNA_NO_HISTORICAL_GEOGRAPHY_ROW"
            else:
                transition = f"{old_class}->{new_class}"
                parts: list[str] = []
                if added:
                    parts.append("support PMIDs added: " + "; ".join(added))
                if removed:
                    parts.append("support PMIDs removed: " + "; ".join(removed))
                if old_class != new_class:
                    parts.append(f"class {old_class}->{new_class}")
                summary = "; ".join(parts) if parts else "historical geography class and support PMID set unchanged"
            rows.append({
                "ANALYSIS_SET": analysis_set,
                "canonical_miRNA": mirna,
                "HISTORICAL_REFERENCE_STATUS": "HISTORICAL_ROW_AVAILABLE" if old else "NEW_DEFINITIVE_MIRNA",
                "HISTORICAL_SUPPORT_PMIDS": clean(old.get("SUPPORT_PMIDS")) if old else "",
                "DEFINITIVE_SUPPORT_PMIDS": current["SUPPORT_PMIDS"],
                "ADDED_SUPPORT_PMIDS": "; ".join(added),
                "REMOVED_SUPPORT_PMIDS": "; ".join(removed),
                "HISTORICAL_SUPPORT_COUNTRIES": clean(old.get("SUPPORT_COUNTRIES")) if old else "",
                "DEFINITIVE_SUPPORT_COUNTRIES": current["SUPPORT_COUNTRIES"],
                "HISTORICAL_GEOGRAPHIC_ROBUSTNESS_CLASS": old_class,
                "DEFINITIVE_GEOGRAPHIC_ROBUSTNESS_CLASS": new_class,
                "GEOGRAPHIC_CLASS_TRANSITION": transition,
                "HAS_MEXICO_SUPPORT": current["HAS_MEXICO_SUPPORT"],
                "HAS_LATAM_SUPPORT": current["HAS_LATAM_SUPPORT"],
                "HAS_NON_ASIA_SUPPORT": current["HAS_NON_ASIA_SUPPORT"],
                "MEXICO_LATAM_EVIDENCE_CLASS": current["MEXICO_LATAM_EVIDENCE_CLASS"],
                "MIRIPS_DEFINITIVE_PRESERVATION": "UNCHANGED",
                "PUBLICATION_SENSITIVITY_PRESERVATION": "UNCHANGED",
                "MAIN_HC_GEOGRAPHY_STATUS": "PASS_EXPECTED",
                "CHANGE_SUMMARY": summary,
            })
    return rows


def run(
    trace_path: Path,
    main_score_path: Path,
    hc_score_path: Path,
    main_publication_path: Path,
    hc_publication_path: Path,
    historical_workbook_path: Path,
    output_dir: Path,
) -> dict[str, Path]:
    geography = calculate(
        read_csv(trace_path),
        {"MAIN": read_csv(main_score_path), "HIGH_CONFIDENCE": read_csv(hc_score_path)},
        {"MAIN": read_csv(main_publication_path), "HIGH_CONFIDENCE": read_csv(hc_publication_path)},
    )
    paths: dict[str, Path] = {}
    for analysis_set, filename in [
        ("MAIN", "MIRIPS_GEOGRAPHIC_ROBUSTNESS_MAIN_EXTENDED146_DEFINITIVE_v1.csv"),
        ("HIGH_CONFIDENCE", "MIRIPS_GEOGRAPHIC_ROBUSTNESS_HIGH_CONFIDENCE_EXTENDED146_DEFINITIVE_v1.csv"),
    ]:
        path = output_dir / filename
        write_csv(path, geography[analysis_set], OUTPUT_FIELDS)
        paths[analysis_set] = path
    mexico: list[dict[str, object]] = []
    for analysis_set in ["MAIN", "HIGH_CONFIDENCE"]:
        for row in geography[analysis_set]:
            mexico.append({**row, "MAIN_HC_GEOGRAPHY_STATUS": "PASS_EXPECTED"})
    mexico_path = output_dir / "MIRIPS_MEXICO_LATAM_APPLICABILITY_EXTENDED146_DEFINITIVE_v1.csv"
    write_csv(mexico_path, mexico, MEXICO_FIELDS)
    paths["MEXICO"] = mexico_path
    changelog_path = output_dir / "MIRIPS_GEOGRAPHIC_MEXICO_EXTENDED146_DEFINITIVE_CHANGELOG_v1.csv"
    write_csv(changelog_path, build_changelog(geography, _historical_rows(historical_workbook_path)), CHANGELOG_FIELDS)
    paths["CHANGELOG"] = changelog_path
    return paths
