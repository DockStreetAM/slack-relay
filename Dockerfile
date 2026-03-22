FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY . /app/

RUN uv pip install --system /app

EXPOSE 8080

CMD uvicorn slack_relay.main:app --host 0.0.0.0 --port 8080
