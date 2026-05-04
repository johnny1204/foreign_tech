SHELL := /bin/bash
.DEFAULT_GOAL := help

VENV_DIR ?= .venv
PYTHON ?= python3
PORT ?= 8080
OUTPUT_DIR ?= ./output
CONFIG ?= config.yaml

VENV_PY := $(VENV_DIR)/bin/python
VENV_PIP := $(VENV_DIR)/bin/pip

ifneq ("$(wildcard $(VENV_DIR)/Scripts/python.exe)","")
VENV_PY := $(VENV_DIR)/Scripts/python.exe
VENV_PIP := $(VENV_DIR)/Scripts/pip.exe
endif

.PHONY: help venv install check run run-skip-tts run-skip-publish run-resume-stage3 run-resume-stage3b run-tts-only tts-smoke export-episodes bundle-episodes pack-episodes serve-pack serve cloudflare clean

help:
	@echo "Targets:"
	@echo "  make venv                      - Create virtual environment"
	@echo "  make install                   - Install Python dependencies"
	@echo "  make check                     - Compile check"
	@echo "  make run SOURCE='<url>'        - Run full pipeline"
	@echo "  make run-skip-tts SOURCE='<url>'      - Run without TTS"
	@echo "  make run-skip-publish SOURCE='<url>'  - Run without RSS publish"
	@echo "  make run-resume-stage3 SEGMENTS_EN='output/metadata/*.segments.en.json' [SKIP_TTS=1] [SKIP_PUBLISH=1]"
	@echo "  make run-resume-stage3b SEGMENTS_EN='output/metadata/*.segments.en.json' [SKIP_TTS=1] [SKIP_PUBLISH=1]"
	@echo "  make run-tts-only SEGMENTS_JA='output/metadata/*.segments.ja.json' [SKIP_PUBLISH=1]"
	@echo "  make tts-smoke SEGMENTS_JA='output/metadata/*.segments.ja.json' [SMOKE_COUNT=20]"
	@echo "  make export-episodes [OVERWRITE=1]   - Export output to Flutter episodes/"
	@echo "  make bundle-episodes                 - Copy episodes into flutter assets"
	@echo "  make pack-episodes                   - Create dist/episodes.zip"
	@echo "  make serve-pack [PORT=8090]          - Serve dist/ for Wi-Fi transfer"
	@echo "  make serve [PORT=8080]         - Serve output directory (/player available)"
	@echo "  make cloudflare [PORT=8080]    - Run cloudflared tunnel"
	@echo "  make clean                     - Remove cache files"

venv:
	@if [ -x "$(VENV_PY)" ]; then \
		echo "venv already exists: $(VENV_PY)"; \
	else \
		$(PYTHON) -m venv $(VENV_DIR); \
		echo "created venv: $(VENV_DIR)"; \
	fi

install: venv
	"$(VENV_PIP)" install --upgrade pip
	"$(VENV_PIP)" install -r requirements.txt

check: venv
	"$(VENV_PY)" -m compileall pipeline.py serve.py stages utils

run: venv
	@if [ -z "$(SOURCE)" ]; then \
		echo "SOURCE is required. Example: make run SOURCE='https://www.youtube.com/watch?v=...'"; \
		exit 1; \
	fi
	"$(VENV_PY)" pipeline.py --config "$(CONFIG)" --source "$(SOURCE)"

run-skip-tts: venv
	@if [ -z "$(SOURCE)" ]; then \
		echo "SOURCE is required. Example: make run-skip-tts SOURCE='https://www.youtube.com/watch?v=...'"; \
		exit 1; \
	fi
	"$(VENV_PY)" pipeline.py --config "$(CONFIG)" --skip-tts --source "$(SOURCE)"

run-skip-publish: venv
	@if [ -z "$(SOURCE)" ]; then \
		echo "SOURCE is required. Example: make run-skip-publish SOURCE='https://www.youtube.com/watch?v=...'"; \
		exit 1; \
	fi
	"$(VENV_PY)" pipeline.py --config "$(CONFIG)" --skip-publish --source "$(SOURCE)"

run-resume-stage3: venv
	@if [ -z "$(SEGMENTS_EN)" ]; then \
		echo "SEGMENTS_EN is required. Example: make run-resume-stage3 SEGMENTS_EN='output/metadata/foo.segments.en.json'"; \
		exit 1; \
	fi
	"$(VENV_PY)" pipeline.py --config "$(CONFIG)" --resume-from stage3 --segments-en "$(SEGMENTS_EN)" $(if $(SKIP_TTS),--skip-tts,) $(if $(SKIP_PUBLISH),--skip-publish,)

run-resume-stage3b: venv
	@if [ -z "$(SEGMENTS_EN)" ]; then \
		echo "SEGMENTS_EN is required. Example: make run-resume-stage3b SEGMENTS_EN='output/metadata/foo.segments.en.json'"; \
		exit 1; \
	fi
	"$(VENV_PY)" pipeline.py --config "$(CONFIG)" --resume-from stage3b --segments-en "$(SEGMENTS_EN)" $(if $(SKIP_TTS),--skip-tts,) $(if $(SKIP_PUBLISH),--skip-publish,)

run-tts-only: venv
	@if [ -z "$(SEGMENTS_JA)" ]; then \
		echo "SEGMENTS_JA is required. Example: make run-tts-only SEGMENTS_JA='output/metadata/foo.segments.ja.json'"; \
		exit 1; \
	fi
	"$(VENV_PY)" pipeline.py --config "$(CONFIG)" --resume-from stage4b --segments-ja "$(SEGMENTS_JA)" $(if $(SKIP_PUBLISH),--skip-publish,)

tts-smoke: venv
	@if [ -z "$(SEGMENTS_JA)" ]; then \
		echo "SEGMENTS_JA is required. Example: make tts-smoke SEGMENTS_JA='output/metadata/foo.segments.ja.json'"; \
		exit 1; \
	fi
	"$(VENV_PY)" scripts/make_tts_smoke_input.py --input "$(SEGMENTS_JA)" --output "./output/metadata/_smoke.segments.ja.json" --count "$(if $(SMOKE_COUNT),$(SMOKE_COUNT),20)"
	"$(VENV_PY)" pipeline.py --config "$(CONFIG)" --resume-from stage4b --segments-ja "./output/metadata/_smoke.segments.ja.json" --skip-publish

export-episodes: venv
	"$(VENV_PY)" scripts/export_episodes_for_flutter.py --output-dir "./output" --episodes-dir "./episodes" $(if $(OVERWRITE),--overwrite,)

bundle-episodes: venv
	"$(VENV_PY)" scripts/bundle_episodes_for_flutter.py --episodes-dir "./episodes" --assets-dir "./flutter_player/assets/episodes"

pack-episodes: venv
	"$(VENV_PY)" scripts/pack_episodes.py --episodes-dir "./episodes" --out "./dist/episodes.zip"

serve-pack:
	$(PYTHON) -m http.server $(if $(PORT),$(PORT),8090) --directory "./dist"

serve: venv
	"$(VENV_PY)" serve.py --dir "$(OUTPUT_DIR)" --port "$(PORT)"

cloudflare:
	cloudflared tunnel --url "http://localhost:$(PORT)"

clean:
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
