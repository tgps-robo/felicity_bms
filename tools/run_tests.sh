#!/bin/sh
set -eu
SOURCE=$(cd "$(dirname "$0")/.." && pwd)
RUN=$(mktemp -d /tmp/felicity-bms-run.XXXXXX)
cp -R "$SOURCE/custom_components" "$SOURCE/tests" "$SOURCE/tests_ha" "$SOURCE/pyproject.toml" "$RUN/"
cd "$RUN"
echo "Test workspace: $RUN"
PY=/tmp/felicity-bms-ha-test/venv/bin/python
/tmp/felicity-bms-ha-test/venv/bin/ruff check custom_components tests tests_ha
"$PY" -m pytest tests_ha -q --timeout=30 --cov=custom_components.felicity_bms --cov-report=term-missing
"$PY" -m unittest discover -s tests -v
"$PY" -m compileall -q custom_components
