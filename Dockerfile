# syntax=docker/dockerfile:1
FROM python:3.13-slim AS python-base

FROM python-base AS python-build
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
RUN pip install --no-cache-dir uv==0.13.7
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY src/ src/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

FROM python-base AS source
WORKDIR /project
COPY . .
RUN python scripts/package-skill.py && python scripts/package-source.py

FROM node:24-bookworm-slim AS web-build
WORKDIR /project/web
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci
COPY web/ ./
COPY --from=source /project/web/public/source/workbench-source.tar.gz public/source/workbench-source.tar.gz
COPY --from=source /project/web/public/downloads/research-workbench-skill.zip public/downloads/research-workbench-skill.zip
RUN npm run build

FROM node:24-bookworm-slim AS slide-build
WORKDIR /project/slide-editor
COPY slide-editor/package.json slide-editor/package-lock.json ./
COPY slide-editor/patches/ ./patches/
RUN --mount=type=cache,target=/root/.npm npm ci
COPY slide-editor/ ./
RUN npm run type-check && npm run build-only

FROM python-base AS runtime
WORKDIR /app
ENV PATH="/app/.venv/bin:${PATH}" \
    DATA_DIR=/data \
    MPLCONFIGDIR=/tmp/matplotlib \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    PYTHONUNBUFFERED=1
RUN sed -i "s|http://deb.debian.org|https://deb.debian.org|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y --no-install-recommends fonts-wqy-microhei \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 10001 workbench \
    && useradd --uid 10001 --gid 10001 --no-create-home workbench \
    && install -d -m 0700 -o workbench -g workbench /data
COPY --from=python-build /app/.venv /app/.venv
USER 10001:10001
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8765/api/health', timeout=3).read()"]
CMD ["workbench", "serve", "--host", "0.0.0.0", "--port", "8765"]

FROM runtime AS prebuilt
COPY web/dist/ web/dist/
COPY slide-editor/dist/ slide-editor/dist/
RUN test -s web/dist/index.html && test -s slide-editor/dist/index.html \
    && test -s web/dist/source/workbench-source.tar.gz \
    && test -s web/dist/downloads/research-workbench-skill.zip

FROM runtime AS production
COPY --from=web-build /project/web/dist/ web/dist/
COPY --from=slide-build /project/slide-editor/dist/ slide-editor/dist/
