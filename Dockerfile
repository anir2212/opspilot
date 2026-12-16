FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY image-api.lock.txt ./
COPY src ./src
RUN pip install --no-cache-dir --require-hashes -r image-api.lock.txt \
    && pip install --no-cache-dir --no-deps . \
    && pip check \
    && python -c "from opentelemetry.sdk._logs import LoggingHandler, LoggerProvider"
EXPOSE 8000
CMD ["uvicorn", "opspilot.api:app", "--host", "0.0.0.0", "--port", "8000"]
