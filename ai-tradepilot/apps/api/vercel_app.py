import ssl
from os import environ
from re import fullmatch
from tempfile import NamedTemporaryFile

from app.config import Settings
from app.main import create_app


def create_vercel_app():
    settings = Settings()
    if (
        not settings.cloud
        or settings.environment != "production"
        or settings.postgres_pool != "session"
        or settings.postgres_sslmode != "verify-full"
        or not fullmatch(r"tradepilot_cloud_api\.[a-z0-9]+", settings.postgres_user)
    ):
        raise RuntimeError("Vercel requires the restricted cloud API role with verified TLS.")

    pem = environ.get("TRADEPILOT_POSTGRES_CA_CERT", "").strip()
    try:
        if not pem.startswith("-----BEGIN CERTIFICATE-----"):
            raise ValueError
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=pem)
    except (ValueError, ssl.SSLError):
        raise RuntimeError("Vercel requires a valid PostgreSQL CA PEM.") from None

    # Vercel's writable /tmp is private to the function instance. Reuse the
    # mode-0600 file for the lifetime of this warm instance.
    with NamedTemporaryFile(mode="w", prefix="tradepilot-ca-", suffix=".pem", delete=False) as ca:
        ca.write(pem + "\n")
    settings = settings.model_copy(update={"postgres_sslrootcert": ca.name})
    return create_app(settings, allow_cloud_agent_control=False, enable_ml_inference=False)


app = create_vercel_app()
