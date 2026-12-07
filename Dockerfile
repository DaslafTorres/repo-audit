# NOTE: audit me. This base image is intentionally not pinned by digest yet;
# repo-audit reports its own repository with the same rules it applies to others.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN useradd --create-home --uid 10001 app

COPY pyproject.toml uv.lock ./
COPY src ./src

RUN pip install --no-cache-dir uv && uv pip install --system --no-cache .

USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"

CMD ["uvicorn", "repo_audit.main:app", "--host", "0.0.0.0", "--port", "8000"]
