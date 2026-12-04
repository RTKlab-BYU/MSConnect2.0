#!/usr/bin/env bash
set -euo pipefail
exec "$(dirname "$0")/setup-offline-acquisition-agent.sh" "$@"
