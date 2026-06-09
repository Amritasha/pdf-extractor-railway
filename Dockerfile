FROM python:3.11-slim

WORKDIR /app

# System deps for Docling (PDF rendering + OCR)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 libgomp1 poppler-utils tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download Docling models at build time so cold starts are fast
RUN python -c "from docling.document_converter import DocumentConverter; DocumentConverter()"

COPY main.py .

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "${PORT:-8000}"]
