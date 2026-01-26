
FROM python:3.11-slim

WORKDIR /app

# Install system deps if needed later (optional)
# RUN apt-get update && apt-get install -y gcc && rm -rf /var/lib/apt/lists/*

# Copy dependency list first (better caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code
COPY data_ingestion/ data_ingestion/

# Run as a module (clean, production-safe)
CMD ["python", "-m", "data_ingestion.main"]
