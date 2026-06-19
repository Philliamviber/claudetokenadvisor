.PHONY: dev backend frontend install

backend:
	uvicorn backend.api:app --reload --port 8000

dev:
	uvicorn backend.api:app --reload --port 8000

install:
	pip install -r requirements.txt

frontend-install:
	cd frontend && npm install

frontend-dev:
	cd frontend && npm run dev

frontend-build:
	cd frontend && npm run build
