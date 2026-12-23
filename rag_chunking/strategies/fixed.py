"""CH0: the existing page-local fixed-character + overlap baseline."""

from .common import chunk_record, fixed_windows


def chunk_page(text: str, page_no: int, chunk_chars: int, overlap_chars: int) -> list[dict]:
    return [chunk_record(page_no, i, part) for i, part in enumerate(
        fixed_windows(text, chunk_chars, overlap_chars), start=1
    )]
