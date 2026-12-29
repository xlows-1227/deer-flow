# Custom DeerFlow sandbox image with pre-installed Python packages.
# Extends the official AIO sandbox so Browser/VNC/VSCode/MCP remain intact.
#
# Build:
#   docker build -t deer-flow-sandbox:enhanced docker/sandbox
#
# Pin a release tag for reproducibility (see agent-infra/sandbox releases).
ARG BASE_IMAGE=enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:1.11.0
FROM ${BASE_IMAGE}

USER root

# System deps: Graphviz rendering, CJK/emoji fonts for PPT and charts.
# The Python layer below installs graphviz/pydot/diagrams/plantuml, which are
# useless without these binaries and fonts.
RUN apt-get update && apt-get install -y --no-install-recommends \
    graphviz \
    fontconfig \
    fonts-noto-cjk \
    fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
ARG PIP_TRUSTED_HOST=mirrors.aliyun.com

ENV PIP_PROGRESS_BAR=off \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10 \
    CI=1

COPY requirements-base.txt /tmp/requirements-base.txt
COPY requirements-enhanced.txt /tmp/requirements-enhanced.txt
RUN pip install --no-cache-dir --progress-bar off -v \
        -i "${PIP_INDEX_URL}" --trusted-host "${PIP_TRUSTED_HOST}" \
        -r /tmp/requirements-base.txt \
    && pip install --no-cache-dir --progress-bar off -v \
        -i "${PIP_INDEX_URL}" --trusted-host "${PIP_TRUSTED_HOST}" \
        -r /tmp/requirements-enhanced.txt \
    && rm /tmp/requirements-*.txt

# Do not set USER gem here: upstream entrypoint creates the gem user at runtime.
# Leaving the image default user lets /opt/gem/run.sh bootstrap correctly.
