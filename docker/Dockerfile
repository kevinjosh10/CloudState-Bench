FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TF_IN_AUTOMATION=1 \
    TF_PLUGIN_CACHE_DIR=/opt/tf-plugin-cache

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    git \
    unzip \
    && rm -rf /var/lib/apt/lists/*

# Install OpenTofu
ARG OPENTOFU_VERSION=1.9.0
RUN curl -fsSL "https://github.com/opentofu/opentofu/releases/download/v${OPENTOFU_VERSION}/tofu_${OPENTOFU_VERSION}_linux_amd64.zip" -o /tmp/tofu.zip \
    && unzip /tmp/tofu.zip -d /usr/local/bin tofu \
    && chmod +x /usr/local/bin/tofu \
    && rm -f /tmp/tofu.zip

WORKDIR /workspace
COPY pyproject.toml README.md LICENSE ./
COPY src/ ./src/
COPY tasks_public/ ./tasks_public/
COPY tests/ ./tests/

RUN mkdir -p /opt/tf-plugin-cache \
    && pip install --no-cache-dir ".[sandbox]"

ENTRYPOINT ["cloudstate-bench"]
CMD ["--help"]
