# Factory job image: the container every factory job runs in (F4), for the node-firebase profile.
# Tooling only; project dependencies are installed by the jobs that need them.
# Node 22 with pnpm 10 (a pnpm workspace of TypeScript packages), and the test services such a stack's suites use: the
# Firestore and Storage emulators (firebase-tools and Java 21, with both emulator JARs cached in the image, so they
# start with no network). The factory's own steps are Python, so Python 3.12 is here too.
# Built and pushed to GHCR by .github/workflows/factory-image.yml.
FROM node:22-bookworm-slim AS node

# The factory's own steps are Python, and some call /usr/local/bin/python3 by path.
FROM python:3.12-slim-bookworm

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
# pnpm as a plain package, not corepack (which keeps its downloads under HOME). A project's
# packageManager pin may name another version: install.sh runs pnpm with network, so pnpm fetches it.
RUN npm install -g --no-audit --no-fund --loglevel=error pnpm@10.30.0

# bubblewrap/socat: Claude Code's Bash sandbox (process namespace and network proxy), and the emulators' own view
# (test-services.sh). iproute2: its fail-closed check of what listens where. make: a workspace's tests may run `make -n`
# (a package's deploy targets, say). curl/unzip: the action installs Claude Code (install.sh) and Bun (zip) each run.
# Temurin 21 (Adoptium's signed apt repository): bookworm ships OpenJDK 17, and firebase-tools refuses Java below 21.
# No git-lfs: the job moves commits as a git bundle and never pushes LFS objects, so a clean filter would write pointers
# whose content never uploads.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      bash bubblewrap ca-certificates curl git gnupg iproute2 jq make netcat-openbsd openssh-client procps socat unzip \
 && install -d -m 755 /etc/apt/keyrings \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && curl -fsSL https://packages.adoptium.net/artifactory/api/gpg/key/public \
      | gpg --dearmor -o /etc/apt/keyrings/adoptium.gpg \
 && echo "deb [signed-by=/etc/apt/keyrings/adoptium.gpg] https://packages.adoptium.net/artifactory/deb bookworm main" \
      > /etc/apt/sources.list.d/adoptium.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends gh pgbouncer temurin-21-jre \
 && rm -rf /var/lib/apt/lists/*

# firebase-tools, global and root-owned: the emulators run this copy, never one in the workspace's node_modules (a
# long-lived Node process lazy-loads modules, and the agent can rewrite the workspace). Pinned to the version the
# project's lockfile pins; verify probe warns when they differ.
# Both emulator JARs are fetched now and verified by firebase-tools's own checksums, root-owned and read-only. One
# `setup:emulators` once left no JAR behind without failing, so each is checked.
ENV FIREBASE_EMULATORS_PATH=/opt/firebase-emulators
RUN npm install -g --no-audit --no-fund --loglevel=error firebase-tools@15.22.4 \
 && firebase setup:emulators:firestore \
 && firebase setup:emulators:storage \
 && ls "$FIREBASE_EMULATORS_PATH"/cloud-firestore-emulator-v*.jar "$FIREBASE_EMULATORS_PATH"/cloud-storage-rules-runtime-v*.jar \
 && chmod -R a+rX,go-w "$FIREBASE_EMULATORS_PATH" \
 && rm -rf /root/.cache/firebase /root/.config /root/.npm

# Typesense, for a project whose browser harness starts a search server inside the sandbox command (the pilot
# project's factory Playwright config starts the binary TYPESENSE_BIN names). Before z-sdlc 5.0.0 the fixtures job
# fetched it each run; the stages' sandbox reaches only the package registries, so the image carries it now, pinned to
# the tarball's sha256 (Typesense publishes none), root-owned and read-only like the emulators. linux-amd64 only: the
# factory's runners are. A project that runs no Typesense never starts it.
ARG TYPESENSE_VERSION=30.2
ARG TYPESENSE_LINUX_AMD64_SHA256=cd791605e7c6cc7be457794f534cd4b9f9d361781adb10e40020efc22840ebc3
ENV TYPESENSE_BIN=/opt/typesense/typesense-server
RUN test "$(dpkg --print-architecture)" = amd64 \
 && curl -fsSL --retry 3 -o /tmp/typesense.tgz \
      "https://dl.typesense.org/releases/${TYPESENSE_VERSION}/typesense-server-${TYPESENSE_VERSION}-linux-amd64.tar.gz" \
 && echo "${TYPESENSE_LINUX_AMD64_SHA256}  /tmp/typesense.tgz" | sha256sum -c - \
 && install -d -m 755 /opt/typesense \
 && tar -xzf /tmp/typesense.tgz -C /opt/typesense typesense-server \
 && chown root:root "$TYPESENSE_BIN" && chmod 755 "$TYPESENSE_BIN" \
 && rm /tmp/typesense.tgz

# The emulators' own user: test-services.sh runs them as this uid, in a view where it can write only its home. Its
# home is the emulators' HOME and TMPDIR.
RUN useradd --system --uid 1500 --home-dir /var/lib/firebase-emu --create-home --shell /usr/sbin/nologin firebase-emu \
 && chmod 700 /var/lib/firebase-emu

RUN node --version && npm --version && pnpm --version && python3 --version \
 && gh --version && jq --version && bwrap --version && socat -V | head -2 && ss -V \
 && java -version 2>&1 | head -1 && firebase --version && test -x "$TYPESENSE_BIN" \
 && test "$(java -XshowSettings:properties -version 2>&1 | sed -n 's/^ *java.specification.version = //p')" = 21
