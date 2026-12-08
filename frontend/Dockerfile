# syntax=docker/dockerfile:1
FROM node:22-alpine@sha256:0a7108bf6c7bf5de370ffb1a3ed6be93d405b43ff159f681a8d18c0e2bc2e402 AS build
WORKDIR /app
COPY package*.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY . .
RUN npm run build
FROM nginx:1.27-alpine@sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10
COPY nginx.conf /etc/nginx/shortsmith.template
COPY nginx-main.conf /etc/nginx/nginx.conf
COPY start-nginx.sh /usr/local/bin/start-nginx
RUN chmod +x /usr/local/bin/start-nginx && chown -R nginx:nginx /etc/nginx/conf.d /var/cache/nginx
COPY --from=build /app/dist /usr/share/nginx/html
USER nginx
ENTRYPOINT ["/usr/local/bin/start-nginx"]
