.PHONY: autostart autostart-off worker-celery ollama local-text up backend worker worker-media beat workers frontend test mac-setup local-ai models storage-check cleanup backup cleanup-report eval-render audio-check music

up:
	docker compose up -d

backend:
	cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000

# Does the background work (AI writing, videos, uploads, periodic jobs) in its own processes, so restarting the web
# server never cuts a video off. Without it the web server does the same work itself. Watch it under Control room.
worker:
	cd backend && ../.venv/bin/python -m app.workers.supervisor

# The old way with Celery and Redis (RUN_JOBS_INLINE=false): `make worker-celery`, `make worker-media`, `make beat`.
# `make workers` starts all three in the foreground (Ctrl-C stops them together).
worker-celery:
	cd backend && ../.venv/bin/celery -A app.workers.celery_app worker -Q default -n default@%h --loglevel=info --concurrency=$${WORKER_CONCURRENCY:-2}

# Renders and uploads: one at a time, so a 16 GB Mac mini never runs two FFmpeg renders together.
worker-media:
	cd backend && ../.venv/bin/celery -A app.workers.celery_app worker -Q media -n media@%h --loglevel=info --concurrency=1

beat:
	cd backend && ../.venv/bin/celery -A app.workers.celery_app beat --loglevel=info

workers:
	$(MAKE) -j3 worker-celery worker-media beat

frontend:
	cd frontend && npm run dev

# macOS: start the AI, the backend and the portal at every login, start them again when they stop, and keep the Mac
# awake. Logs: ~/Library/Logs/ai-media-factory. `make autostart-off` takes it away.
autostart:
	bash scripts/autostart-install.sh on

autostart-off:
	bash scripts/autostart-install.sh off

test:
	cd backend && ../.venv/bin/pytest

# --- Mac mini (Apple Silicon) setup -------------------------------------------------------------
# See docs/mac-setup.md. Safe to re-run.
mac-setup:
	@command -v brew >/dev/null || (echo "Install Homebrew first: https://brew.sh" && exit 1)
	brew install python@3.12 node ffmpeg espeak-ng
	test -d .venv || python3.12 -m venv .venv
	.venv/bin/pip install -U pip
	.venv/bin/pip install -r backend/requirements.txt
	cd frontend && npm install
	test -f .env || cp .env.example .env
	@echo "Next: edit .env (STORAGE_ROOT, STORAGE_VOLUME, passwords), then run: make local-ai && make models"

# Optional local voices (Kokoro) and Whisper word timings.
local-ai:
	.venv/bin/pip install -r backend/requirements-local-ai.txt

# Downloads the Kokoro voice model (~120 MB) into MODELS_DIR (default: <storage>/models).
models:
	@DIR=$$(cd backend && ../.venv/bin/python -c "from app.core.config import get_settings; print(get_settings().models_path)") && \
	mkdir -p "$$DIR/kokoro" && cd "$$DIR/kokoro" && \
	(test -f kokoro-v1.0.int8.onnx || curl -fL -o kokoro-v1.0.int8.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx) && \
	(test -f voices-v1.0.bin || curl -fL -o voices-v1.0.bin https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin) && \
	echo "Kokoro model ready in $$DIR/kokoro"

# Local text model (optional): Ollama inside tools/vendor, listening on this computer only.
OLLAMA_DIR := $(CURDIR)/tools/vendor/ollama
OLLAMA_ENV := OLLAMA_MODELS=$(CURDIR)/tools/vendor/models/ollama OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1
OLLAMA_VERSION := v0.40.26
OLLAMA_SHA := 9398294c675959cbe0e01aa87682dc01efd36a38d307eaa7ce1ba4bae040ab3c

ollama:
	$(OLLAMA_ENV) $(OLLAMA_DIR)/ollama serve

# Installs Ollama (about 600 MB). Then, with `make ollama` running: make local-text MODEL=gemma4:12b (7.7 GB)
local-text:
	@test -x $(OLLAMA_DIR)/ollama || (mkdir -p $(OLLAMA_DIR) && FILE="$$(mktemp -d)/ollama.tgz" && \
	curl -fL -o "$$FILE" https://github.com/ollama/ollama/releases/download/$(OLLAMA_VERSION)/ollama-darwin.tgz && \
	echo "$(OLLAMA_SHA)  $$FILE" | shasum -a 256 -c && tar xzf "$$FILE" -C $(OLLAMA_DIR))
	@test -z "$(MODEL)" || $(OLLAMA_ENV) $(OLLAMA_DIR)/ollama pull $(MODEL)

storage-check:
	cd backend && ../.venv/bin/python -c "from app.core.storage_guard import storage_status; print(storage_status().as_dict())"

cleanup:
	cd backend && ../.venv/bin/python -c "from app.workers.tasks import prune_render_storage; print(prune_render_storage())"

backup:
	cd backend && ../.venv/bin/python -c "from app.modules.ops.backup import backup_database; print(backup_database())"

cleanup-report:
	cd backend && ../.venv/bin/python -m app.cli cleanup-report

eval-render:
	cd backend && ../.venv/bin/python -m app.cli eval-render

audio-check:
	cd backend && ../.venv/bin/python -m app.cli audio-check

# Original background music per mood (generated here, licence "generated"). Needs `make local-ai` (numpy).
music:
	cd backend && ../.venv/bin/python -m app.cli make-music
