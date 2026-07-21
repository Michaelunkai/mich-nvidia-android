#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

PROJECT_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
SOURCE="$PROJECT_ROOT/web/nvidia-autonomy-progress.js"
FRONTEND_DIST="$PROJECT_ROOT/vendor/nvidia-frontier-src/dist"
PACKAGE_ROOT="$PROJECT_ROOT/vendor/codexapp-native-npm/node_modules/codexapp"
DIST_ROOT="$PACKAGE_ROOT/dist"
PROGRESS_VERSION="3.13.0"
SCRIPT_TAG='<script src="/nvidia-autonomy-progress.js?v=3.13.0"></script>'
SCRIPT_PATTERN='<script src="/nvidia-autonomy-progress\.js[^"]*"></script>'

test -f "$SOURCE"
test -s "$FRONTEND_DIST/index.html"
dist_staging=$(mktemp -d "$PACKAGE_ROOT/.nvidia-dist.XXXXXXXX")
dist_backup=""
cleanup() {
  for temporary in "$dist_staging" "$dist_backup"; do
    [ -n "$temporary" ] || continue
    case "$temporary" in
      "$PACKAGE_ROOT"/.nvidia-dist.*|"$PACKAGE_ROOT"/.nvidia-dist-backup.*)
        test ! -e "$temporary" || find "$temporary" -depth -delete
        ;;
      *) printf 'Refusing unsafe web asset cleanup: %s\n' "$temporary" >&2 ;;
    esac
  done
}
trap cleanup EXIT INT TERM

cp -R "$FRONTEND_DIST"/. "$dist_staging"/
cp "$SOURCE" "$dist_staging/nvidia-autonomy-progress.js"
chmod 0644 "$dist_staging/nvidia-autonomy-progress.js"
INDEX="$dist_staging/index.html"

if grep -Eq "$SCRIPT_PATTERN" "$INDEX"; then
  index_staging="$dist_staging/.index.staging"
  sed -E "s|$SCRIPT_PATTERN|$SCRIPT_TAG|g" "$INDEX" > "$index_staging"
  grep -Fq "$SCRIPT_TAG" "$index_staging"
  mv "$index_staging" "$INDEX"
elif ! grep -Fq "$SCRIPT_TAG" "$INDEX"; then
  index_staging="$dist_staging/.index.staging"
  sed '0,/<script type="module"/s|<script type="module"|<script src="/nvidia-autonomy-progress.js?v=3.13.0"></script>\n<script type="module"|' "$INDEX" > "$index_staging"
  grep -Fq "$SCRIPT_TAG" "$index_staging"
  mv "$index_staging" "$INDEX"
fi
grep -Fq "$SCRIPT_TAG" "$INDEX"
cmp -s "$SOURCE" "$dist_staging/nvidia-autonomy-progress.js"

if [ -e "$DIST_ROOT" ]; then
  dist_backup=$(mktemp -d "$PACKAGE_ROOT/.nvidia-dist-backup.XXXXXXXX")
  find "$dist_backup" -depth -delete
  mv "$DIST_ROOT" "$dist_backup"
fi
if ! mv "$dist_staging" "$DIST_ROOT"; then
  [ -z "$dist_backup" ] || mv "$dist_backup" "$DIST_ROOT"
  exit 1
fi
dist_staging=""
if [ -n "$dist_backup" ]; then
  find "$dist_backup" -depth -delete
  dist_backup=""
fi
printf 'NVIDIA_WEB_ASSET_SYNCED\n'
