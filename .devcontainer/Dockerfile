FROM mcr.microsoft.com/devcontainers/base:dev-trixie

ARG PNPM_VERSION=12.16.1
ARG NODE_VERSION=26

ENV PNPM_HOME=/home/vscode/.local/share/pnpm
ENV PATH="${PNPM_HOME}/bin:${PATH}"

RUN apt-get update \
    && apt-get install -y libatomic1 postgresql-common \
    && yes | /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh \
    && apt-get install -y postgresql-client-18 \
    && rm -rf /var/lib/apt/lists/*

USER vscode
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /uvx /bin/
RUN wget -qO- https://get.pnpm.io/install.sh | ENV="$HOME/.bashrc" SHELL="/bin/bash" bash -
RUN pnpm runtime set node ${NODE_VERSION} -g

RUN mkdir -p /tmp/warmup
WORKDIR /tmp/warmup

COPY --chown=vscode:vscode e2e/package.json e2e/pnpm-lock.yaml e2e/playwright.config.ts ./e2e/
RUN cd e2e \
    && pnpm install --frozen-lockfile \
    && pnpm exec playwright install --with-deps chromium \
    && cd .. \
    && rm -rf e2e \
    && sudo rm -rf /var/lib/apt/lists/*

COPY --chown=vscode:vscode editor-backend/pyproject.toml editor-backend/uv.lock* ./editor-backend/
RUN cd editor-backend \
    && uv sync --all-groups --no-install-project \
    && cd .. \
    && rm -rf editor-backend

COPY --chown=vscode:vscode editor-frontend/package.json editor-frontend/pnpm-lock.yaml editor-frontend/pnpm-workspace.yaml ./editor-frontend/
RUN cd editor-frontend \
    && pnpm fetch \
    && cd .. \
    && rm -rf editor-frontend

WORKDIR /workspaces
RUN rmdir /tmp/warmup
