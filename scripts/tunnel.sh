#!/usr/bin/env bash
# 把远程 GPU 服务器上的模型服务（vLLM 8000 / ASR 8001 / TTS 8802 / Embedding 8003）转发到本机
set -euo pipefail

if [[ -z "${SHIYU_GPU_HOST:-}" ]]; then
  echo "请先设置环境变量 SHIYU_GPU_HOST（GPU 服务器地址），例如：export SHIYU_GPU_HOST=192.168.1.10" >&2
  exit 1
fi
HOST="$SHIYU_GPU_HOST"
PORT="${SHIYU_GPU_SSH_PORT:-22}"
USER_NAME="${SHIYU_GPU_USER:-root}"

ensure_tunnel() {
  local local_port="$1" remote_port="$2"
  if pgrep -f "ssh -fN.*-L 127.0.0.1:${local_port}:127.0.0.1:${remote_port}.*${HOST}" >/dev/null 2>&1; then
    echo "tunnel already up: 127.0.0.1:${local_port} -> ${HOST}:${remote_port}"
    return 0
  fi
  ssh -fN \
    -o BatchMode=yes \
    -o ExitOnForwardFailure=yes \
    -o ServerAliveInterval=60 \
    -o ServerAliveCountMax=3 \
    -p "$PORT" \
    -L "127.0.0.1:${local_port}:127.0.0.1:${remote_port}" \
    "${USER_NAME}@${HOST}"
  echo "tunnel up: 127.0.0.1:${local_port} -> ${HOST}:${remote_port}"
}

ensure_tunnel 8000 8000   # LLM（vLLM）
ensure_tunnel 8001 8001   # ASR（语音转写）
ensure_tunnel 8802 8802   # TTS（OpenAI 兼容桥接）
ensure_tunnel 8003 8003   # Embedding（bge-small-zh，CPU）
