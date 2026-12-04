# 1) Arma la pantalla. 2) Caddy la sirve con HTTPS automático y pasa /api a la API por la red interna.
FROM node:22-alpine AS armado
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM caddy:2-alpine
COPY despliegue/Caddyfile /etc/caddy/Caddyfile
COPY --from=armado /web/dist /srv
