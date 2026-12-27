# End-to-end test runner for RaushPBX: pjsua (simulated phones), Python, Playwright with
# Chromium (browser). Built and run by tests/e2e/run.sh; see tests/e2e/README.md.
ARG BASE=python:3.12-slim

FROM ${BASE} AS pjsua
ARG PJ_VERSION=2.18
ARG PJ_SHA256=3b5e875d6023e608b3230901cc50b08582d8483a647d0c11578ac29f39101634
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends build-essential curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN curl -fsSL -o pj.tgz "https://github.com/pjsip/pjproject/archive/refs/tags/${PJ_VERSION}.tar.gz" \
    && echo "${PJ_SHA256}  pj.tgz" | sha256sum -c - \
    && tar xzf pj.tgz --strip-components=1 \
    && ./configure --disable-video --disable-sound --disable-ssl --disable-libwebrtc \
        --disable-opencore-amr --disable-silk --disable-libyuv --disable-ffmpeg --disable-openh264 \
        --disable-v4l2 --disable-sdl --disable-bcg729 --disable-speex-aec >/dev/null \
    && make dep >/dev/null 2>&1 && make -j"$(nproc)" >/dev/null 2>&1 \
    && cp pjsip-apps/bin/pjsua-* /usr/local/bin/pjsua && /usr/local/bin/pjsua --help | head -1

FROM ${BASE}
COPY --from=pjsua /usr/local/bin/pjsua /usr/local/bin/pjsua
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libatomic1 >/dev/null \
    && pip install -q --no-cache-dir --root-user-action=ignore playwright==1.66.1 pytest==9.2.0 requests==2.34.2 \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /e2e
