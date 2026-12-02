# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

FROM --platform=linux/arm64 python:3.13-slim-bookworm@sha256:281d39ff02e3b389401586134ff9e6572954687822a58055ec07a60ded4e0b7f

ARG RUNNER_UID=10001
ARG RUNNER_GID=10001

LABEL org.opencontainers.image.title="NeverEndingQuest N3 Linux runner"
LABEL org.opencontainers.image.description="Owner-run N3 Linux arm64 lifecycle gate runner"
LABEL neq.n3.linux-runner.requirements-lock-sha256="88b5fa6a3614f4c78b8a802ba5c981d6287622793aa70c84f03b9d83a397c126"

RUN set -eu; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates git lsof; \
    test -x /usr/bin/lsof; \
    rm -rf /var/lib/apt/lists/*

RUN set -eu; \
    groupadd --gid "${RUNNER_GID}" neq; \
    useradd --uid "${RUNNER_UID}" --gid neq --create-home --shell /usr/sbin/nologin neq
RUN mkdir -p /run/n3-control && chown neq:neq /run/n3-control

RUN mkdir -p /opt/n3
COPY requirements-lock.txt /opt/n3/requirements-lock.txt

RUN set -eu; \
    mkdir -p /opt/n3-build; \
    printf '%s  %s\n' "88b5fa6a3614f4c78b8a802ba5c981d6287622793aa70c84f03b9d83a397c126" /opt/n3/requirements-lock.txt \
        | sha256sum --check --status; \
    python3 -m venv /opt/neq-venv; \
    /opt/neq-venv/bin/python -m pip install --no-cache-dir -r /opt/n3/requirements-lock.txt; \
    /opt/neq-venv/bin/python -m pip freeze > /opt/n3-build/pip-freeze.txt; \
    freeze_sha256="$(sha256sum /opt/n3-build/pip-freeze.txt | cut -d ' ' -f 1)"; \
    dpkg-query -W -f='${binary:Package}=${Version}\n' | LC_ALL=C sort > /opt/n3-build/dpkg-packages.txt; \
    python3 -c 'import json, pathlib, sys; json.dump({"requirements_lock_sha256": sys.argv[1], "pip_freeze_sha256": sys.argv[2], "dpkg_packages": pathlib.Path(sys.argv[3]).read_text(encoding="utf-8").splitlines()}, sys.stdout, sort_keys=True, separators=(",", ":")); sys.stdout.write("\n")' \
        "88b5fa6a3614f4c78b8a802ba5c981d6287622793aa70c84f03b9d83a397c126" "${freeze_sha256}" /opt/n3-build/dpkg-packages.txt \
        > /opt/image-manifest.json; \
    chmod 0644 /opt/image-manifest.json; \
    rm -rf /opt/n3-build

RUN mkdir -p /opt/n3 && chmod 0755 /opt/n3
COPY scripts/n3_linux_leg/container_entrypoint.sh /opt/n3/entrypoint.sh
RUN chmod 0755 /opt/n3/entrypoint.sh

WORKDIR /workspace
USER neq:neq
ENTRYPOINT ["/opt/n3/entrypoint.sh"]
