#!/bin/sh
# Create the synthetic repository for this example in a new directory.
# Usage: sh make-repo.sh /path/to/new/dir   (the directory must not exist yet)
set -eu
[ $# -eq 1 ] || { echo "usage: sh make-repo.sh DIR" >&2; exit 2; }
[ ! -e "$1" ] || { echo "refusing to overwrite $1" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
cp -R "$here/fixture/." "$1/"
cd "$1"
git init -q -b main
git -c user.name=example -c user.email=example@example.invalid add -A
git -c user.name=example -c user.email=example@example.invalid commit -q -m "Initial commit: add() has a bug"
echo "Repository ready at $1 (base commit: $(git rev-parse --short HEAD))"
