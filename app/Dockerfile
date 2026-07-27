# Security Reporting Dashboard (EP-4/EP-5) — multi-stage image.
#
# Stage 1 (builder) installs dependencies into an isolated venv so the
# runtime stage never carries pip, wheel caches, or build toolchains.
# Stage 2 (runtime) copies only the venv + application code onto a fresh
# python:3.11-slim base and runs as a non-root user. Target: < 300MB.
#
# Build (from the `app/` directory, matching .github/workflows/image.yml):
#   docker build -t secdash-web:local -f Dockerfile .
#
# Run in offline demo mode (no Azure credentials required):
#   docker run --rm -p 8000:8000 -e DEMO_DATA=1 secdash-web:local
#   curl http://127.0.0.1:8000/healthz

# Pinned by digest (not just the `3.11-slim` tag) so a tag repoint upstream
# can't silently change what gets built/deployed — Trivy scans and the image
# actually shipped stay reproducible until this digest is deliberately
# refreshed. Refresh with:
#   docker buildx imagetools inspect python:3.11-slim --format '{{json .Manifest.Digest}}'
# and re-run the Trivy scan (.github/workflows/image.yml) before merging.
ARG PYTHON_SLIM_DIGEST=sha256:db3ff2e1800a8581e2c48a27c3995339d47bdf046da21c7627accd3d51053a93

# ---- Stage 1: builder ------------------------------------------------------
FROM python:3.11-slim@${PYTHON_SLIM_DIGEST} AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

# Isolated venv (not --user site-packages) so the runtime stage can copy a
# single self-contained directory via COPY --from, with no dependency on
# the builder's base image layout.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

COPY requirements.txt .
# --no-compile skips .pyc generation (regenerated on first import at
# runtime, PYTHONDONTWRITEBYTECODE keeps them from persisting). pip/
# setuptools/wheel are bootstrapped into every venv by `python -m venv` but
# are never imported by the app at runtime — stripping them (along with
# __pycache__ dirs) keeps the copied venv runtime-only, worth ~30MB toward
# the < 300MB image target.
RUN pip install --no-cache-dir --no-compile -r requirements.txt \
    && find /opt/venv -type d -name '__pycache__' -prune -exec rm -rf {} + \
    && rm -rf /opt/venv/lib/python3.11/site-packages/pip \
        /opt/venv/lib/python3.11/site-packages/pip-*.dist-info \
        /opt/venv/lib/python3.11/site-packages/setuptools \
        /opt/venv/lib/python3.11/site-packages/setuptools-*.dist-info \
        /opt/venv/lib/python3.11/site-packages/pkg_resources \
        /opt/venv/lib/python3.11/site-packages/wheel*

# ---- Stage 2: runtime -------------------------------------------------------
FROM python:3.11-slim@${PYTHON_SLIM_DIGEST} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    DEMO_DATA=0

# Non-root user. No package installs here (curl etc.) — the HEALTHCHECK
# below uses Python's stdlib urllib instead of curl, which keeps the
# runtime image to base python:3.11-slim + venv only (smaller, fewer CVEs
# for Trivy to flag).
#
# The python:3.11-slim base image also bootstraps its own system-level pip/
# setuptools/wheel under /usr/local/lib/python3.11/site-packages (used only
# to build the image itself, e.g. by `python -m venv` in the builder stage —
# never by the running app, which uses /opt/venv exclusively). Stripping
# them here removes two known, *fixed-upstream* CVEs Trivy otherwise flags
# against that vendored copy (wheel, jaraco.context via setuptools' vendor
# tree) instead of just allow-listing them.
RUN groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid appuser --shell /usr/sbin/nologin --create-home appuser \
    && rm -rf /usr/local/lib/python3.11/site-packages/pip* \
        /usr/local/lib/python3.11/site-packages/setuptools* \
        /usr/local/lib/python3.11/site-packages/wheel* \
        /usr/local/lib/python3.11/site-packages/pkg_resources \
    && find /usr/local/bin -maxdepth 1 \( -name 'pip*' -o -name 'wheel*' \) -delete

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY --chown=appuser:appuser app ./app

USER appuser

EXPOSE 8000

# Matches app/app/main.py's /healthz route (no auth, no data-source
# dependency — a pure liveness probe).
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
