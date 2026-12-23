"""Read each Excel worksheet as a bounded, citable table text block."""

from pathlib import Path


class ExcelConnector:
    name = "excel"

    def read_pages(self, path: Path) -> list[dict]:
        try:
            import openpyxl
        except ImportError as exc:
            raise RuntimeError("Excel support requires openpyxl (pip install openpyxl).") from exc
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        output = []
        try:
            for sheet_no, sheet in enumerate(book.worksheets, start=1):
                rows = sheet.iter_rows(values_only=True)
                headers = next(rows, ())
                names = [str(value or f"column_{i+1}") for i, value in enumerate(headers)]
                lines = [" | ".join(names)]
                for row_no, row in enumerate(rows, start=2):
                    values = [f"{name}: {value}" for name, value in zip(names, row) if value is not None]
                    if values:
                        lines.append(f"row {row_no}: " + "; ".join(values))
                output.append({"page": sheet_no, "text": f"Sheet: {sheet.title}\n" + "\n".join(lines),
                               "location": f"sheet={sheet.title}", "source_type": "excel",
                               "fields": {"worksheet": sheet.title,
                                          "last_column": openpyxl.utils.get_column_letter(max(1, len(headers))) }})
        finally:
            book.close()
        return output

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        return []
