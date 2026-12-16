.PHONY: up backend worker worker-media beat workers frontend test mac-setup local-ai models storage-check cleanup backup cleanup-report eval-render audio-check music

up:
	docker compose up -d

backend:
	cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000

# Production (RUN_JOBS_INLINE=false) runs three processes: `make worker`, `make worker-media`, `make beat`.
# `make workers` starts all three in the foreground (Ctrl-C stops them together).
worker:
	cd backend && ../.venv/bin/celery -A app.workers.celery_app worker -Q default -n default@%h --loglevel=info --concurrency=$${WORKER_CONCURRENCY:-2}

# Renders and uploads: one at a time, so a 16 GB Mac mini never runs two FFmpeg renders together.
worker-media:
	cd backend && ../.venv/bin/celery -A app.workers.celery_app worker -Q media -n media@%h --loglevel=info --concurrency=1

beat:
	cd backend && ../.venv/bin/celery -A app.workers.celery_app beat --loglevel=info

workers:
	$(MAKE) -j3 worker worker-media beat

frontend:
	cd frontend && npm run dev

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
