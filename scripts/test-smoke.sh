#!/usr/bin/env bash
set -euo pipefail
ROOT=$(git rev-parse --show-toplevel)
if [[ -n "${INTEGRATION_PYTHON:-}" ]]; then
  TEST_PYTHON="$INTEGRATION_PYTHON"
elif [[ -x "$ROOT/.venv-local/bin/python" ]]; then
  TEST_PYTHON="$ROOT/.venv-local/bin/python"
else
  TEST_PYTHON=$(command -v python3)
fi
exec "$TEST_PYTHON" "$ROOT/scripts/test-integration.py" --suite smoke --workers 1 "$@"
