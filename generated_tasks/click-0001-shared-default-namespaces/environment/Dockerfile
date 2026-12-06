FROM python:3.12-slim
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN git init /app \
    && git -C /app remote add origin https://github.com/pallets/click.git \
    && git -C /app fetch --depth=1 origin cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 \
    && git -C /app checkout --detach FETCH_HEAD
RUN python -m pip install --no-cache-dir -e /app pytest==9.2.0
ENV PYTHONPATH=/app/src
