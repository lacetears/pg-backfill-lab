FROM postgres:16-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends python3-venv ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /lab
COPY requirements.txt .
RUN python3 -m venv /opt/lab && /opt/lab/bin/pip install --no-cache-dir -r requirements.txt
COPY backfill_lab/ ./backfill_lab/
COPY cases/ ./cases/
ENV PYTHONDONTWRITEBYTECODE=1
USER postgres
ENTRYPOINT ["/opt/lab/bin/python","-m","backfill_lab"]
CMD ["explore","cases/stale_fixed.json"]
