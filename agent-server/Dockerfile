FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY server.py ./
COPY adapters/codex.py ./adapters/

USER 1000:1000
CMD ["python", "server.py"]
