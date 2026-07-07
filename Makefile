.PHONY: install playground run test lint

AGENT_DIR = app

install:
	uv sync

playground:
	uv run adk web $(AGENT_DIR) --host 127.0.0.1 --port 18081 --reload_agents

run:
	uv run uvicorn $(AGENT_DIR).fast_api_app:app --host 0.0.0.0 --port 8080 --reload

test:
	uv run pytest tests/unit tests/integration -v

lint:
	uv run ruff check $(AGENT_DIR)
