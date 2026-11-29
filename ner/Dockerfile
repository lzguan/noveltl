FROM ghcr.io/astral-sh/uv:0.13.6-python3.15-trixie-slim AS base

ARG GNAME=newgroup
ARG UNAME=newuser
ARG UID=1000
ARG GID=1000

ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

RUN groupadd -r -g ${GID} ${GNAME} && useradd -u ${UID} -ms /bin/bash ${UNAME} -g ${GNAME}
USER ${UNAME}
WORKDIR /home/${UNAME}/ner
COPY --chown=${UNAME}:${GNAME} pyproject.toml uv.lock README.md ./

FROM base AS ner-api
RUN --mount=type=cache,target=/home/${UNAME}/.cache/uv,uid=${UID},gid=${GID} uv sync --locked --no-default-groups --no-install-project
COPY --chown=${UNAME}:${GNAME} . .
RUN --mount=type=cache,target=/home/${UNAME}/.cache/uv,uid=${UID},gid=${GID} uv sync --locked --no-default-groups

EXPOSE 8002

CMD ["uv", "run", "--no-sync", "uvicorn", "ner.main:app", "--host", "0.0.0.0", "--port", "8002"]

FROM base AS ner-worker
RUN --mount=type=cache,target=/home/${UNAME}/.cache/uv,uid=${UID},gid=${GID} uv sync --locked --no-default-groups --group ml --no-install-project
COPY --chown=${UNAME}:${GNAME} . .
RUN --mount=type=cache,target=/home/${UNAME}/.cache/uv,uid=${UID},gid=${GID} uv sync --locked --no-default-groups --group ml

ARG CLUENER_REVISION=cddd8fc233e373855a8c0a7f4b7eb83acb686a2b
RUN uv run --no-sync hf download \
      uer/roberta-base-finetuned-cluener2020-chinese \
      config.json \
      pytorch_model.bin \
      special_tokens_map.json \
      tokenizer_config.json \
      vocab.txt \
      --revision ${CLUENER_REVISION}

CMD ["uv", "run", "--no-sync", "ner-worker"]
