#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORKSPACE_DIR="$(cd "${ROOT_DIR}/.." && pwd)"
COSYVOICE_DIR="${COSYVOICE_DIR:-${WORKSPACE_DIR}/external/CosyVoice}"
PORT="${COSYVOICE_PORT:-50000}"
HOST_URL="http://127.0.0.1:${PORT}"
PYTHON_BIN="${COSYVOICE_PYTHON:-${COSYVOICE_DIR}/.venv-cosyvoice/bin/python}"
MODEL_DIR="${COSYVOICE_MODEL_DIR:-${COSYVOICE_DIR}/pretrained_models/CosyVoice-300M-Instruct}"
LOG_DIR="${COSYVOICE_DIR}/logs"
LOG_FILE="${LOG_DIR}/cosyvoice_fastapi.launchd.log"
ERR_LOG_FILE="${LOG_DIR}/cosyvoice_fastapi.launchd.err.log"
LABEL="${COSYVOICE_LAUNCHD_LABEL:-com.pipi.cosyvoice.fastapi}"
PLIST="${COSYVOICE_PLIST:-${HOME}/Library/LaunchAgents/${LABEL}.plist}"

if [ ! -x "${PYTHON_BIN}" ]; then
  echo "Missing CosyVoice env: ${PYTHON_BIN}" >&2
  exit 1
fi

if [ ! -f "${MODEL_DIR}/cosyvoice.yaml" ]; then
  echo "Missing CosyVoice model: ${MODEL_DIR}" >&2
  exit 1
fi

if curl -fsS "${HOST_URL}/docs" >/dev/null 2>&1; then
  echo "CosyVoice FastAPI is already running at ${HOST_URL}"
  exit 0
fi

mkdir -p "${LOG_DIR}"

if [ ! -f "${PLIST}" ]; then
  echo "Missing LaunchAgent plist: ${PLIST}" >&2
  echo "Create it once at ${PLIST}, or set COSYVOICE_PLIST to an existing plist." >&2
  exit 1
fi

UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}" "${PLIST}" >/dev/null 2>&1 || true
launchctl bootstrap "gui/${UID_NUM}" "${PLIST}"
launchctl kickstart -k "gui/${UID_NUM}/${LABEL}"
echo "Starting CosyVoice FastAPI at ${HOST_URL} via LaunchAgent ${LABEL}"

for _ in $(seq 1 90); do
  if curl -fsS "${HOST_URL}/docs" >/dev/null 2>&1; then
    echo "CosyVoice FastAPI is ready. Log: ${LOG_FILE}"
    exit 0
  fi
  sleep 2
done

echo "CosyVoice FastAPI did not become ready in time. Log tail:" >&2
tail -80 "${ERR_LOG_FILE}" >&2 || true
tail -80 "${LOG_FILE}" >&2 || true
exit 1
