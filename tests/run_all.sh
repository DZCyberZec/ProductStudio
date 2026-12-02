#!/bin/sh
# Deterministic tests only: no model calls, no network. HOME and PRODUCTDEV_STATE point to a temporary folder.
# Needs the `jsonschema` package (pip install jsonschema): ops/ imports it.
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd -P)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
export HOME="$TMP/home" PRODUCTDEV_STATE="$TMP/state" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$HOME"
PY=${PYTHON:-python3}
cd "$ROOT" || exit 1
rc=0
for suite in "ops ops" "dev dev" "tests tests"; do
  set -- $suite
  echo "== $1 =="
  "$PY" -m unittest discover -s "$ROOT/$2" -p 'test_*.py' || rc=1
done
exit $rc
