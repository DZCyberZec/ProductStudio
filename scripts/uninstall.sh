#!/bin/sh
# Remove ONLY the symlinks recorded by install.sh in .install-manifest, and only if they still point
# where they were created. Usage: scripts/uninstall.sh [--dry-run]
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd -P)
MANIFEST="$ROOT/.install-manifest"
DRY=0
case "${1:-}" in
  --dry-run) DRY=1 ;;
  "") ;;
  -h|--help) sed -n '2,3p' "$0"; exit 0 ;;
  *) echo "error: unknown option $1" >&2; exit 2 ;;
esac

[ -f "$MANIFEST" ] || { echo "nothing to do: $MANIFEST not found"; exit 0; }
KEEP=$(mktemp)
trap 'rm -f "$KEEP"' EXIT
while IFS='	' read -r link target; do
  [ -n "$link" ] || continue
  if [ -L "$link" ] && [ "$(readlink "$link")" = "$target" ]; then
    if [ "$DRY" -eq 1 ]; then echo "[dry-run] rm $link"; printf '%s\t%s\n' "$link" "$target" >> "$KEEP"
    else rm "$link"; echo "removed $link"; fi
  else
    echo "skipped $link (missing or no longer points to $target)"
  fi
done < "$MANIFEST"
if [ "$DRY" -eq 0 ]; then rm -f "$MANIFEST"; fi
