SHELL := /bin/sh
PYTHON ?= python3
VENV ?= .venv
BIN := $(VENV)/bin
HOST ?= 192.168.1.63
PORT ?= 8765

.PHONY: dev clean lint test install hooks

dev: $(VENV)/.dev-installed

$(VENV)/.dev-installed: requirements-dev.txt
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install -r requirements-dev.txt
	touch $@

lint: dev
	$(BIN)/ruff check home-audio
	$(BIN)/ruff format --check home-audio
	$(BIN)/pyright
	node --check home-audio/static/app.js

test: dev
	$(BIN)/coverage erase
	$(BIN)/coverage run -m unittest discover -s home-audio -v
	$(BIN)/coverage report

install:
	bash home-audio/install-ubuntu.sh "$(HOST)" "$(PORT)"

hooks:
	git config core.hooksPath .githooks

clean:
	rm -rf .ruff_cache .pytest_cache .pyright .coverage .coverage.* htmlcov coverage.xml
	find home-audio -type d -name __pycache__ -prune -exec rm -rf {} +
	find home-audio -type f -name '*.py[co]' -delete
