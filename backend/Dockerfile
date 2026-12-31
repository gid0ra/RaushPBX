# RaushPBX API
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system --gid 2001 rpbx \
    && useradd --system --uid 2001 --gid rpbx --no-create-home --shell /usr/sbin/nologin rpbx

# ffmpeg converts uploaded and recorded sounds for Asterisk (#62).
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install .
# Voices of the system prompts: descriptions from Git, audio from archives beside them that are not
# in Git (backend/voices/README.md). Without an archive its voice is not offered.
COPY voices ./voice-packages
RUN python -m rpbx.voices voice-packages /usr/share/rpbx/voices && rm -r voice-packages
ENV RPBX_VOICES_DIR=/usr/share/rpbx/voices

USER rpbx
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"RPBX_API_PORT\",\"8481\")}/api/health', timeout=3)" || exit 1

CMD ["rpbx-api"]
