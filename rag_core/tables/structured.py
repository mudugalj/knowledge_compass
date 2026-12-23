"""Read data records for SQL import. File values never become retrieval chunks."""

from collections import Counter
from functools import lru_cache
import json
from pathlib import Path


def _flatten(obj, prefix=""):
    """Keep nested object keys distinct. Lists inside a record stay in one cell."""
    if isinstance(obj, dict) and obj:
        for key, value in obj.items():
            yield from _flatten(value, f"{prefix}.{key}" if prefix else key)
    else:
        if isinstance(obj, (dict, list)):
            obj = json.dumps(obj, ensure_ascii=False, default=str)
        yield prefix or "value", obj


def _unique(pairs):
    row = {}
    for k, v in pairs:
        if k in row:
            raise ValueError(f"Repeated field {k}. Give every column a unique name.")
        row[k] = v
    return row


def _json_records(path):
    """Stream top-level arrays, a single object, or newline-delimited objects."""
    import ijson
    with path.open("rb") as f:
        if f.read(3) != b"\xef\xbb\xbf":
            f.seek(0)
        start = f.tell()
        lines = path.suffix.lower() in {".ndjson", ".jsonl"}
        kind = next(ijson.parse(f, multiple_values=lines), ("", "", None))[1]
        f.seek(start)
        if kind not in {"start_map", "start_array"}:
            raise ValueError("Use a JSON array of records, an object or JSON Lines.")
        prefix = "item" if kind == "start_array" else ""
        # A common export is {"records": [...]} with a single array property.
        if not lines and kind == "start_map":
            keys = 0
            array = None
            for key, event, value in ijson.parse(f):
                if key == "" and event == "map_key":
                    keys += 1
                    if keys > 1:
                        break
                if event == "start_array" and key and "." not in key:
                    array = key
            if keys == 1 and array:
                prefix = array + ".item"
            f.seek(start)
        for i, obj in enumerate(ijson.items(f, prefix, multiple_values=lines)):
            location = f"$[{i}]" if prefix == "item" else f"$.{prefix[:-5]}[{i}]" if prefix else f"record {i+1}"
            yield _unique([("json_path", location), *_flatten(obj)])


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _xml_records(path):
    """XSD is a schema inventory. A flat repeated XML record becomes one data row."""
    from defusedxml.ElementTree import iterparse
    stack, paths, counts = [], [], []
    schema = path.suffix.lower() == ".xsd"
    for event, node in iterparse(path, events=("start", "end"), forbid_dtd=True):
        tag = _local(node.tag)
        if event == "start":
            if stack:
                counts[-1][tag] += 1
            number = counts[-1][tag] if counts else 1
            paths.append(f"{tag}[{number}]")
            counts.append(Counter())
            stack.append(node)
            continue
        parent = stack[-2] if len(stack) > 1 else None
        fields = [(_local(key), val) for key, val in node.attrib.items()]
        text = (node.text or "").strip()
        location = "/" + "/".join(paths)
        # Keep scalar children until their parent record is complete. Complex XML and
        # schemas retain node identity, attributes, parent paths and namespace URIs.
        scalar = not schema and not counts[-1] and not fields
        retain = scalar and len(stack) > 2 and counts[-2][tag] == 1
        if not retain:
            cells = [("xml_path", location), ("element", tag),
                     ("namespace", node.tag[1:].partition("}")[0] if node.tag.startswith("{") else "")]
            if text:
                cells.append(("text_value", text))
            if schema:
                cells.append(("parent_name", next((p.get("name") for p in reversed(stack[:-1]) if p.get("name")), "")))
                cells.extend(fields)
            else:
                cells.extend(fields)
                cells.extend((_local(child.tag), (child.text or "").strip()) for child in node)
            if schema or fields or text or len(node) or not counts[-1]:
                yield _unique(cells)
            if parent is not None:
                parent.remove(node)
            node.clear()
        stack.pop()
        counts.pop()
        paths.pop()


def _records(path):
    try:
        if path.suffix.lower() in {".xml", ".xsd"}:
            yield from _xml_records(path)
        else:
            yield from _json_records(path)
    except (ImportError, OSError):
        raise
    except Exception as exc:
        raise ValueError(f"Cannot parse {path.name}. Clean up the file and re-upload it. {str(exc)[:160]}") from exc


@lru_cache(maxsize=64)
def _columns(path, identity):
    names = {}
    for row in _records(path):
        names.update(dict.fromkeys(row))
        if len(names) > 1024:
            raise ValueError("Too many fields. Split the file into consistent record types and re-upload it.")
    if not names:
        raise ValueError("No data records found. Clean up the file and re-upload it.")
    return tuple(names)


def structured_rows(path: Path):
    """Two passes give all rows the same columns, even when later keys are optional."""
    stat = path.stat()
    columns = _columns(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    yield columns
    for row in _records(path):
        yield tuple(row.get(k) for k in columns)
