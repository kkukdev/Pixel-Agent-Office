FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY server.py workspace_server.py ./
COPY antigravity_server.py codex_server.py compose_connection.py ./
COPY adapters/codex.py adapters/codex_app_server.py adapters/antigravity.py adapters/antigravity_login.py ./adapters/

USER 1000:1000
CMD ["python", "server.py"]
