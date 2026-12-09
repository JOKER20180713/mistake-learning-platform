FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts
COPY frontend ./frontend
COPY scripts ./scripts
COPY web ./web
RUN npm run build && mkdir -p web/mathjax && cp -a node_modules/mathjax-full/es5/. web/mathjax/

FROM python:3.12-slim-bookworm AS wheels
WORKDIR /build
COPY requirements.txt ./
RUN pip wheel --wheel-dir=/wheels -r requirements.txt

FROM python:3.12-slim-bookworm
ARG REVISION=unknown
LABEL org.opencontainers.image.revision=$REVISION
ENV PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers DATA_DIR=/data BIND_HOST=0.0.0.0 PORT=8080
WORKDIR /app
COPY --from=wheels /wheels /wheels
COPY requirements.txt ./
RUN pip install --no-index --find-links=/wheels -r requirements.txt && rm -rf /wheels && python -m playwright install --with-deps chromium && apt-get update && apt-get install -y --no-install-recommends nodejs fonts-noto-cjk && rm -rf /var/lib/apt/lists/* && useradd --create-home app && mkdir /data && chown app:app /data
COPY server ./server
COPY scripts/practice-html.mjs ./scripts/practice-html.mjs
COPY frontend/shared ./frontend/shared
COPY run_portable.py ./
COPY --from=frontend /build/web ./web
USER app
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health/ready',timeout=2)"
CMD ["python","run_portable.py"]
