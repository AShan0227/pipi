#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKSPACE_DIR="$(cd "${ROOT_DIR}/.." && pwd)"
TARGET_DIR="${WORKSPACE_DIR}/external/CosyVoice"

if [ -d "${TARGET_DIR}/.git" ]; then
  echo "CosyVoice already exists: ${TARGET_DIR}"
else
  mkdir -p "$(dirname "${TARGET_DIR}")"
  git clone https://github.com/FunAudioLLM/CosyVoice.git "${TARGET_DIR}"
fi

cat <<MSG

Next steps:
1. Open ${TARGET_DIR}
2. Create a dedicated Python 3.10 environment and install dependencies.
3. Start its FastAPI server on http://127.0.0.1:50000, for example:
   .venv-cosyvoice/bin/python runtime/python/fastapi/server.py --port 50000 --model_dir pretrained_models/CosyVoice-300M-Instruct
4. Run Pipi. config/studio.yaml already uses expression.tts.engine=auto.

Pipi will use CosyVoice when the local server is available,
and fall back to edge-tts in normal mode when it is not.
MSG
