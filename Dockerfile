FROM python:3.11-slim

# Build with --build-arg INSTALL_STT=true to include faster-whisper (speech-to-text)
ARG INSTALL_STT=false

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/bot.db

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-stt.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$INSTALL_STT" = "true" ]; then pip install --no-cache-dir -r requirements-stt.txt; fi

COPY __Main__.py ./
COPY bot ./bot

RUN useradd --create-home --uid 1000 bot && mkdir -p /data && chown bot:bot /data
USER bot
VOLUME ["/data"]

CMD ["python", "__Main__.py"]
