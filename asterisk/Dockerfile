# RaushPBX — Asterisk 24 LTS built from source
# Multi-stage: build in a full toolchain image, run in a slim image.

ARG DEBIAN_RELEASE=trixie

############################ build ############################
FROM debian:${DEBIAN_RELEASE}-slim AS build

ARG ASTERISK_VERSION=24.0.0
ARG ASTERISK_SHA256=ece42a75bc965180007c56b03f2fd1dc8484eb84fc4cddc090db0ee5d5da1af9

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential pkg-config ca-certificates curl bzip2 patch file \
      libedit-dev libjansson-dev libxml2-dev uuid-dev libsqlite3-dev \
      libssl-dev libsrtp2-dev libcurl4-openssl-dev libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /usr/src
RUN curl -fsSLo asterisk.tar.gz \
      "https://downloads.asterisk.org/pub/telephony/asterisk/releases/asterisk-${ASTERISK_VERSION}.tar.gz" \
    && echo "${ASTERISK_SHA256}  asterisk.tar.gz" | sha256sum -c - \
    && tar xzf asterisk.tar.gz && rm asterisk.tar.gz \
    && mv asterisk-${ASTERISK_VERSION} asterisk

WORKDIR /usr/src/asterisk
RUN ./configure --with-pjproject-bundled \
      --without-x11 --without-gtk2 \
    && make menuselect.makeopts \
    && menuselect/menuselect \
         --disable BUILD_NATIVE \
         --enable CORE-SOUNDS-EN-ULAW --enable CORE-SOUNDS-EN-ALAW --enable CORE-SOUNDS-EN-G722 \
         --disable chan_iax2 --disable chan_unistim \
         --disable chan_motif --disable res_xmpp \
         menuselect.makeopts \
    && make -j"$(nproc)" \
    && make install DESTDIR=/opt/asterisk-root \
    && install -D -m 0644 -t /opt/asterisk-root/usr/share/doc/asterisk COPYING LICENSE CREDITS \
    && for part in gsm/COPYRIGHT ilbc/LICENSE ilbc/LICENSE_ADDENDUM; do \
         install -D -m 0644 "codecs/$part" "/opt/asterisk-root/usr/share/doc/asterisk/codecs/$part" || exit 1; done \
    && rm -rf /opt/asterisk-root/usr/include /opt/asterisk-root/var/run

############################ runtime ############################
FROM debian:${DEBIAN_RELEASE}-slim

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates gettext-base tini \
      libedit2 libjansson4 libxml2 libuuid1 libsqlite3-0 \
      libssl3t64 libsrtp2-1 libcurl4t64 libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 2000 asterisk \
    && useradd --system --uid 2000 --gid asterisk --home-dir /var/lib/asterisk \
         --no-create-home --shell /usr/sbin/nologin asterisk

COPY --from=build /opt/asterisk-root/ /

# Fail the build early if any shared library is missing.
RUN ldconfig \
    && ! ldd /usr/sbin/asterisk | grep 'not found' \
    && ! (find /usr/lib/asterisk/modules -name '*.so' -exec ldd {} \; | grep 'not found') \
    && test -f /usr/lib/asterisk/modules/cdr_pgsql.so \
    && asterisk -V

COPY config/ /usr/share/rpbx/config/
COPY entrypoint.sh /usr/local/bin/rpbx-entrypoint
COPY rpbx-vm-pin.sh /usr/local/bin/rpbx-vm-pin
RUN chmod 0755 /usr/local/bin/rpbx-entrypoint /usr/local/bin/rpbx-vm-pin

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD asterisk -rx "core show version" | grep -q "Asterisk 24" || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/rpbx-entrypoint"]
CMD ["asterisk", "-f", "-vvv"]
