FROM node:24-bookworm-slim AS toolchain

# 설치는 운영자가 이미지를 준비할 때 신뢰된 오피스 lockfile에 대해서만 수행
WORKDIR /opt/preview-toolchain
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN npm install --global pnpm@12 && pnpm install --frozen-lockfile --ignore-scripts

FROM python:3.13-slim-bookworm

COPY --from=toolchain /usr/local/bin/node /usr/local/bin/node
COPY --from=toolchain /opt/preview-toolchain/node_modules /opt/preview-toolchain/node_modules
WORKDIR /app
COPY backend/app/modules/workspaces/checkout_archive.py ./
COPY preview-manager/build_static.py preview-manager/serve_static.py preview-manager/preview_input.py preview-manager/preview_isolation.py preview-manager/vite-static.config.mjs ./
USER 1000:1000
