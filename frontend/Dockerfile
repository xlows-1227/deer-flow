# Frontend Dockerfile
# Supports two targets:
#   --target dev   — install deps only, run `pnpm dev` at container start
#   --target prod  — full build baked in, run `pnpm start` at container start (default if no --target is specified)

# Pin the Debian (glibc) node image instead of the floating `node:22-alpine`
# tag. `node:22-alpine` now resolves to Alpine >= 3.24, which ships musl 1.2.6.
# musl 1.2.6 implements write()/pwrite() via pwritev2(RWF_NOAPPEND); older
# Docker default seccomp profiles (and EOL kernels such as CentOS 7) reject that
# syscall with EPERM, so `pnpm install` dies right after downloading everything:
#   EPERM  EPERM: operation not permitted, write  (exit code 255)
# glibc uses pwrite64 and is unaffected.
ARG PNPM_STORE_PATH=/root/.local/share/pnpm/store
ARG NPM_REGISTRY

# ── Base: shared setup ────────────────────────────────────────────────────────
FROM node:22.23.5-bookworm-slim AS base
ARG PNPM_STORE_PATH
ARG NPM_REGISTRY
# Pass pnpm settings through the environment instead of `pnpm config set`,
# which writes $HOME/.config/pnpm/rc as an extra build step. pnpm reads
# npm_config_* env vars and ignores empty values.
ENV npm_config_store_dir=${PNPM_STORE_PATH}
ENV npm_config_registry=${NPM_REGISTRY}
# Configure corepack registry before installing pnpm so the download itself
# succeeds in restricted networks (COREPACK_NPM_REGISTRY controls where
# corepack fetches package managers from).
RUN if [ -n "${NPM_REGISTRY}" ]; then \
      export COREPACK_NPM_REGISTRY="${NPM_REGISTRY}"; \
    fi && \
    corepack enable && corepack install -g pnpm@10.26.2
WORKDIR /app
COPY frontend ./frontend

# ── Dev: install only, CMD is overridden by docker-compose ───────────────────
FROM base AS dev
RUN cd /app/frontend && pnpm install --frozen-lockfile
EXPOSE 3000

# ── Builder: install + compile Next.js ───────────────────────────────────────
FROM base AS builder
RUN cd /app/frontend && pnpm install --frozen-lockfile
# Skip env validation — runtime vars are injected by nginx/container
RUN cd /app/frontend && SKIP_ENV_VALIDATION=1 pnpm build

# ── Prod: minimal runtime with pre-built output ───────────────────────────────
FROM node:22.23.5-bookworm-slim AS prod
ARG PNPM_STORE_PATH
ARG NPM_REGISTRY
# See the note in the base stage: avoid writing $HOME/.config/pnpm/rc.
ENV npm_config_store_dir=${PNPM_STORE_PATH}
ENV npm_config_registry=${NPM_REGISTRY}
RUN if [ -n "${NPM_REGISTRY}" ]; then \
      export COREPACK_NPM_REGISTRY="${NPM_REGISTRY}"; \
    fi && \
    corepack enable && corepack install -g pnpm@10.26.2
WORKDIR /app
COPY --from=builder /app/frontend ./frontend
EXPOSE 3000
CMD ["sh", "-c", "cd /app/frontend && pnpm start"]
