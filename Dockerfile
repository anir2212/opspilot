FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml PACKAGE_README.md ./
COPY src ./src
RUN pip install --no-cache-dir '.[analysis,database,embeddings,agent,bots,telemetry]'
EXPOSE 8000
CMD ["uvicorn", "opspilot.api:app", "--host", "0.0.0.0", "--port", "8000"]
