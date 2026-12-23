"""Read XML and XSD as element-labelled, location-aware text records."""

from pathlib import Path
import xml.etree.ElementTree as ET


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class XMLConnector:
    name = "xml"

    def read_pages(self, path: Path) -> list[dict]:
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as exc:
            raise ValueError(f"Could not parse XML file {path}: {exc}") from exc
        output = []
        def walk(element, parent_path, native):
            path_bits = [*parent_path, _local(element.tag)]
            value = " ".join((element.text or "").split())
            attributes = "; ".join(f"{_local(key)}={raw}" for key, raw in element.attrib.items())
            if value or attributes:
                number = len(output) + 1
                element_path = "/".join(path_bits)
                content = "; ".join(part for part in (attributes, value) if part)
                output.append({"page": number, "text": f"XML element {element_path}: {content}",
                               "location": f"element={element_path};record={number}", "source_type": "xml", "fields": {"native_path": native}})
            from collections import Counter
            positions = Counter()
            for child in element:
                positions[child.tag] += 1
                walk(child, path_bits, f"{native}/{child.tag}[{positions[child.tag]}]")
        walk(root, [], f"/{root.tag}[1]")
        if not output:
            output.append({"page": 1, "text": f"XML root element: {_local(root.tag)}",
                           "location": f"root={_local(root.tag)}", "source_type": "xml"})
        return output

    def render_pages(self, path: Path, page_numbers: list[int]) -> list[tuple[int, bytes]]:
        return []
