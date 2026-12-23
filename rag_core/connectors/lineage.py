"""Static Java and Scala symbols and direct call sites. No repository code is executed."""

from tree_sitter import Language, Parser

DEFINITIONS = {"class_declaration", "interface_declaration", "method_declaration",
               "constructor_declaration", "object_definition", "class_definition",
               "trait_definition", "function_definition", "enum_declaration"}


def _calls(node):
    for child in node.named_children:
        if child.type in DEFINITIONS:
            continue
        if child.type in {"method_invocation", "call_expression"}:
            target = child.child_by_field_name("name") or child.child_by_field_name("function")
            if target:
                obj = child.child_by_field_name("object")
                prefix = obj.text.decode() + "." if obj else ""
                yield prefix + target.text.decode()
        yield from _calls(child)


class JavaConnector:
    name = "java_code"

    def read_pages(self, path):
        if self.name == "java_code":
            import tree_sitter_java as grammar
            language = "Java"
        else:
            import tree_sitter_scala as grammar
            language = "Scala"
        tree = Parser(Language(grammar.language())).parse(path.read_bytes())
        if tree.root_node.has_error:
            raise ValueError(f"Invalid {language} syntax in {path.name}. Clean up and re-upload the file.")
        rows = []

        def walk(node, parents):
            name = node.child_by_field_name("name")
            if node.type in DEFINITIONS and name:
                parents = [*parents, name.text.decode()]
                qualified = ".".join(parents)
                span = f"{node.start_point.row + 1}-{node.end_point.row + 1}"
                text = node.text.decode()
                if "method" not in node.type and "function" not in node.type and "constructor" not in node.type:
                    text = text.split("{", 1)[0]
                rows.append({"page": len(rows) + 1, "source_type": self.name, "text": text,
                             "location": f"symbol={qualified};lines={span}", "heading_path": parents,
                             "fields": {"language": language, "kind": node.type, "qualified_name": qualified,
                                        "line_range": span, "calls": sorted(set(_calls(node)))}})
            for child in node.named_children:
                walk(child, parents)

        walk(tree.root_node, [])
        return rows


class ScalaConnector(JavaConnector):
    name = "scala_code"
