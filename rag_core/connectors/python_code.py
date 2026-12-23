"""Offline Python source reader. Parse text into symbols without importing or executing it."""

import ast
from pathlib import Path
import tokenize


class PythonConnector:
    name = "python_code"

    def read_pages(self, path: Path):
        with tokenize.open(path) as stream:
            text = stream.read()
        try:
            tree = ast.parse(text, filename=path.name)
        except SyntaxError as exc:
            raise ValueError(f"Cannot parse {path.name} at line {exc.lineno}.") from exc
        lines = text.splitlines()
        records = []
        symbols = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)

        def calls(node):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, symbols):
                    continue
                if isinstance(child, ast.Call) and isinstance(child.func, (ast.Attribute, ast.Name)):
                    yield ast.unparse(child.func)
                yield from calls(child)

        def walk(node, parents):
            for item in ast.iter_child_nodes(node):
                if not isinstance(item, symbols):
                    walk(item, parents)
                    continue
                name = ".".join([*parents, item.name])
                first = min([item.lineno] + [dec.lineno for dec in item.decorator_list])
                last = item.end_lineno
                # Index a class header and docstring separately from individual methods.
                if isinstance(item, ast.ClassDef) and item.body:
                    first_method = next((n for n in item.body if isinstance(n, symbols)), None)
                    if first_method:
                        last = min([first_method.lineno] + [dec.lineno for dec in first_method.decorator_list]) - 1
                last = max(first, last)
                span = f"{first}-{last}"
                records.append({"page": len(records) + 1, "source_type": self.name,
                    "location": f"symbol={name};lines={span}", "text": "\n".join(lines[first - 1:last]),
                    "heading_path": [*parents, item.name],
                    "fields": {"language": "Python", "kind": type(item).__name__,
                               "qualified_name": name, "line_range": span, "calls": sorted(set(calls(item)))}})
                walk(item, [*parents, item.name])

        walk(tree, [])
        if not records and text.strip():
            records.append({"page": 1, "source_type": self.name, "text": text,
                            "location": f"lines=1-{len(lines)}", "fields": {"language": "Python", "calls": sorted(set(calls(tree)))}})
        return records
