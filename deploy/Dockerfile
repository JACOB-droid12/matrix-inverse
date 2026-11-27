FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci --legacy-peer-deps
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MATRIX_DATA_PATH=/data/service.sqlite3
WORKDIR /app
COPY web_api/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home matrix && mkdir /data && chown matrix:matrix /data
COPY core/ /app/core/
COPY content/ /app/content/
COPY web_api/ /app/web_api/
COPY --from=frontend /build/dist /app/web/dist/
USER matrix
EXPOSE 8000
CMD ["python","-m","uvicorn","web_api.app:app","--host","0.0.0.0","--port","8000","--workers","2","--no-access-log","--proxy-headers","--forwarded-allow-ips","172.30.82.2"]
