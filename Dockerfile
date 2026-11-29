# Forecast API and website (one image, two services). Read results written by the Airflow pipelines from DATA_URI.
FROM python:3.12-slim
WORKDIR /app
COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt
COPY config.yaml projects.yaml README.md ./
COPY infra/__init__.py infra/config.py infra/storage.py infra/project.py infra/
COPY src/ src/
COPY web/ web/
ENV PYTHONPATH=/app
EXPOSE 8000 8501
CMD ["uvicorn", "src.app:app", "--host", "0.0.0.0", "--port", "8000"]
