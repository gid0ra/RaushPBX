# RaushPBX web UI: build with Node, serve with unprivileged nginx on 127.0.0.1:8480, and on 443
# when RPBX_PANEL_HTTPS=on
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Address of the source of this build, for the link in the panel (AGPL); empty: the release.
ARG RPBX_SOURCE_URL=
RUN RPBX_SOURCE_URL="$RPBX_SOURCE_URL" npm run build

FROM nginxinc/nginx-unprivileged:1.30-alpine
# The nginx user may open port 443 (the container gets no other capability).
USER root
RUN apk add --no-cache libcap-setcap && setcap cap_net_bind_service=+ep /usr/sbin/nginx
USER 101
COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY nginx/panel.conf nginx/https.conf /etc/nginx/rpbx/
COPY --chmod=755 nginx/40-rpbx-https.sh /docker-entrypoint.d/
COPY --from=build /app/dist /usr/share/nginx/html
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8480/ || exit 1
