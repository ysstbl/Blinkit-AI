import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from reindex_qwen_embeddings import reindex_catalog


class FakeConnection:
    def __init__(self, rows):
        self.rows = rows
        self.embeddings = {}
        self.commits = 0
        self.statements = []
        self.invalid_dimensions = 0

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.result = None

    def execute(self, statement, parameters=None):
        self.connection.statements.append((statement, parameters))
        if "SELECT COUNT(*) FROM grocery_catalog;" in statement:
            self.result = (len(self.connection.rows),)
        elif "SELECT sku_id, name, category" in statement:
            batch_size = parameters[0]
            remaining = [
                row
                for row in self.connection.rows
                if row[0] not in self.connection.embeddings
            ]
            self.result = remaining[:batch_size]
        elif "UPDATE grocery_catalog" in statement:
            self.assert_update_only_if_null(statement)
            vector, sku_id = parameters
            if sku_id not in self.connection.embeddings:
                self.connection.embeddings[sku_id] = vector
            self.result = None
        elif "vector_dims(embedding_qwen)" in statement:
            missing = len(self.connection.rows) - len(self.connection.embeddings)
            self.result = (
                len(self.connection.rows),
                missing,
                self.connection.invalid_dimensions,
            )
        else:
            raise AssertionError(f"Unexpected SQL statement: {statement}")

    def assert_update_only_if_null(self, statement):
        self.connection_update_contains_null_guard = (
            "AND embedding_qwen IS NULL" in statement
        )
        if not self.connection_update_contains_null_guard:
            raise AssertionError("Update must not overwrite existing Qwen vectors.")

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.result

    def close(self):
        pass


class QwenReindexTests(unittest.TestCase):
    @patch("reindex_qwen_embeddings.create_document_embeddings")
    def test_reindexes_only_missing_vectors_and_can_resume(self, create_embeddings):
        rows = [
            ("sku-1", "Paneer", "Dairy"),
            ("sku-2", "Milk", "Dairy"),
        ]
        connection = FakeConnection(rows)
        create_embeddings.side_effect = lambda documents: [
            [0.1] * 1024 for _ in documents
        ]

        result = reindex_catalog(connection, batch_size=1)

        self.assertEqual(result["total_rows"], 2)
        self.assertEqual(result["processed_this_run"], 2)
        self.assertEqual(result["missing_vectors"], 0)
        self.assertEqual(connection.commits, 2)
        self.assertEqual(
            create_embeddings.call_args_list[0].args[0],
            ["Category: Dairy | Product: Paneer"],
        )
        self.assertTrue(
            all(
                "WHERE embedding_qwen IS NULL" in statement
                for statement, _parameters in connection.statements
                if "SELECT sku_id, name, category" in statement
            )
        )
        self.assertTrue(
            all(
                "AND embedding_qwen IS NULL" in statement
                for statement, _parameters in connection.statements
                if "UPDATE grocery_catalog" in statement
            )
        )

        resumed = reindex_catalog(connection, batch_size=1)

        self.assertEqual(resumed["processed_this_run"], 0)
        self.assertEqual(connection.commits, 2)
        self.assertEqual(len(connection.embeddings), 2)

    def test_fails_when_completion_validation_finds_wrong_dimensions(self):
        connection = FakeConnection([])
        connection.invalid_dimensions = 1

        with redirect_stdout(StringIO()) as output:
            with self.assertRaisesRegex(RuntimeError, "validation failed"):
                reindex_catalog(connection)

        self.assertIn("invalid_dimensions=1", output.getvalue())


if __name__ == "__main__":
    unittest.main()
