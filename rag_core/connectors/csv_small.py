"""Read a small CSV as column-labelled records for semantic retrieval."""

from pathlib import Path


class CSVConnector:
    name = "csv_small"

    def read_pages(self, path: Path) -> list[dict]:
        try:
            import pandas as pd
        except ImportError as exc:
            raise RuntimeError("CSV support requires pandas (pip install pandas).") from exc
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        output = []
        for row_no, row in enumerate(frame.to_dict(orient="records"), start=2):
            text = "; ".join(f"{key}: {value}" for key, value in row.items() if value is not None and str(value) != "")
            if text:
                output.append({"page": row_no, "text": text, "location": f"row={row_no}",
                               "source_type": "csv", "columns": list(frame.columns)})
        return output

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        return []
