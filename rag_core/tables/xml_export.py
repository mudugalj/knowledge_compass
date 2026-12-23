"""Flatten an XSD or a sample XML into plain rows so each can become an Excel sheet.

Pure functions: parse, return lists of dicts, write a workbook. Nothing here touches the app,
the database or the source folder. Rows are text only, matching how the table importer stores cells.
"""

import re
from pathlib import Path

from defusedxml import ElementTree
from openpyxl import Workbook

XS = "{http://www.w3.org/2001/XMLSchema}"
GROUPS = ("sequence", "all", "choice")
FACETS = ("pattern", "maxLength", "minLength", "totalDigits", "fractionDigits", "length")
KEY_LABEL = re.compile(r"Key '(?P<key>.*?)' = Label '(?P<label>.*)'$", re.S)


def _doc(node):
    text = node.findtext(f"{XS}annotation/{XS}documentation")
    return " ".join(text.split()) if text else ""


def _children(element):
    """Direct child elements of an xs:element, whatever grouping (sequence, all, choice) wraps them."""
    complex_type = element.find(f"{XS}complexType")
    if complex_type is None:
        return []
    return [child for group in GROUPS for holder in complex_type.findall(f"{XS}{group}")
            for child in holder.findall(f"{XS}element")]


def _extension_base(element):
    extension = element.find(f"{XS}complexType/{XS}complexContent/{XS}extension")
    return extension.get("base", "") if extension is not None else ""


def type_rows(root):
    """One row per named type, plus one row per enumeration value."""
    types, enums = [], []
    for item in root.findall(f"{XS}complexType") + root.findall(f"{XS}simpleType"):
        name = item.get("name")
        restriction = item.find(f".//{XS}restriction")
        row = {"type": name, "base": restriction.get("base", "") if restriction is not None else "",
               "enumeration_count": 0, **dict.fromkeys(FACETS, "")}
        if restriction is not None:
            for facet in FACETS:
                found = restriction.find(f"{XS}{facet}")
                if found is not None:
                    row[facet] = found.get("value", "")
            for value in restriction.findall(f"{XS}enumeration"):
                documentation = _doc(value)
                match = KEY_LABEL.match(documentation)
                enums.append({"type": name, "value": value.get("value", ""),
                              "label": match["label"] if match else "", "documentation": documentation})
                row["enumeration_count"] += 1
        types.append(row)
    return types, enums


def element_rows(root):
    """Every element in the schema tree with its full path, so a cell can be traced to a type."""
    rows = []

    def walk(element, parent_path, depth):
        name = element.get("name", "")
        path = f"{parent_path}/{name}" if parent_path else name
        kids = _children(element)
        rows.append({"xml_path": path, "element": name, "depth": depth, "min_occurs": element.get("minOccurs", ""),
                     "max_occurs": element.get("maxOccurs", ""), "type": _extension_base(element) or element.get("type", ""),
                     "child_count": len(kids), "documentation": _doc(element)})
        for kid in kids:
            walk(kid, path, depth + 1)

    for top in root.findall(f"{XS}element"):
        walk(top, "", 0)
    return rows


def schema_sheets(path):
    root = ElementTree.parse(path).getroot()
    types, enums = type_rows(root)
    return {"elements": element_rows(root), "types": types, "enumerations": enums}


def sample_rows(path):
    """Leaf values of a sample XML: one row per element that carries a <value>."""
    rows = []

    def walk(node, parent_path):
        path = f"{parent_path}/{node.tag}" if parent_path else node.tag
        value = node.find("value")
        if value is not None:
            rows.append({"row": len(rows) + 1, "xml_path": path, "element": node.tag,
                         "group_path": parent_path, "value": (value.text or "").strip()})
            return
        for child in node:
            walk(child, path)

    walk(ElementTree.parse(path).getroot(), "")
    return rows


def write_workbook(path, sheets):
    """Write {sheet name: rows}. Empty sheets keep a header row so the importer still sees them."""
    workbook = Workbook(write_only=True)
    for name, rows in sheets.items():
        sheet = workbook.create_sheet(name[:31])
        columns = list(rows[0]) if rows else ["empty"]
        sheet.append(columns)
        for row in rows:
            sheet.append([str(row[c]) for c in columns])
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path
