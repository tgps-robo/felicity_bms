#!/bin/sh
set -eu
TEST_ROOT=/tmp/felicity-bms-ha-test
mkdir -p "$TEST_ROOT"
if [ ! -x "$TEST_ROOT/bin/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh -o "$TEST_ROOT/install-uv.sh"
  UV_INSTALL_DIR="$TEST_ROOT/bin" UV_NO_MODIFY_PATH=1 sh "$TEST_ROOT/install-uv.sh"
fi
"$TEST_ROOT/bin/uv" venv --python 3.14 "$TEST_ROOT/venv"
"$TEST_ROOT/bin/uv" pip install --python "$TEST_ROOT/venv/bin/python" pytest-homeassistant-custom-component ruff
"$TEST_ROOT/venv/bin/python" -c 'import importlib.metadata as m; print("HA",m.version("homeassistant")); print("test plugin", m.version("pytest-homeassistant-custom-component"))'
