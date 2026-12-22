GOOSE ?= goose
PREFIX ?= $(HOME)/.local
PLUGIN_DIR ?= $(HOME)/.config/opencode/plugins
DATA_DIR ?= $(HOME)/.local/share/triweb

.PHONY: check build test install uninstall searxng clean bench

check:
	$(GOOSE) check triweb.goose

build:
	$(GOOSE) build triweb.goose

test: build
	python3 tests/run_tests.py

install: build
	install -d $(PREFIX)/bin
	install -m 755 triweb $(PREFIX)/bin/triweb
	install -d $(PLUGIN_DIR)
	install -m 644 opencode-plugin/index.ts $(PLUGIN_DIR)/triweb.ts
	install -d $(DATA_DIR)

searxng:
	scripts/searxng.sh ensure

uninstall:
	rm -f $(PREFIX)/bin/triweb $(PLUGIN_DIR)/triweb.ts
	@echo "Companion SearXNG files under $(DATA_DIR) were not removed; run scripts/searxng.sh stop and delete that directory to remove them."

clean:
	rm -f triweb

bench: build
	python3 bench/run_bench.py
	python3 bench/live_reliability.py
