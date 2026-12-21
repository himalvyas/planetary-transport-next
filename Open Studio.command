#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
if [ -x "$HOME/geant4-install/bin/geant4-config" ]; then
    export PATH="$HOME/geant4-install/bin:$PATH"
fi
if ! command -v python3 >/dev/null || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    printf '%s\n' 'Python 3.10 or later is required to launch the workbench.'
    exit 1
fi
# An explicit preview or help request must never trigger a native build.
for option in "$@"; do
    case "$option" in
        --preview|--help|-h) exec python3 simulate.py studio "$@" ;;
    esac
done
if command -v cmake >/dev/null && { command -v geant4-config >/dev/null || [ -n "${Geant4_DIR:-}" ]; }; then
    printf '%s\n' 'Building the local Geant4 engine if needed. Keep this window open while using Studio.'
    exec python3 simulate.py studio "$@"
fi
printf '%s\n' 'Geant4 or CMake not found. Opening the recorded Mars example.'
exec python3 simulate.py studio --preview "$@"
