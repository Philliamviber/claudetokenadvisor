.PHONY: dev backend frontend install start ingest

# Start the FastAPI backend (primary entry point)
start:
	uvicorn backend.api:app --reload --port 8000

backend:
	uvicorn backend.api:app --reload --port 8000

dev:
	uvicorn backend.api:app --reload --port 8000

# Install Python dependencies
install:
	pip install -r requirements.txt

# Install frontend dependencies
frontend-install:
	cd frontend && npm install

# Run Vite dev server (frontend)
frontend-dev:
	cd frontend && npm run dev

# Build frontend for production
frontend-build:
	cd frontend && npm run build

# Re-run ingest only (no server required)
ingest:
	python -c "from backend.parser import parse_all; from backend.sessions import rebuild_all; parse_all(); stats = rebuild_all(); print(stats)"
