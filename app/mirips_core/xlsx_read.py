from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path


MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _column_number(reference: str) -> int:
    letters = re.match(r"[A-Z]+", reference)
    value = 0
    for character in letters.group(0) if letters else "":
        value = value * 26 + ord(character) - 64
    return value


def read_sheet(path: Path, sheet_name: str) -> list[list[str]]:
    """Read cached XLSX cell values without evaluating spreadsheet formulas."""
    ns = {"m": MAIN_NS, "r": REL_NS}
    with zipfile.ZipFile(path) as archive:
        shared_path = "xl/sharedStrings.xml"
        shared: list[str] = []
        if shared_path in archive.namelist():
            root = ET.fromstring(archive.read(shared_path))
            shared = [
                "".join(node.text or "" for node in item.iter(f"{{{MAIN_NS}}}t"))
                for item in root.findall("m:si", ns)
            ]
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {item.attrib["Id"]: item.attrib["Target"] for item in relationships}
        target = ""
        for sheet in workbook.find("m:sheets", ns) or []:
            if sheet.attrib.get("name") == sheet_name:
                target = targets[sheet.attrib[f"{{{REL_NS}}}id"]].lstrip("/")
                break
        if not target:
            raise KeyError(f"Sheet not found: {sheet_name}")
        if not target.startswith("xl/"):
            target = "xl/" + target
        root = ET.fromstring(archive.read(target))
        result: list[list[str]] = []
        for xml_row in root.findall(".//m:sheetData/m:row", ns):
            values: dict[int, str] = {}
            for cell in xml_row.findall("m:c", ns):
                value_node = cell.find("m:v", ns)
                value = "" if value_node is None else (value_node.text or "")
                if cell.attrib.get("t") == "s" and value:
                    value = shared[int(value)]
                elif cell.attrib.get("t") == "inlineStr":
                    value = "".join(node.text or "" for node in cell.iter(f"{{{MAIN_NS}}}t"))
                values[_column_number(cell.attrib.get("r", "A1"))] = value
            width = max(values, default=0)
            result.append([values.get(index, "") for index in range(1, width + 1)])
        return result


def read_sheet_records(path: Path, sheet_name: str, header_row: int = 1) -> list[dict[str, str]]:
    rows = read_sheet(path, sheet_name)
    if len(rows) < header_row:
        return []
    header = rows[header_row - 1]
    records: list[dict[str, str]] = []
    for row in rows[header_row:]:
        padded = row + [""] * (len(header) - len(row))
        if any(padded):
            records.append({key: padded[index] for index, key in enumerate(header) if key})
    return records
