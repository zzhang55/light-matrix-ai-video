import ast
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from tests._server_test_runtime import (
    RUNTIME_DB_FILE,
    TEST_DB_FILE,
    assert_test_database_isolated,
    reset_server_state,
    server,
)


class ServerDatabaseIsolationTests(unittest.TestCase):
    def setUp(self):
        reset_server_state()

    def test_server_always_uses_the_process_test_database(self):
        self.assertEqual(server.DB_FILE.resolve(), TEST_DB_FILE.resolve())
        self.assertEqual(
            os.environ["APP_DB_FILE"],
            str(TEST_DB_FILE),
        )
        self.assertEqual(
            assert_test_database_isolated(),
            TEST_DB_FILE.resolve(),
        )

    def test_save_guard_rejects_the_real_runtime_database_before_writing(self):
        with patch.object(server, "DB_FILE", RUNTIME_DB_FILE):
            with self.assertRaisesRegex(
                AssertionError,
                "测试禁止写入真实运行数据库",
            ):
                server.save_db(server.seed_db())

    def test_server_using_modules_share_the_isolated_runtime(self):
        tests_dir = Path(__file__).resolve().parent
        unsafe_imports = []
        for path in sorted(tests_dir.glob("test_*.py")):
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            imports_server_directly = any(
                (
                    isinstance(node, ast.Import)
                    and any(alias.name == "server" for alias in node.names)
                )
                or (
                    isinstance(node, ast.ImportFrom)
                    and node.module == "server"
                )
                for node in ast.walk(tree)
            )
            if imports_server_directly:
                unsafe_imports.append(path.name)
        self.assertEqual(unsafe_imports, [])


if __name__ == "__main__":
    unittest.main()
