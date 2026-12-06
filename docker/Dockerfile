FROM python:3.11-slim

# Tesseract for scanned documents; PDFs with a text layer don't need it
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

ENV DATA_DIR=/data/docintel PORT=8080 PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8080
CMD ["sh", "-c", "uvicorn docintel.api.main:app --host 0.0.0.0 --port ${PORT}"]
