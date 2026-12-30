#!/usr/bin/env bash
set -euo pipefail
ulimit -c 0
exec "${PYTHON:-python3}" "$(dirname "${BASH_SOURCE[0]}")/bench.py" "$@"
