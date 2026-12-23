"""PDF connector that adds rendered images for the retrieved source pages."""

from pathlib import Path

import pymupdf as fitz

from .pdf_text import PDFConnector as TextPDFConnector


class PDFConnector(TextPDFConnector):
    name = "pdf_images"

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        rendered: list[tuple[int, bytes]] = []
        with fitz.open(path) as document:
            for number in page_numbers:
                page = document.load_page(number - 1)
                pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
                rendered.append((number, pixmap.tobytes("png")))
        return rendered
