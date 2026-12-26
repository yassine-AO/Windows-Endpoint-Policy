FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements-*.txt backend/
RUN python -m pip install --no-cache-dir -r backend/requirements-api.txt
COPY backend/ backend/
COPY alembic.ini .
COPY contracts/events/v1/examples/windows.jsonl contracts/events/v1/examples/
COPY integration/ integration/
CMD ["python", "-m", "uvicorn", "integration.local:application", "--factory", "--host", "0.0.0.0", "--port", "8000"]
