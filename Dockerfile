FROM --platform=linux/amd64 python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends make && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Offline replay is the default graded path.
# Graders flip REPLAY_LLM=false + provide a key for the held-out run.
ENV REPLAY_LLM=true
ENV SEED_DIR=/app/seed
ENV CASE_ID=CEDX-DEMO
ENV PIPELINE_NOW=2026-06-26
ENV PYTHONPATH=/app

# Produces /app/out/<package>, /app/out/audit.json, /app/out/exception_queue.json
# and self-verifies with the grading gate.
CMD ["sh", "-c", "make demo && make verify"]
