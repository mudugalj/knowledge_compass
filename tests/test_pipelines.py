import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rag_core.ingest import pipeline_members
from rag_core.pipelines.build import build, find_jobs
from rag_core.pipelines.parse import expression_column, parse_job, redact_url, split_top_level, sql_columns
from rag_core.pipelines.tables import parse_folder, read_sequence


def kv(key, value=None):
    return {"key": key, **({} if value is None else {"value": value})}


def job_json(mapping_key="derivedDfPipelineMappingMap"):
    return {
        "variablesMP": [{"ID": "DEMO_JOB", "Options": [kv("run_date", "2025-01-01")]}],
        "connectionDetailsMP": [{"ID": 1, "Options": [kv("driver", "x.Driver"), kv("url", "jdbc:db://user:pw@host/db"),
                                                    kv("user", "admin"), kv("password", "TOPSECRET")]}],
        "srcDFsOptionsMP": [{"ID": "10.OPTIONS", "Options": [kv("query", "SELECT a, b FROM orders WHERE b > 0")]},
                            {"ID": "11.OPTIONS", "Options": [kv("dbtable", "customers")]}],
        mapping_key: [
            {"ID": "base_df", "Options": [kv("col(orders_df.a).alias(a)"), kv("expr(orders_df.b * 2).alias(b2)")]},
            {"ID": "joined_df.joinExpression", "Options": [kv("expr(base_df.a == customers_df.a)")]},
            {"ID": "joined_df.srcBFilter", "Options": [kv("expr(customers_df.active == TRUE)")]},
            {"ID": "total_df", "Options": [kv("col(joined_df.a).alias(key)")]},
            {"ID": "total_df.agg", "Options": [kv("expr(SUM(b2)).alias(total)")]},
            {"ID": "total_df.groupBy", "Options": [kv("col(key)")]}],
        "derivedDfPipelineMapSrcMap": [{"ID": "base_df", "Options": [kv("source", "orders_df")]},
                                       {"ID": "total_df", "Options": [kv("source", "joined_df")]}],
        "derivedDfPipelineJoinSrcMap": [{"ID": "joined_df", "Options": [kv("joinType", "left"), kv("sourceA", "base_df"),
                                                                       kv("sourceB", "customers_df")]}],
        "sourceDfPipeline": [{"ID": "orders_df", "Options": [kv("type", "jdbc"), kv("connection", 1), kv("source", 10)]},
                             {"ID": "customers_df", "Options": [kv("type", "jdbc"), kv("connection", 1), kv("source", 11)]}],
        "derivedDfPipeline": [{"ID": "base_df", "Options": [kv("type", "map")]}, {"ID": "joined_df", "Options": [kv("type", "join")]},
                              {"ID": "total_df", "Options": [kv("type", "agg")]}],
        "outputDfPipeline": [{"ID": "total_df", "Options": [kv("type", "jdbc"), kv("target", 99), kv("connection", 1)]}],
        "tgtDFsMP": [{"ID": "99.FORMAT", "Options": [kv("jdbc")]}, {"ID": "99.TABLE", "Options": [kv("daily_totals")]}],
        "tgtDFsOptionsMP": [{"ID": "99.OPTIONS", "Options": [kv("mode", "overwrite")]}],
    }


