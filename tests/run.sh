#!/bin/sh
# omse-ai's tests (a few minutes).  PY=/path/to/python3 ./tests/run.sh to choose a Python.
cd "$(dirname "$0")/.." || exit 1
if [ ! -f "${OMSE_AI_ROMS:-roms}/48.rom" ]; then
    echo "There's no 48.rom in ${OMSE_AI_ROMS:-roms} yet, and most of the tests are of what the ROM does with the machine."
    echo "README.md, \"Bring your own ROMs\", says where to get it. Then run this again."
    exit 1
fi
exec "${PY:-python3}" -m unittest discover -s tests -v "$@"
