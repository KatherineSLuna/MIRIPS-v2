from __future__ import annotations

import csv
import hashlib
import re
from decimal import Decimal
from pathlib import Path
from typing import Iterable, Mapping, Sequence


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def fieldnames(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle).fieldnames or [])


def write_csv(path: Path, rows: Sequence[Mapping[str, object]], fields: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def clean(value: object) -> str:
    return " ".join(("" if value is None else str(value)).split())


def yes(value: object) -> bool:
    return clean(value).upper() == "YES"


def split_semicolon(value: object) -> list[str]:
    return [clean(part) for part in str(value or "").split(";") if clean(part)]


def unique_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def natural_key(value: str) -> tuple[object, ...]:
    return tuple(int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", value))


def competition_ranks(values: Sequence[int]) -> list[int]:
    ranks: list[int] = []
    previous: int | None = None
    current_rank = 0
    for index, value in enumerate(values, start=1):
        if previous is None or value != previous:
            current_rank = index
        ranks.append(current_rank)
        previous = value
    return ranks


def decimal_text(value: Decimal | None) -> str:
    if value is None:
        return "NA"
    if value == value.to_integral():
        return str(value.quantize(Decimal("1")))
    return format(value.normalize(), "f")


def fixed_decimal(value: Decimal, places: int = 4) -> str:
    quant = Decimal("1").scaleb(-places)
    rounded = value.quantize(quant)
    return decimal_text(rounded)


def as_int(value: object, default: int = 0) -> int:
    text = clean(value)
    if not text or text.upper() == "NA":
        return default
    return int(Decimal(text))


def as_decimal(value: object) -> Decimal | None:
    text = clean(value)
    if not text or text.upper() == "NA":
        return None
    return Decimal(text)
