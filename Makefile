# One command for the whole pipeline: `make run`.
# Uses uv if installed, otherwise the Python environment you are in
# (after `pip install -r requirements.txt && pip install -e . --no-deps`).

RUN := $(shell command -v uv >/dev/null 2>&1 && echo "uv run" || echo "")
export DE_POWER_DB ?= $(CURDIR)/data/warehouse.duckdb

.PHONY: run ingest transform gate dashboard dst-demo test lint format docker clean

run:            ## ingest -> dbt seed/run/test -> quality gate -> dashboard
	$(RUN) de-power run

ingest:
	$(RUN) de-power ingest

transform:
	$(RUN) de-power transform

gate:
	$(RUN) de-power gate

dashboard:
	$(RUN) de-power dashboard

dst-demo:
	$(RUN) de-power dst-demo

test:
	$(RUN) pytest

lint:
	$(RUN) ruff check .
	$(RUN) ruff format --check .

format:
	$(RUN) ruff format .
	$(RUN) ruff check --fix .

docker:         ## build the image and run the pipeline, writing data/ and output/ here
	docker build -t de-electricity-pipeline .
	docker run --rm -v "$(CURDIR)/data:/app/data" -v "$(CURDIR)/output:/app/output" \
		de-electricity-pipeline

clean:
	rm -rf data/warehouse.duckdb data/warehouse.duckdb.wal output dbt/target dbt/logs
