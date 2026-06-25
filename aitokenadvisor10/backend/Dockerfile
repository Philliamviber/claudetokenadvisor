# Multi-stage build: compile the React frontend, then serve it from FastAPI.
# Build context is the project root (see docker-compose.yml), so paths are
# relative to aitokenadvisor10/.

# ── Stage 1: build the frontend ──────────────────────────────────────────────
FROM node:22-alpine AS frontend
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# ── Stage 2: backend runtime ─────────────────────────────────────────────────
FROM python:3.11-slim
WORKDIR /app

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
# Built SPA goes to /app/static, which app.main serves (FRONTEND_DIR).
COPY --from=frontend /frontend/dist ./static

EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
