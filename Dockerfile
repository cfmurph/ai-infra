# Forecast API. Reads forecasts written by the Airflow pipelines from DATA_URI.
FROM python:3.12-slim
WORKDIR /app
COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt
COPY config.yaml .
COPY infra/__init__.py infra/config.py infra/storage.py infra/
COPY src/ src/
EXPOSE 8000
CMD ["uvicorn", "src.app:app", "--host", "0.0.0.0", "--port", "8000"]
