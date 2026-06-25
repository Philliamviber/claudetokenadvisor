.PHONY: up down build logs test backend-dev frontend-dev frontend-build

# Docker
up:            ## Build + start the stack (http://localhost:8080)
	docker compose up --build

down:          ## Stop the stack
	docker compose down

logs:          ## Tail backend logs
	docker compose logs -f backend

# Backend
test:          ## Run backend tests
	cd backend && python -m pytest -q

backend-dev:   ## Run backend with reload (needs venv + deps)
	cd backend && uvicorn app.main:app --reload --port 8080

# Frontend
frontend-dev:  ## Vite dev server (proxies /api -> :8080)
	cd frontend && npm run dev

frontend-build:## Build the SPA
	cd frontend && npm install && npm run build
