ENV_FILE ?= .env

.PHONY: run test

run:
	uv run --env-file $(ENV_FILE) python -m receipts

test:
	uv run pytest -q
