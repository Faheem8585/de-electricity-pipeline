FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DE_POWER_HOME=/app \
    DE_POWER_DB=/app/data/warehouse.duckdb

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml ./
COPY src ./src
COPY dbt ./dbt
COPY config ./config
RUN pip install --no-cache-dir --no-deps .

# data/ and output/ are meant to be mounted from the host (see `make docker`).
CMD ["de-power", "run"]
