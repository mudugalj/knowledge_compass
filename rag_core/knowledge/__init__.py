"""MAS610 knowledge layer: taxonomy, ontology, semantic layer and facts graph for explaining a report cell.

    find_cell(form, row, column, table)      which box?                 (taxonomy.parquet)
    get_definition(cell_id)                  what does it mean?         (data/mas610_kl/ontology.yaml)
    get_cell_value(cell_id, report_date)     how is it calculated?      (data/mas610_kl/metrics.yaml + DuckDB)
    get_lineage(cell_id, report_date)        which facts make it up?    (nodes and edges in DuckDB)

Deterministic throughout: DuckDB and files, no model. See docs/MAS610_KNOWLEDGE_LAYER.md.
"""

from .common import (DataQualityError, FxRateMissing, KnowledgeError, MetricNotCertified, NotMapped)
from .graph import build_graph, get_lineage, write_graph
from .ontology import get_definition
from .semantic import get_cell_value, verify
from .taxonomy import find_cell

__all__ = ["DataQualityError", "FxRateMissing", "KnowledgeError", "MetricNotCertified", "NotMapped", "build_graph",
           "find_cell", "get_cell_value", "get_definition", "get_lineage", "verify", "write_graph"]
