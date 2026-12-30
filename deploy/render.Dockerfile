# Build the very same pure layout functions as the editor. No Node in the print image.
FROM node:24-bookworm-slim AS layouts
WORKDIR /src
COPY app/package*.json app/
RUN npm ci --prefix app --ignore-scripts --no-audit --no-fund
COPY app/src/lib/reports/ app/src/lib/reports/
COPY foundry/render/templates.ts foundry/render/templates.ts
RUN app/node_modules/.bin/rolldown foundry/render/templates.ts -f iife -n Layout -o /templates.js

FROM mcr.microsoft.com/playwright/python:v1.66.1-noble
ENV FOUNDRY_RENDER_SOCKET=/run/foundry/render.sock \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN pip install --no-cache-dir playwright==1.66.1 \
 && install -d -o 1000 -g 1000 -m 0770 /run/foundry
COPY app/src/assets/fonts/ app/src/assets/fonts/
COPY foundry/__init__.py foundry/errors.py foundry/
COPY foundry/render/ foundry/render/
COPY --from=layouts /templates.js foundry/render/templates.js
USER 1000:1000
# Share only the socket directory with the API. Run with network_mode: none.
CMD ["python", "-m", "foundry.render.worker"]
