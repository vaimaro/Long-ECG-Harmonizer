# Long ECG Harmonizer in a container, without the desktop interface. Two targets share one base:
#
#   api            HTTP API (FastAPI) and background worker (Dramatiq), one image for both:
#     docker compose up --build        API on http://localhost:8000 (docs: /docs), Redis and a worker
#     The API runs `uvicorn ...` (default command), the worker `dramatiq long_ecg_harmonizer.api.tasks ...`.
#
#   cli (default)  headless harmonization
#     docker build -t leh .
#     docker run --rm -v /data:/data leh harmonize /data/cohort --out /data/harmonized

# Bookworm is pinned so the Debian package names below stay valid.
FROM python:3.12-slim-bookworm AS base

# LightGBM's Linux wheel needs the OpenMP runtime, which the slim image does not include.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN useradd --create-home --uid 1000 leh
ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    NUMBA_CACHE_DIR=/home/leh/.cache/numba


# ---------------------------------------------------------------- HTTP API and worker
FROM base AS api
COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt
COPY long_ecg_harmonizer ./long_ecg_harmonizer
# /data/api: job folders, shared by the API and the workers (a volume in docker-compose.yml).
# The Numba cache is a volume too, so the ~20 s compilation of the algorithm happens only once.
RUN mkdir -p /data/api /home/leh/.cache/numba \
    && chown -R leh:leh /data /home/leh/.cache
USER leh
# A worker process takes one job at a time from the queue (Dramatiq's default of 2 would make a second
# job wait behind the first one while another process is idle).
ENV LEH_API_DATA_DIR=/data/api \
    dramatiq_queue_prefetch=1
EXPOSE 8000
CMD ["uvicorn", "long_ecg_harmonizer.api.app:app", "--host", "0.0.0.0", "--port", "8000"]


# ---------------------------------------------------------------- command-line interface (default target)
FROM base AS cli
COPY requirements.txt .
RUN grep -v -E "PySide6|pyqtgraph" requirements.txt > req-cli.txt && pip install --no-cache-dir -r req-cli.txt
COPY long_ecg_harmonizer ./long_ecg_harmonizer
ENV NUMBA_CACHE_DIR=/tmp/numba
ENTRYPOINT ["python", "-m", "long_ecg_harmonizer.cli"]
