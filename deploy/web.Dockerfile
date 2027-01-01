FROM node:24-bookworm-slim AS build
WORKDIR /src/app
COPY app/package*.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY app/ ./
COPY foundry/resources/tool_contracts/ /src/foundry/resources/tool_contracts/
COPY foundry/resources/guided_pages.json /src/foundry/resources/guided_pages.json
RUN npx --no-install vite build
FROM nginx:alpine
COPY deploy/web.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/app/dist-vite/ /usr/share/nginx/html/
