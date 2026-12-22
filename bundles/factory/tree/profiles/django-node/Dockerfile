# Factory job image: the container every factory job runs in (F4), for the django-node profile.
# Tooling only; project dependencies are installed by the jobs that need them.
# Python 3.10 (the Python the project deploys on, so pip resolves the wheels it deploys), Node 22 with
# pnpm 10 (every top-level directory with a pnpm-lock.yaml is a Node root), and the test services a Django suite
# with pgvector uses: Postgres 18 with pgvector, and Redis 7.
# Built and pushed to GHCR by .github/workflows/factory-image.yml.
FROM node:22-bookworm-slim AS node

# The factory's own steps are Python, and some call /usr/local/bin/python3 by path.
FROM python:3.10-slim-bookworm

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
# jsdom 30 needs Node ^22.22.2 || ^24.15.0, and the floating 22 tag could be served from an older cached layer.
RUN dpkg --compare-versions "$(node -p process.versions.node)" ge 22.22.2 \
 || { echo "node $(node --version) is older than 22.22.2 (jsdom 30's floor)" >&2; exit 1; }
# pnpm as a plain package, not corepack (which keeps its downloads under HOME). The version is the one the project's
# Node roots pin in packageManager; a root with another pin makes install.sh's pnpm fetch that one, with network.
RUN npm install -g --no-audit --no-fund --loglevel=error pnpm@10.33.0

# curl/unzip: the action installs Claude Code (install.sh) and Bun (zip) each run.
# bubblewrap/socat: Claude Code's Bash sandbox (process namespace and network proxy).
# postgresql-18 with postgresql-18-pgvector (PGDG; bookworm ships 15 without pgvector) and redis-server (7.0):
# throwaway test services for stages that run the test suite, as the Postgres the project deploys on. test-services.sh starts
# them on the job container's loopback; their apt postinstall clusters and init scripts are never used.
# gcc builds a dependency that has no wheel for 3.10 (pip install -r compiles it), and libmagic1 is what python-magic
# loads at import. libpq-dev is for building a libpq-linked dependency; a deployed image can run on Debian's libpq alone,
# since psycopg 3 loads the system libpq5 at run time. It stays because pip install is proven with
# it here; it comes from the PGDG packages, so it and libpq5 stay on one version (19.0 beside Postgres 18.7 when built).
# pgbouncer: the planning tier's database proxy (design rule D3). It holds the read-only login's
# password where the agent can't read it and serves the agent's connections on loopback.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      bash bubblewrap ca-certificates curl gcc git gnupg jq libmagic1 netcat-openbsd openssh-client procps socat unzip \
 && install -d -m 755 /etc/apt/keyrings \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
      | gpg --dearmor -o /etc/apt/keyrings/postgresql.gpg \
 && echo "deb [signed-by=/etc/apt/keyrings/postgresql.gpg] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
      > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends gh libpq-dev postgresql-18 postgresql-18-pgvector redis-server pgbouncer \
 && rm -rf /var/lib/apt/lists/*

# mkcert for a root's vite-plugin-mkcert, which otherwise looks the binary up on GitHub and writes it under HOME (the
# sandbox has neither). Fixed path, pinned by sha256 per architecture: the release publishes no checksum file, so these
# were computed from the v1.4.4 downloads (2026-12-05).
RUN arch="$(dpkg --print-architecture)" \
 && case "$arch" in \
      amd64) sha=6d31c65b03972c6dc4a14ab429f2928300518b26503f58723e532d1b0a3bbb52 ;; \
      arm64) sha=b98f2cc69fd9147fe4d405d859c57504571adec0d3611c3eefd04107c7ac00d0 ;; \
      *) echo "no pinned mkcert for $arch" >&2; exit 1 ;; \
    esac \
 && mkdir -p /opt/factory \
 && curl -fsSL -o /opt/factory/mkcert \
      "https://github.com/FiloSottile/mkcert/releases/download/v1.4.4/mkcert-v1.4.4-linux-$arch" \
 && echo "$sha  /opt/factory/mkcert" | sha256sum -c - \
 && chmod 755 /opt/factory/mkcert
# mkcert installs its CA where TRUST_STORES says, every store when it's unset. The sandbox's system store is read-only,
# so mkcert fails there and the dev server never starts. nss names only a browser's own store, which mkcert skips when
# there is none: the certificate is made either way, and a factory browser spec ignores who signed it.
ENV TRUST_STORES=nss

# Redis must carry the 2025 Lua fixes (CVE-2025-49844, -46817, -46818, -46819; DSA-6020-1): EVAL stays
# enabled for projects that script Redis. Debian backports them without changing 7.0.15, so compare the package.
RUN dpkg --compare-versions "$(dpkg-query -W -f '${Version}' redis-server)" ge '5:7.0.15-1~deb12u6' \
 || { echo "redis-server predates the Lua CVE fixes (DSA-6020-1)" >&2; exit 1; }
# pgvector 0.8 (halfvec, sparsevec, iterative index scans): the floor for a project that uses them.
RUN dpkg --compare-versions "$(dpkg-query -W -f '${Version}' postgresql-18-pgvector)" ge '0.8.0' \
 || { echo "postgresql-18-pgvector predates 0.8" >&2; exit 1; }

RUN node --version && npm --version && pnpm --version && python3 --version && gh --version && jq --version \
 && bwrap --version && socat -V | head -2 && /opt/factory/mkcert -version \
 && /usr/lib/postgresql/18/bin/postgres --version && redis-server --version && pgbouncer --version
