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
ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
ARG PIP_TRUSTED_HOST=mirrors.aliyun.com

USER root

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
        -r /tmp/requirements-enhanced.txt