class Folder(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.module = self.root / "sales"
        self.module.mkdir()

    def write_job(self, name="daily.json", **kwargs):
        path = self.module / name
        path.write_text(json.dumps(job_json(**kwargs)))
        return path


class ExpressionTests(unittest.TestCase):
    def test_columns_and_expressions_are_split_into_name_logic_and_sources(self):
        rename = expression_column("col(df.old).alias(new)")
        self.assertEqual((rename["output_column"], rename["source_columns"], rename["is_rename"]), ("new", ["df.old"], True))
        calc = expression_column("expr(df.a - df.b).alias(diff)")
        self.assertEqual((calc["expression"], calc["source_columns"]), ("df.a - df.b", ["df.a", "df.b"]))
        self.assertEqual(expression_column("expr(SUM(total)).alias(t)")["source_columns"], ["total"])

    def test_a_select_list_is_split_at_top_level_commas_only(self):
        self.assertEqual(split_top_level("a, COALESCE(b, 0) AS c, 'x,y' AS d"), ["a", "COALESCE(b, 0) AS c", "'x,y' AS d"])
        rows = sql_columns("SELECT o.id, o.qty * o.price AS total FROM orders_df o JOIN cust_df c ON o.c = c.id")
        self.assertEqual([r["output_column"] for r in rows], ["id", "total"])
        self.assertEqual(rows[1]["source_columns"], ["orders_df.qty", "orders_df.price"])

    def test_credentials_in_urls_are_masked(self):
        self.assertEqual(redact_url("jdbc:db://user:pw@host/db"), "jdbc:db://host/db")
        self.assertIn("password=***", redact_url("jdbc:db://h/db?user=a&password=b"))


class ParseTests(Folder):
    def test_one_job_gives_sources_steps_columns_edges_and_tables(self):
        parsed = parse_job(self.write_job(), "sales")
        self.assertEqual([s["tables_read"] for s in parsed["sources"]], ["orders", "customers"])
        join = next(s for s in parsed["steps"] if s["type"] == "join")
        self.assertEqual((join["join_type"], join["inputs"], join["filter_b"]),
                         ("left", "base_df; customers_df", "expr(customers_df.active == TRUE)"))
        self.assertEqual({c["output_column"] for c in parsed["columns"] if c["step"] == "total_df"}, {"key", "total"})
        self.assertIn(("base_df", "joined_df", "join_A"), {(e["from_node"], e["to_node"], e["edge_type"]) for e in parsed["edges"]})
        write = next(t for t in parsed["tables"] if t["role"] == "write")
        self.assertEqual((write["table"], write["format"], write["mode"]), ("daily_totals", "jdbc", "overwrite"))

    def test_no_credential_survives_parsing(self):
        parsed = parse_job(self.write_job(), "sales")
        text = json.dumps(parsed)
        for secret in ("TOPSECRET", "admin", "user:pw"):
            self.assertNotIn(secret, text)
        self.assertEqual(parsed["job_row"]["credentials_removed"], 1)

    def test_old_key_spellings_are_accepted_and_reported(self):
        parsed = parse_job(self.write_job(mapping_key="derivedDfPipelineMappingMP"), "sales")
        self.assertTrue(any(c["output_column"] == "b2" for c in parsed["columns"]))
        self.assertIn("derivedDfPipelineMappingMP", parsed["job_row"]["issues"])
        self.assertIn("derivedDfPipelineJoinSrcMap", parsed["job_row"]["issues"])

    def test_the_run_order_comes_from_the_properties_file(self):
        (self.module / "sales.properties").write_text("# comment\njob=b.json, a\n")
        self.assertEqual(read_sequence(self.module), ["b", "a"])


class FolderTests(Folder):
    def test_a_broken_file_is_reported_and_the_rest_still_load(self):
        self.write_job()
        broken = json.loads(json.dumps(job_json()))
        broken["outputDfPipeline"] = [{"ID": "x"}]  # no Options
        (self.module / "bad.json").write_text(json.dumps(broken))
        (self.module / "notes.json").write_text('{"unrelated": true}')
        tables = parse_folder(self.root)
        self.assertEqual(set(tables["jobs"].job), {"daily", "bad"})
        self.assertIn("could not read", tables["jobs"].set_index("job").loc["bad", "issues"])

    def test_only_job_files_are_recognised(self):
        self.write_job()
        (self.module / "notes.json").write_text('{"unrelated": true}')
        self.assertEqual([p.name for p in find_jobs(self.root)], ["daily.json"])

    def test_build_writes_tables_and_a_narrated_document_per_job(self):
        self.write_job()
        (self.module / "sales.properties").write_text("job=daily.json\n")
        out = self.root / "out"
        artifacts = build(self.root, out)
        self.assertEqual(set(artifacts.tables), {"jobs", "sources", "steps", "columns", "edges", "tables", "sequence"})
        text = artifacts.documents[0].read_text()
        self.assertIn("tables_written:\n- daily_totals", text)
        self.assertIn("left join of base_df and customers_df", text)
        self.assertIn("Column **b2** is computed as `orders_df.b * 2`", text)
        self.assertNotIn("TOPSECRET", text)

    def test_a_folder_without_jobs_builds_nothing(self):
        (self.module / "a.json").write_text("{}")
        self.assertEqual(build(self.root, self.root / "out").jobs, [])


class IngestTests(Folder):
    def test_job_files_become_one_sql_member_plus_narrated_documents(self):
        self.write_job()
        with patch("rag_core.ingest.index_dir", return_value=self.root / "idx"):
            members, replaced, reports = pipeline_members(self.root, "demo")
        self.assertEqual([m["connector"] for m in members], ["sql_big", "markdown"])
        self.assertEqual(len(members[0]["tables"]), 7)
        self.assertEqual(replaced, {str(self.module / "daily.json")})
        self.assertIn("1 pipeline jobs", reports[0].label)


if __name__ == "__main__":
    unittest.main()
