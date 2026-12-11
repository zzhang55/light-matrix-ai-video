import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import uuid


ROOT = Path(__file__).resolve().parents[1]


class PublicDemoModeTests(unittest.TestCase):
    def test_uses_synthetic_merchant_and_isolated_runtime_data(self):
        runtime_dir = ROOT / "runtime" / f"public-demo-test-{uuid.uuid4().hex}"
        runtime_dir.mkdir(parents=True, exist_ok=False)
        script = """
import json
import server

print(json.dumps({
    "config": server.public_app_config(),
    "user": server.DB["users"][0]["account"],
    "profile": server.DB["model_profiles"][0]["id"],
    "store": server.DB["stores"][0]["name"],
    "offer": server.DB["store_offers"][0]["name"],
}, ensure_ascii=False))
"""
        env = os.environ.copy()
        env["LIGHT_MATRIX_PUBLIC_DEMO"] = "1"
        env["APP_DATA_DIR"] = str(runtime_dir)
        # The package test bootstrap injects APP_DB_FILE to protect real data.
        # This subprocess deliberately verifies APP_DATA_DIR selection instead.
        env.pop("APP_DB_FILE", None)
        try:
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            payload = json.loads(result.stdout)
        finally:
            for path in sorted(runtime_dir.rglob("*"), reverse=True):
                if path.is_file():
                    path.unlink()
                elif path.is_dir():
                    path.rmdir()
            runtime_dir.rmdir()

        self.assertTrue(payload["config"]["public_demo_mode"])
        self.assertEqual(payload["user"], "public_demo")
        self.assertEqual(payload["profile"], "local-demo")
        self.assertIn("演示", payload["store"])
        self.assertIn("演示", payload["offer"])


if __name__ == "__main__":
    unittest.main()
