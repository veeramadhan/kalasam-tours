import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("github-db-preflight.sh")


class DatabasePreflightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.fixtures.cleanup)
        key = Path(cls.fixtures.name, "ca.key")
        cert = Path(cls.fixtures.name, "ca.pem")
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-subj", "/CN=Test Database CA", "-addext", "basicConstraints=critical,CA:TRUE",
                "-keyout", str(key), "-out", str(cert),
            ],
            check=True, capture_output=True,
        )
        cls.pem = cert.read_text()

    def setUp(self):
        runner = tempfile.TemporaryDirectory()
        self.addCleanup(runner.cleanup)
        self.runner = Path(runner.name)
        self.export = self.runner / "github-env"
        self.password = "è" * 20
        self.env = {
            "PATH": os.environ["PATH"],
            "RUNNER_TEMP": str(self.runner),
            "GITHUB_ENV": str(self.export),
            "CLOUD_DB_CA_CERT": self.pem,
            "TRADEPILOT_POSTGRES_HOST": "pooler.example.invalid",
            "TRADEPILOT_POSTGRES_PORT": "5432",
            "TRADEPILOT_POSTGRES_DATABASE": "postgres",
            "TRADEPILOT_POSTGRES_USER": "worker.project",
            "TRADEPILOT_POSTGRES_PASSWORD": self.password,
            "TRADEPILOT_POSTGRES_SSLMODE": "verify-full",
        }

    def invoke(self):
        return subprocess.run(["bash", str(SCRIPT)], env=self.env, capture_output=True, text=True)

    def assert_closed(self, result):
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.export.exists())
        self.assertEqual(list(self.runner.glob("*.pem")), [])
        self.assertNotIn(self.password, result.stdout + result.stderr)

    def test_valid_crlf_certificate_is_private_and_exported_by_path(self):
        self.env["CLOUD_DB_CA_CERT"] = self.pem.replace("\n", "\r\n")
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout + result.stderr, "")
        name, path = self.export.read_text().strip().split("=", 1)
        self.assertEqual(name, "TRADEPILOT_POSTGRES_SSLROOTCERT")
        cert = Path(path)
        self.assertEqual(cert.parent, self.runner)
        self.assertEqual(stat.S_IMODE(cert.stat().st_mode), 0o600)
        self.assertEqual(cert.read_text().strip(), self.pem.strip())

    def test_missing_fields_fail_closed(self):
        for key, value in tuple(self.env.items()):
            if key.startswith("TRADEPILOT_POSTGRES_") or key == "CLOUD_DB_CA_CERT":
                with self.subTest(key=key):
                    del self.env[key]
                    self.assert_closed(self.invoke())
                    self.env[key] = value

    def test_invalid_and_empty_database_fields_fail_closed(self):
        for key, value in (
            ("TRADEPILOT_POSTGRES_PORT", "65536"),
            ("TRADEPILOT_POSTGRES_PORT", "0"),
            ("TRADEPILOT_POSTGRES_DATABASE", " "),
            ("TRADEPILOT_POSTGRES_SSLMODE", "require"),
            ("TRADEPILOT_POSTGRES_SSLMODE", "disable"),
            ("TRADEPILOT_POSTGRES_PASSWORD", "è" * 19),
        ):
            with self.subTest(key=key, length=len(value)):
                original = self.env[key]
                self.env[key] = value
                result = self.invoke()
                self.assert_closed(result)
                if key.endswith("PASSWORD"):
                    self.assertNotIn(value, result.stdout + result.stderr)
                self.env[key] = original

    def test_invalid_ca_cleans_up_without_disclosing_content(self):
        for bad in ("malformed-example", self.pem + "extra-data", self.pem + self.pem):
            with self.subTest(length=len(bad)):
                self.env["CLOUD_DB_CA_CERT"] = bad
                result = self.invoke()
                self.assert_closed(result)
                self.assertNotIn("BEGIN CERTIFICATE", result.stdout + result.stderr)
                self.assertNotIn("malformed-example", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
