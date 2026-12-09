# FastAPI backend. Python 3.12 (RapidOCR needs <= 3.13).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# opencv (pulled in by the OCR library) needs these shared libraries.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Exact tested versions. The dev/test tools in the lock are small and harmless here.
COPY requirements.lock requirements.txt ./
RUN pip install -r requirements.lock

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

# Run as an unprivileged user; local file storage / SQLite live under /app/data (mount a volume there).
RUN useradd --create-home --uid 10001 appuser && mkdir -p /app/data && chown -R appuser /app
USER appuser

EXPOSE 4000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:4000/api/health', timeout=3).status == 200 else 1)"

# Migrations run at startup (app.main lifespan). Use --workers for more processes; the rate limits are per process.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "4000", "--proxy-headers"]
