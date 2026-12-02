#!/bin/sh
# Install the ProductStudio skills as symlinks. Creates nothing else and never overwrites.
# Usage: scripts/install.sh [--skills-dir DIR] [--dry-run]     (default DIR: $SKILLS_DIR or ~/.claude/skills)
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd -P)
MANIFEST="$ROOT/.install-manifest"
SKILLS_DIR=${SKILLS_DIR:-$HOME/.claude/skills}
DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --skills-dir) [ $# -ge 2 ] || { echo "error: --skills-dir needs a value" >&2; exit 2; }; SKILLS_DIR=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,3p' "$0"; exit 0 ;;
    *) echo "error: unknown option $1" >&2; exit 2 ;;
  esac
done
case $SKILLS_DIR in /*) ;; *) SKILLS_DIR=$(pwd -P)/$SKILLS_DIR ;; esac  # the manifest must hold an absolute path

for name in productlab productdev; do
  [ -f "$ROOT/skills/$name/SKILL.md" ] || { echo "error: $ROOT/skills/$name/SKILL.md not found" >&2; exit 1; }
  if [ -e "$SKILLS_DIR/$name" ] || [ -L "$SKILLS_DIR/$name" ]; then
    echo "error: $SKILLS_DIR/$name already exists; refusing to overwrite it. Remove it yourself or choose another --skills-dir." >&2
    exit 1
  fi
done

for name in productlab productdev; do
  if [ "$DRY" -eq 1 ]; then
    echo "[dry-run] ln -s $ROOT/skills/$name $SKILLS_DIR/$name"
  else
    mkdir -p "$SKILLS_DIR"
    ln -s "$ROOT/skills/$name" "$SKILLS_DIR/$name"
    printf '%s\t%s\n' "$SKILLS_DIR/$name" "$ROOT/skills/$name" >> "$MANIFEST"
    echo "linked $SKILLS_DIR/$name"
  fi
done

if [ "$DRY" -eq 1 ]; then echo "[dry-run] nothing written (manifest would be $MANIFEST)"; fi
echo "The skills expect: export PRODUCTSTUDIO_HOME=\"$ROOT\""
