# Throwaway workstation: real Claude Code + ccfg installed the way the OS package will install it.
FROM node:22-bookworm-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends tmux ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
RUN npm install -g @anthropic-ai/claude-code

# ccfg into its own venv, exposed in /usr/bin like the .deb would.
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
COPY ccfg /src/ccfg
RUN uv venv /opt/ccfg --python 3.12 && uv pip install --python /opt/ccfg/bin/python /src/ccfg \
    && ln -s /opt/ccfg/bin/ccfg /usr/bin/ccfg && ln -s /opt/ccfg/bin/ccfg-policy /usr/bin/ccfg-policy

COPY deploy/client/linux/managed-settings.json /etc/claude-code/managed-settings.json
RUN mkdir -p /etc/ccfg && printf 'server_url = "http://localhost:8000"\n' > /etc/ccfg/config.toml

RUN useradd -m dev && mkdir /work && chown dev /work
USER dev
WORKDIR /work
