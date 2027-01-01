# RaushPBX API

# Asterisk's own English prompts, to listen to in the panel: the package Asterisk 24.0.0 installs.
FROM python:3.12-slim AS english
ARG SOUNDS=asterisk-core-sounds-en-ulaw-1.6.1.tar.gz
ARG SOUNDS_SHA1=c15706c9bcc785c0bd4ab3ea7f202b9f0d808992
ARG SOUNDS_SHA256=83ec602fb1f2cb06a5194a95f855b84bae35d49d5bdb6fbd9274d5d1a5d16b0e
RUN python -c "import sys,urllib.request as u; u.urlretrieve(sys.argv[1], '/tmp/sounds.tar.gz')" \
      "https://downloads.asterisk.org/pub/telephony/sounds/releases/${SOUNDS}" \
    && echo "${SOUNDS_SHA1}  /tmp/sounds.tar.gz" | sha1sum -c - \
    && echo "${SOUNDS_SHA256}  /tmp/sounds.tar.gz" | sha256sum -c - \
    && mkdir /english && tar xzf /tmp/sounds.tar.gz -C /english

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
COPY --from=english /english /tmp/english
RUN python -m rpbx.voices voice-packages /usr/share/rpbx/voices /tmp/english \
    && rm -r voice-packages /tmp/english
ENV RPBX_VOICES_DIR=/usr/share/rpbx/voices
# Ready-made hold music: the description is in Git, the audio is not (backend/music/README.md).
COPY music ./ready-music
RUN python -m rpbx.ready_music ready-music /usr/share/rpbx/music && rm -r ready-music
ENV RPBX_MUSIC_DIR=/usr/share/rpbx/music

USER rpbx
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"RPBX_API_PORT\",\"8481\")}/api/health', timeout=3)" || exit 1

CMD ["rpbx-api"]
