FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2
WORKDIR /srv/tradepilot
RUN python -m pip install --no-cache-dir --upgrade pip==26.3
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml .
RUN python -c 'import subprocess, sys, tomllib; p = tomllib.load(open("pyproject.toml", "rb")); subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-cache-dir", *p["project"]["dependencies"], *p["project"]["optional-dependencies"]["ml"]])'
COPY app ./app
COPY alembic.ini .
COPY alembic ./alembic
RUN useradd --system --uid 10001 tradepilot

FROM base AS test
COPY vercel_app.py .
RUN pip install --no-cache-dir '.[test]'
COPY tests ./tests
USER tradepilot
CMD ["pytest", "-q"]

FROM base AS runtime
RUN pip install --no-cache-dir --no-deps .
USER tradepilot
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers"]
