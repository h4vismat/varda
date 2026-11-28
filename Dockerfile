# Varda — single-container deploy: vite-built console + FastAPI + SQLite.
# The analytics dataset (varda.db) ships in the image; the operational DB
# (varda_app.db: investigations, schedules, integration secrets) lives on a
# mounted volume at /app/data.

# --- console build ---
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- runtime ---
FROM python:3.13-slim
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY datasets/ ./datasets/
COPY --from=web /web/dist ./frontend/dist

# dataset seed: built from the bundled CSVs at image-build time (data/ is
# gitignored, so a clean checkout never has it), then copied into /app/data
# on first boot (the volume starts empty)
RUN python -m app.ingest && python -m app.detect && python -m app.evaluate \
 && mkdir -p /app/seed && cp data/varda.db data/eval_report.json /app/seed/

EXPOSE 8080
CMD ["sh", "-c", "mkdir -p /app/data && cp -n /app/seed/* /app/data/ 2>/dev/null; cd /app/app && exec uvicorn api:app --host 0.0.0.0 --port 8080"]
