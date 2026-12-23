"""Read visible PowerPoint text, with one citable unit per slide. Never run macros."""

from pathlib import PurePosixPath
from struct import unpack_from
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring


def _modern(path):
    with ZipFile(path) as archive:
        manifest = fromstring(archive.read("ppt/presentation.xml"))
        rels = fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        targets = {item.get("Id"): item.get("Target") for item in rels if item.get("TargetMode") != "External"}
        for slide in manifest.findall(".//{*}sldIdLst/{*}sldId"):
            rid = next(v for k, v in slide.attrib.items() if k.endswith("}id"))
            target = targets[rid]
            name = target.lstrip("/") if target.startswith("/") else str(PurePosixPath("ppt") / target)
            root = fromstring(archive.read(name))
            yield "\n".join("".join(node.text or "" for node in p.findall(".//{*}t"))
                            for p in root.findall(".//{*}p")).strip()


def _legacy(path):
    """Read text atoms from the slide list in a legacy binary PowerPoint document."""
    import olefile
    with olefile.OleFileIO(str(path)) as deck:
        data = deck.openstream("PowerPoint Document").read()

    def records(start, stop):
        while start + 8 <= stop:
            version, kind, count = unpack_from("<HHI", data, start)
            start += 8
            if start + count > stop:
                raise ValueError("Invalid PowerPoint record.")
            yield version, kind, start, start + count
            start += count

    # A normal slide list has instance zero. Exclude master and notes lists.
    lists = [(a, b) for _, typ, s, e in records(0, len(data)) if typ == 1000
             for ver, t, a, b in records(s, e) if t == 4080 and ver >> 4 == 0]
    if not lists:
        raise ValueError("No readable slide list. Save as PPTX and re-upload.")
    lines = None
    for _, kind, a, b in records(*lists[-1]):
        if kind == 1011:
            if lines is not None:
                yield "\n".join(lines)
            lines = []
        if lines is not None and kind in (4000, 4008):
            lines.append(data[a:b].decode("utf-16-le" if kind == 4000 else "cp1252").replace("\r", "\n"))
    if lines is not None:
        yield "\n".join(lines)


class PowerPointConnector:
    name = "powerpoint"

    def read_pages(self, path):
        reader = _legacy if path.suffix.lower() == ".ppt" else _modern
        try:
            slides = [{"page": n, "source_type": self.name, "location": f"slide={n}",
                       "text": text, "fields": {"slide": str(n)}, "heading_path": [text.splitlines()[0][:100]]}
                      for n, text in enumerate(reader(path), 1) if text.strip()]
        except Exception as exc:
            raise ValueError(f"Cannot parse {path.name}. Save a clean PPTX and re-upload it.") from exc
        if not slides:
            raise ValueError(f"{path.name} has no readable slide text. Save as a text-based PPTX and re-upload it.")
        return slides
