"""PDF connector that extracts text and keeps one-based page provenance."""

from pathlib import Path

from pypdf import PdfReader


class PDFConnector:
    name = "pdf_text"

    def read_pages(self, path: Path) -> list[dict]:
        reader = PdfReader(str(path), strict=False)
        return [
            {"page": page_no, "text": page.extract_text() or ""}
            for page_no, page in enumerate(reader.pages, start=1)
        ]

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        return []
