# The enclave: one image with the server and the model runtime, because a Confidential Space VM runs one container.
#
#   docker build -f deploy/Dockerfile -t scorewitness-enclave .
#
# Everything is pinned by digest. The digest of the result is what both sides approve.

FROM ghcr.io/astral-sh/uv:0.9@sha256:538e0b39736e7feae937a65983e49d2ab75e1559d35041f9878b7b7e51de91e4 AS uv

FROM ghcr.io/ggml-org/llama.cpp:server@sha256:78a923e719db95803ffc5d1ab7f2c34e75eaebf12aad0d22e4eeb2ecc6d1c97c AS runtime

FROM runtime AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/bin/python3 UV_PROJECT_ENVIRONMENT=/opt/scorewitness
WORKDIR /src
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --extra server --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --extra server --no-editable

FROM runtime
COPY --from=build /opt/scorewitness /opt/scorewitness
RUN mkdir -m 1777 /work /opened
ENV PATH=/opt/scorewitness/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SCOREWITNESS_ENCLAVE_PLATFORM=confidential_space \
    SCOREWITNESS_ENCLAVE_INCOMING=/work/incoming \
    SCOREWITNESS_ENCLAVE_OPENED=/opened/model

# What the operator of the VM may change: the size of the models, and nothing else. Any other setting could point the
# enclave at another program or another platform, and the digest of the image wouldn't show it.
LABEL "tee.launch_policy.allow_env_override"="SCOREWITNESS_ENCLAVE_MAX_MODEL_MB" \
      "tee.launch_policy.allow_cmd_override"="false" \
      "tee.launch_policy.allow_mount_destinations"="/opened" \
      "tee.launch_policy.log_redirect"="debugonly" \
      "org.opencontainers.image.source"="https://github.com/guy32807/scorewitness" \
      "org.opencontainers.image.licenses"="Apache-2.0"

# No USER here: in Confidential Space, only root can reach the socket that gives out evidence. Compose and Kubernetes
# start the same image as a normal user.
WORKDIR /work
EXPOSE 8080
ENTRYPOINT []
CMD ["uvicorn", "--factory", "scorewitness.entrypoints.http.enclave:from_environment", "--host", "0.0.0.0", "--port", "8080", "--no-access-log", "--no-server-header"]
