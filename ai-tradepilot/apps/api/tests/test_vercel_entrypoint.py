from pathlib import Path
from runpy import run_path

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[1] / "vercel_app.py"


@pytest.fixture
def vercel_environment(monkeypatch):
    settings = {
        "ENVIRONMENT": "production",
        "RUNTIME_MODE": "scheduled-cloud",
        "FRONTEND_ORIGIN": "https://frontend.example.invalid",
        "POSTGRES_HOST": "pooler.example.invalid",
        "POSTGRES_USER": "tradepilot_cloud_api.fixture",
        "POSTGRES_POOL": "session",
        "POSTGRES_SSLMODE": "verify-full",
        "POSTGRES_PASSWORD": "synthetic-vercel-worker-password",
    }
    for key, value in settings.items():
        monkeypatch.setenv(f"TRADEPILOT_{key}", value)
    monkeypatch.delenv("TRADEPILOT_POSTGRES_CA_CERT", raising=False)


@pytest.mark.parametrize(
    "role", ["postgres.fixture", "tradepilot_cloud_worker.fixture", "tradepilot_cloud_api"]
)
def test_vercel_rejects_other_logins(vercel_environment, monkeypatch, role):
    monkeypatch.setenv("TRADEPILOT_POSTGRES_USER", role)
    with pytest.raises(RuntimeError, match="restricted cloud API role"):
        run_path(str(ENTRYPOINT))


@pytest.mark.parametrize("pem", ["", "-----BEGIN CERTIFICATE-----\ninvalid-pem"])
def test_vercel_requires_ca_pem(vercel_environment, monkeypatch, pem):
    monkeypatch.setenv("TRADEPILOT_POSTGRES_CA_CERT", pem)
    with pytest.raises(RuntimeError, match="requires a valid PostgreSQL CA PEM") as raised:
        run_path(str(ENTRYPOINT))
    assert "invalid-pem" not in str(raised.value)


def test_base_install_excludes_training_packages():
    import tomllib

    project = tomllib.loads(ENTRYPOINT.with_name("pyproject.toml").read_text())["project"]
    ml_dependencies = ("numpy", "scikit-learn", "lightgbm", "xgboost-cpu", "threadpoolctl")
    for package in ml_dependencies:
        assert not any(item.startswith(package) for item in project["dependencies"])
        assert any(item.startswith(package) for item in project["optional-dependencies"]["ml"])


def test_vercel_startup_and_auth_without_ml_packages(
    migrated_db, database, tmp_path, vercel_environment, monkeypatch
):
    import os
    import ssl
    import subprocess
    import sys
    from textwrap import dedent

    settings, _, _ = migrated_db
    # The child process cannot inherit imports cached by the regular training tests.
    monkeypatch.setenv("TRADEPILOT_CLOUD_API_ENABLED", "true")
    ca_bundle = Path(ssl.get_default_verify_paths().cafile).read_text()
    certificate = ca_bundle.split("-----END CERTIFICATE-----", 1)[0]
    monkeypatch.setenv("TRADEPILOT_POSTGRES_CA_CERT", certificate + "-----END CERTIFICATE-----")
    monkeypatch.setenv("TRADEPILOT_POSTGRES_HOST", settings.postgres_host)
    monkeypatch.setenv("TRADEPILOT_POSTGRES_PORT", str(settings.postgres_port))
    monkeypatch.setenv("TRADEPILOT_POSTGRES_DATABASE", settings.postgres_database)
    monkeypatch.setenv("TRADEPILOT_TEST_DB_ADMIN_USER", settings.postgres_user)
    monkeypatch.setenv(
        "TRADEPILOT_TEST_DB_ADMIN_PASSWORD", settings.postgres_password.get_secret_value()
    )
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    runner = dedent("""
        import os
        import sys
        from importlib.abc import MetaPathFinder

        blocked = {"lightgbm", "numpy", "scipy", "sklearn", "xgboost", "threadpoolctl"}

        class NoMachineLearning(MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname.partition(".")[0] in blocked:
                    raise ModuleNotFoundError("ML dependency absent from API image", name=fullname)
                if fullname in {
                    "app.ml.training", "app.ml.evaluation", "app.ml.jobs"
                }:
                    raise AssertionError("Unexpected ML runtime import: " + fullname)

        sys.meta_path.insert(0, NoMachineLearning())

        from fastapi.testclient import TestClient
        from app.config import DatabaseSettings
        from app.core.database import build_engine
        import app.main as main

        def isolated_engine(settings):
            assert settings.postgres_user == "tradepilot_cloud_api.fixture"
            assert settings.postgres_sslmode == "verify-full"
            assert os.stat(settings.postgres_sslrootcert).st_mode & 0o777 == 0o600
            # Existing disposable test PostgreSQL uses a local, non-TLS transport.
            return build_engine(DatabaseSettings(
                environment="test", postgres_sslmode="disable",
                postgres_user=os.environ["TRADEPILOT_TEST_DB_ADMIN_USER"],
                postgres_password=os.environ["TRADEPILOT_TEST_DB_ADMIN_PASSWORD"],
            ))

        main.build_engine = isolated_engine
        from vercel_app import app

        origin = "https://frontend.example.invalid"
        with TestClient(app, base_url=origin) as client:
            assert client.get("/api/v1/health/ready").status_code == 200
            assert client.get("/api/v1/auth/session").status_code == 401
            login = client.post(
                "/api/v1/auth/login", headers={"Origin": origin},
                json={"username": "test-owner", "password": "test-only-password-31"},
            )
            assert login.status_code == 200
            assert "__Host-tradepilot_session=" in login.headers["set-cookie"]
            assert client.get("/api/v1/auth/session").status_code == 200
            assert client.get("/api/v1/ml/signal").json()["code"] == "model_runtime_unavailable"
            headers = {"Origin": origin, "X-CSRF-Token": login.json()["csrf_token"]}
            assert client.post("/api/v1/agent/control/start", headers=headers).status_code == 403
            assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
            assert client.get("/api/v1/auth/session").status_code == 401

        assert blocked.isdisjoint(sys.modules)
    """)
    result = subprocess.run(
        [sys.executable, "-c", runner], cwd=ENTRYPOINT.parent, env=os.environ.copy(),
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr
