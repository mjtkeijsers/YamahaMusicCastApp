SHELL := /bin/sh
UV ?= uv
HOST ?= 192.168.1.63
PORT ?= 8765

.PHONY: dev clean lint test install hooks

dev:
	$(UV) sync --locked

lint: dev
	$(UV) run --locked ruff check home-audio
	$(UV) run --locked ruff format --check home-audio
	$(UV) run --locked pyright
	node --check home-audio/static/app.js
	node --check home-audio/static/room-order.js
	node --check home-audio/static/preset-layout.js
	node --check home-audio/static/i18n.js

test: dev
	$(UV) run --locked coverage erase
	$(UV) run --locked coverage run -m unittest discover -s home-audio -v
	$(UV) run --locked coverage report
	node --test home-audio/test_room_order.js home-audio/test_preset_layout.js home-audio/test_i18n.js home-audio/test_radio_search.js home-audio/test_dashboard_sections.js home-audio/test_colour_theme.js home-audio/test_sources.js home-audio/test_player_cards.js home-audio/test_settings.js

install:
	bash home-audio/install-ubuntu.sh "$(HOST)" "$(PORT)"

hooks:
	git config core.hooksPath .githooks

clean:
	rm -rf .ruff_cache .pytest_cache .pyright .coverage .coverage.* htmlcov coverage.xml
	find home-audio -type d -name __pycache__ -prune -exec rm -rf {} +
	find home-audio -type f -name '*.py[co]' -delete
