# Deployment

Phase 1 runs locally over loopback. Use the Ubuntu commands in the root README to build and run a production frontend locally.

From Phase 2, Docker Compose will run PostgreSQL, Redis, FastAPI, and Celery on a private network. Provide separate development, testing, and production configuration. Keep API credentials and database credentials in backend environments, redact them from logs, and run migrations before starting workers. Limit external bindings, require TLS for any remote access, and test PostgreSQL backup restoration. Application logs should be structured and include sanitized correlation IDs. Monitoring should cover queue lag, retries, stale feeds, and database availability.
