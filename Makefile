.PHONY: up backend worker frontend test

up:
	docker compose up -d

backend:
	cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000

worker:
	cd backend && ../.venv/bin/celery -A app.workers.celery_app worker --beat --loglevel=info

frontend:
	cd frontend && npm run dev

test:
	cd backend && ../.venv/bin/pytest
