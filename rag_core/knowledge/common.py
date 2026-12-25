"""Paths, file loading and the errors shared by the knowledge layer. No model is used anywhere in this package."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re

import duckdb
import yaml

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "data" / "mas610" / "reference"
TAXONOMY = REFERENCE / "taxonomy.parquet"
FORMULAS = REFERENCE / "template_formulas.parquet"
OVERVIEW = REFERENCE / "report_overview.parquet"
KL = ROOT / "data" / "mas610_kl"
ONTOLOGY = KL / "ontology.yaml"
METRICS = KL / "metrics.yaml"
SYNTHETIC = KL / "synthetic"
FACTS = KL / "facts.duckdb"

CELL = r"[A-Z]{1,3}[0-9]{1,5}"
ADDRESS = re.compile(rf"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*)\s*(?:!|\s|\.|:)\s*({CELL})\b", re.I)


class KnowledgeError(ValueError):
    """A question the knowledge layer cannot answer as asked; the message says why, for a person."""


class NotMapped(KnowledgeError):
    """The cell has no filter mapping (a [TODO] in metrics.yaml or a form not yet covered)."""


class MetricNotCertified(KnowledgeError):
    """A draft or reviewed metric was asked to produce a figure from real (not synthetic) data."""


class DataQualityError(KnowledgeError):
    """Bank data that would make a figure silently wrong, such as a deposit with no customer record."""


class FxRateMissing(DataQualityError):
    """A deposit has no FX rate for its currency and report date. Never dropped silently."""


def read_yaml(path: Path) -> dict:
    """Parsed YAML, re-read when the file changes. Treat the result as read-only."""
    path = Path(path)
    return _yaml(str(path.resolve()), path.stat().st_mtime_ns)


@lru_cache(maxsize=32)
def _yaml(path: str, stamp: int) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def _rows(sql: str, *params) -> list[dict]:
    cursor = duckdb.connect().execute(sql, list(params))
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


@lru_cache(maxsize=4)
def taxonomy_rows(path: str = str(TAXONOMY)) -> tuple[dict, ...]:
    return tuple(_rows("SELECT * FROM read_parquet(?)", path))


@lru_cache(maxsize=4)
def taxonomy_index(path: str = str(TAXONOMY)) -> dict:
    return {(r["report"].upper(), str(r["cell"]).upper()): r for r in taxonomy_rows(path)}


@lru_cache(maxsize=4)
def formula_rows(path: str = str(FORMULAS)) -> tuple[dict, ...]:
    return tuple(_rows("SELECT * FROM read_parquet(?)", path))


@lru_cache(maxsize=4)
def overview_rows(path: str = str(OVERVIEW)) -> tuple[dict, ...]:
    return tuple(_rows("SELECT * FROM read_parquet(?)", path))


def cell_id(report: str, cell: str) -> str:
    return f"{report}!{cell.upper()}"


def split_cell_id(text: str) -> tuple[str, str] | None:
    """'B2_2_I!J9', 'B2_2_I J9' or 'b2_2_i.j9' -> ('B2_2_I', 'J9'). Aliases from metrics.yaml are resolved too."""
    text = str(text or "").strip()
    aliases = {k.casefold(): v for m in read_yaml(METRICS).get("cell_maps", {}).values()
               for k, v in (m.get("aliases") or {}).items()}
    text = aliases.get(text.casefold(), text)
    # Only a real report code counts: "in B2 Annex 2" must not read as report IN, cell B2.
    known = {str(row.get("report", "")).upper() for row in overview_rows()}
    for match in ADDRESS.finditer(text):
        if not known or match[1].upper() in known:
            return match[1].upper(), match[2].upper()
    return None


def relative(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except ValueError:
        return str(path)
