
# Install system deps if needed later (optional)
# RUN apt-get update && apt-get install -y gcc && rm -rf /var/lib/apt/lists/*

FROM python:3.11-slim

# Prevent Python from writing .pyc files
ENV PYTHONDONTWRITEBYTECODE=1

# Ensure logs appear immediately in CloudWatch
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first (better caching)
COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY data_ingestion ./data_ingestion

# Default command (Run as a module)
CMD ["python", "-m", "data_ingestion.ingest"]


