FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH="/opt/venv/bin:$PATH"

# ffmpeg compresses videos that are too big for Discord.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 1000 bot \
 && python -m venv /opt/venv \
 && mkdir -p /app/downloads \
 && chown -R bot:bot /opt/venv /app

WORKDIR /app
USER bot

COPY --chown=bot:bot requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=bot:bot dlbot ./dlbot

VOLUME ["/app/downloads"]
CMD ["python", "-m", "dlbot"]
