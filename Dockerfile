# Headless harmonization (command-line interface) in a container.
#   docker build -t leh .
#   docker run --rm -v /data:/data leh harmonize /data/cohort --out /data/harmonized
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN grep -v -E "PySide6|pyqtgraph" requirements.txt > req-cli.txt && pip install --no-cache-dir -r req-cli.txt
COPY long_ecg_harmonizer ./long_ecg_harmonizer
ENV NUMBA_CACHE_DIR=/tmp/numba
ENTRYPOINT ["python", "-m", "long_ecg_harmonizer.cli"]
