FROM python:3.12-slim
ENV TIPSY_DB_PATH=/data/tipsy_rp.db PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app/backend
COPY requirements.txt ./
RUN grep -v '^pytest' requirements.txt > /tmp/runtime.txt && \
    pip install --no-cache-dir -r /tmp/runtime.txt
COPY app/ ./app/
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
