"""V20.7 regression tests. All writes and input data stay in a temporary directory."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from rag_core.collection import discover_sources, RAGCollection
from rag_core.connectors.capabilities import detect, file_size
from rag_core.connectors import get_connector
from rag_core.datasets import Dataset, resolve_sources, saved_datasets
from rag_core.tables.storage import load_table, remember
from rag_core.tables.query import query_table
from rag_core.tables.plans import TableQuery
from rag_core.tables.bulk import load_batch, table_bindings


class Routes(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.folder = self.root / "inputs"
        self.folder.mkdir()
        self.enterContext(patch.dict(os.environ, {"RAG_INDEX_DIR": str(self.root / "cache"),
            "RAG_SOURCE_ROOTS": str(self.folder), "RAG_ENV_FILE": str(self.root / "no-env")}))
        self.embed = self.enterContext(patch("rag_core.embeddings.ollama_embedder.OllamaEmbedder.embed",
                                             side_effect=AssertionError("Unexpected embedding")))

    def source(self, name, text):
        path = self.folder / name
        path.write_text(text)
        return path

    def group(self, sources):
        return RAGCollection(sources, "fixed+metadata", "test", "test", cache_dir=self.root / "cache")

    def test_xml_and_json_into_both_databases(self):
        xml = self.source("loans.xml", '<loans><loan id="001"><amount>11</amount></loan>'
                          '<loan id="002"><amount>31</amount></loan></loans>')
        doc = self.source("cash.json", '{"records":[{"amount":11,"key":{"code":"001"}},{"amount":31,"extra":2}]}')
        lines = self.source("cash.jsonl", '{"amount":11}\n{"amount":31}\n')
        for engine in ["sqlite", "duckdb"]:
            for i, path in enumerate([xml, doc, lines]):
                binding = load_table(path, engine, "records_" + str(i), target=self.root / ("db." + engine))
                self.assertEqual(binding["rows"], 2)
                self.assertIn("42", query_table(binding, TableQuery("sum", "amount"))[0]["text"])
                row = query_table(binding, TableQuery(equals={"amount": "11"}, columns=("amount",)))[0]
                self.assertEqual(row["location"], "record=1")
                self.assertIn(binding["locator"], row["native_locator"])
                if path == doc:
                    self.assertIn("key.code", binding["headers"])
                    self.assertIn("extra", binding["headers"])

    def test_schema_and_malformed_sources(self):
        schema = self.source("test.xsd", '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
                             '<xs:element name="Limit" type="xs:decimal"/></xs:schema>')
        source = discover_sources(str(schema))[0][0]
        self.assertEqual(source["connector"], "xml")
        source["binding"] = load_table(schema, "sqlite", "control", target=self.root / "sample.db",
                                       description="lending thresholds")
        remember(source["binding"])
        ds = Dataset.capture("Example", str(self.folder), [source], "test", ["fixed"], "memory")
        ds.save()
        group = self.group(resolve_sources(saved_datasets()["Example"]))
        row = group.retrieve("Lending thresholds name=Limit")[0]
        self.assertIn("type=xs:decimal", row["text"])
        self.assertIn("schema[1]/element[1]", row["native_locator"])
        self.assertIn("description", str(row["metadata"]["linked_by"]))
        self.assertEqual(group.index(), [])
        schema.write_text("<invalid>")
        with self.assertRaisesRegex(ValueError, "changed"):
            group.answer("Limits?", [row], profile="structured")
        for filename, raw in [("broken.xml", "<broken>"), ("broken.json", '[{"oops": 1}')]:
            with self.assertRaisesRegex(ValueError, "re-upload"):
                load_table(self.source(filename, raw), "sqlite", "new_table", target=self.root / "sample.db")
        broken = self.source("bad.xlsx", "not an Excel file")
        self.assertIn("re-upload", discover_sources(str(broken))[1][0])

    def test_question_routes_and_descriptions(self):
        self.source("north.csv", "report,amount\nA1,5\n")
        self.source("south.csv", "report,amount\nA1,10\n")
        sources, _ = discover_sources(str(self.folder))
        sources[1]["description"] = "retail deposits and balances"
        ds = Dataset.capture("Retail", str(self.folder), sources, "test", ["fixed"], "memory")
        ds.save()
        group = self.group(resolve_sources(saved_datasets()["Retail"]))
        self.assertFalse(group.pipelines)
        self.assertEqual(group.index(), [])
        self.assertEqual(file_size(59), "59 B")
        both = group.retrieve("How many rows for report=A1?")  # no file named: every matching file answers
        self.assertEqual({row["source_file"] for row in both}, {"north.csv", "south.csv"})
        row = group.retrieve("retail deposits sum amount for report=A1")[0]
        self.assertEqual(row["source_file"], "south.csv")
        self.assertIn("10.", row["text"])
        self.assertIn("description matches", str(row["metadata"]["linked_by"]))
        self.assertEqual(group.retrieve("sum amount in NORTH.csv")[0]["source_file"], "north.csv")
        self.assertEqual(group.retrieve("What is a mitochondrion?"), [])
        self.embed.assert_not_called()

    def test_schema_label_to_reporting_fields(self):
        """A label nested under 'value' belongs to its named type, even after SQL import."""
        schema = self.source("example.xsd", """<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
          <xs:complexType name="AssetClass"><xs:sequence><xs:element name="value">
            <xs:simpleType><xs:restriction base="xs:string">
              <xs:enumeration value="Key_LA"><xs:annotation>
                <xs:documentation>Key 'Key_LA' = Label 'Loans And Advances'</xs:documentation>
              </xs:annotation></xs:enumeration>
              <xs:enumeration value="Loans and Advances Of Which: Trade Financing"/>
            </xs:restriction></xs:simpleType>
          </xs:element></xs:sequence></xs:complexType>
          <xs:simpleType name="Currency"><xs:restriction base="xs:string">
            <xs:enumeration value="SGD"/></xs:restriction></xs:simpleType>
          <xs:simpleType name="Other"><xs:restriction base="xs:string">
            <xs:enumeration value="LoansAdvances"/></xs:restriction></xs:simpleType>
          <xs:element name="D1"><xs:complexType><xs:sequence>
            <xs:element name="Item"><xs:complexType><xs:complexContent>
              <xs:extension base="AssetClass"/>
            </xs:complexContent></xs:complexType></xs:element>
            <xs:element name="Ccy" type="Currency"/>
            <xs:element name="Balance" type="xs:decimal"/>
          </xs:sequence></xs:complexType></xs:element>
          <xs:element name="B1"><xs:complexType><xs:sequence>
            <xs:element name="Assets" type="Other"/>
          </xs:sequence></xs:complexType></xs:element>
        </xs:schema>""")
        question = "Search for loans and advances and provide which dimensions are used for reporting ?"
        source = discover_sources(str(schema))[0][0]
        other = self.source("loans.csv", "id,amount\n001,7\n")
        for engine in ("sqlite", "duckdb"):
            source["binding"] = load_table(schema, engine, "test_schema", target=self.root / ("db." + engine))
            group = self.group([source, discover_sources(str(other))[0][0]])
            rows = group.retrieve(question)
            self.assertEqual(len(rows), 2)
            self.assertIn("enumeration[1]", rows[0]["native_locator"])
            a, b = [row["metadata"]["schema"] for row in rows]
            self.assertEqual((a["owner"], a["value"]), ("AssetClass", "Key_LA"))
            self.assertEqual(a["references"][0]["peers"], ["Currency"])
            self.assertEqual(a["references"][0]["scope"], "D1")
            self.assertEqual(b["references"][0]["scope"], "B1")
            self.assertEqual(b["references"][0]["peers"], [])
            answer = group.answer(question, rows, profile="structured")
            self.assertEqual(answer["status"], "calculated")
            for row in rows:
                self.assertIn("[" + row["location"] + "]", answer["answer"])
            self.assertNotIn("Financing", answer["answer"])
            for prompt in ("Can you count of reporting dimensions for Loans and Advances ?",
                           "How many distinct reporting dimensions are there for Loans and Advances?"):
                aggregate = group.retrieve(prompt, limit=1)
                self.assertEqual(len(aggregate), 1)
                summary = aggregate[0]["metadata"]["dimension_count"]
                self.assertEqual((summary["count"], summary["references"], summary["sections"]), (2, 2, ["B1", "D1"]))
                self.assertIn("2 distinct referenced XSD types", aggregate[0]["text"])
            self.assertFalse(group.retrieve("Count reporting dimensions for trade financing"))
            self.assertEqual(group.retrieve("Find LoansAdvances", limit=1)[0]["metadata"]["schema"]["total"], 2)
            self.assertEqual(len(group.retrieve('Find "trade financing"')), 1)
            self.assertFalse(group.retrieve("Find unmatched values"))
            self.assertFalse(group.retrieve(question, csv_plans={}))
            self.assertEqual(len(group.retrieve(question, csv_plans={schema.name: TableQuery()})), 2)
            raw = group.retrieve(question, csv_plans={schema.name: TableQuery(equals={"value": "SGD"})})
            self.assertEqual(raw[0]["metadata"]["operation"], "rows")
            self.assertIn("value=SGD", raw[0]["text"])
            count = group.retrieve("How many rows in example.xsd element=enumeration?")
            self.assertIn("Row count = 4", count[0]["text"])
        self.embed.assert_not_called()

    def test_schema_scope_and_ambiguity(self):
        tables = []
        for key in ("one", "two"):
            path = self.source(f"{key}.xsd", f'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
                               f'<xs:simpleType name="{key}"><xs:restriction base="xs:string">'
                               '<xs:enumeration value="Cash"/></xs:restriction></xs:simpleType></xs:schema>')
            source = discover_sources(str(path))[0][0]
            source["binding"] = load_table(path, "sqlite", key, target=self.root / "test.sqlite")
            tables.append(source)
        group = self.group(tables)
        self.assertEqual({row["source_file"] for row in group.retrieve("Find Cash")}, {"one.xsd", "two.xsd"})
        self.assertEqual(group.retrieve("Find Cash in one.xsd")[0]["source_file"], "one.xsd")
        self.assertFalse(group.retrieve("Find Cash in missing.xsd"))
        path.write_text("<changed/>")
        with self.assertRaisesRegex(ValueError, "changed"):
            group.retrieve("Find Cash in two.xsd")

    def test_bulk_workbook_routes_each_tab_and_preserves_dataset_revision(self):
        import openpyxl
        import duckdb
        book = openpyxl.Workbook()
        book.active.title = "Retail"
        book.active.append(["code", "balance"])
        book.active.append(["N1", "45"])
        sheet = book.create_sheet("Wholesale")
        sheet.append(["code", "balance"])
        sheet.append(["N1", "75"])
        book.create_sheet("Blank")
        path = self.folder / "loans.xlsx"
        book.save(path)
        book.close()
        source = discover_sources(str(path))[0][0]
        source.update(description="bank credit", connector="excel_data")
        data = self.source("entries.json", '[{"id":"first"}]')
        other = discover_sources(str(data))[0][0]
        db = self.root / "data.duckdb"
        result = list(load_batch([source, other], "duckdb", db))
        self.assertEqual([item.status for item in result], ["Loaded", "Loaded"])
        self.assertEqual([b["sheet"] for b in table_bindings(result[0].binding)], ["Retail", "Wholesale"])
        for item in result:
            item.source["binding"] = item.binding
        ds = Dataset.capture("Batch", str(self.folder), [source, other], "test", ["fixed"], "memory")
        ds.save()
        group = self.group(resolve_sources(saved_datasets()["Batch"]))
        self.assertEqual(len(group.tables), 3)
        row = group.retrieve("Wholesale sum balance for code=N1")[0]
        self.assertIn("75", row["text"])
        self.assertIn("sheet=Wholesale", row["location"])
        self.assertEqual(row["metadata"]["description"], "bank credit")
        self.assertIn("45", group.retrieve("Retail code=N1")[0]["text"])
        self.assertIn("45", group.retrieve("loans.xlsx Retail code=N1")[0]["text"])
        every_tab = group.retrieve("loans.xlsx code=N1")  # a workbook name alone covers all of its tabs
        self.assertEqual({row["metadata"]["sheet"] for row in every_tab}, {"Retail", "Wholesale"})
        self.assertTrue(group.retrieve("How many rows for code=N1?"))
        self.assertEqual([i.status for i in load_batch([source, other], "duckdb", db)], ["Reused", "Reused"])
        data.write_text('[{"id":"updated"}]')
        updated = list(load_batch([source, other], "duckdb", db))
        self.assertEqual([item.status for item in updated], ["Reused", "Loaded"])
        self.assertEqual(updated[1].binding["table"], "rag_entries_2")
        with duckdb.connect(str(db), read_only=True) as con:
            self.assertEqual(len(con.execute("SHOW TABLES").fetchall()), 4)
        self.assertIn("issue", resolve_sources(ds)[1])
        self.embed.assert_not_called()

    def test_static_calls_and_no_embeddings(self):
        self.source("provider.py", "def debit(n):\n    return n\n")
        self.source("client.py", "from provider import debit\ndef post():\n    return debit(1)\n")
        self.source("Post.java", "class Post { void charge() { ledger.debit(1); } }")
        self.source("Ledger.scala", "object Ledger { def transfer(): Unit = ledger.debit(2) }")
        group = self.group(discover_sources(str(self.folder))[0])
        self.assertFalse(group.pipelines)
        rows = group.retrieve("Who calls debit?")
        self.assertEqual({r["source_file"] for r in rows}, {"client.py", "provider.py", "Post.java", "Ledger.scala"})
        self.assertIn("debit", " ".join(rows[0]["metadata"]["calls"]))
        self.assertTrue(all("lines=" in r["location"] for r in rows))
        self.embed.assert_not_called()

    def test_excel_threshold_and_slide_order(self):
        import openpyxl
        path = self.folder / "data.xlsx"
        book = openpyxl.Workbook()
        book.active.append(["id", "amount"])
        book.active.append(["01", 20])
        book.save(path)
        book.close()
        self.assertEqual(detect(path)[0], "excel")
        with patch.dict(os.environ, RAG_EXCEL_DATA_ROWS="2"):
            self.assertEqual(detect(path)[0], "excel_data")
            rows = discover_sources(str(path))[0]
            self.assertFalse(self.group(rows).pipelines)
            binding = load_table(path, "sqlite", "ledger", target=self.root / "data.db", sheet="Sheet")
            self.assertEqual(query_table(binding, TableQuery())[0]["location"], "sheet=Sheet;row=2")
        slide = self.folder / "talk.pptx"
        with ZipFile(slide, "w") as z:
            z.writestr("ppt/presentation.xml", '<deck xmlns:r="urn:test"><sldIdLst><sldId r:id="A"/>'
                       '<sldId r:id="B"/></sldIdLst></deck>')
            z.writestr("ppt/_rels/presentation.xml.rels", '<rels><rel Id="A" Target="slides/slide2.xml"/>'
                       '<rel Id="B" Target="slides/slide1.xml"/></rels>')
            for i in (1, 2):
                z.writestr(f"ppt/slides/slide{i}.xml", f"<slide><p><t>Topic {i}</t></p></slide>")
        self.assertEqual(detect(slide)[0], "powerpoint")
        records = get_connector("powerpoint").read_pages(slide)
        self.assertEqual(records[0]["location"], "slide=1")
        self.assertEqual(records[0]["text"], "Topic 2")
