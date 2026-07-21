#!/data/data/com.termux/files/usr/bin/bash
set -eu

PROJECT_ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
SOURCE_SKILLS="/data/data/com.termux/files/home/.codex/skills"
PROJECT_SKILLS="$PROJECT_ROOT/skills"
DEST_SKILLS="$PROJECT_ROOT/runtime/.codex/skills"
STAGING_ROOT="$PROJECT_ROOT/runtime/import-staging"
mkdir -p "$DEST_SKILLS" "$STAGING_ROOT"

project_synced=0
for source_skill in "$PROJECT_SKILLS"/*; do
  [ -d "$source_skill" ] || continue
  skill_name="${source_skill##*/}"
  [ -f "$source_skill/SKILL.md" ] || continue
  stage="$STAGING_ROOT/project-$skill_name.$$"
  destination="$DEST_SKILLS/$skill_name"
  cp -a "$source_skill" "$stage"
  [ -f "$stage/SKILL.md" ] || exit 78
  if find "$stage" -type l | grep -q .; then printf 'symlink refused in project skill: %s\n' "$skill_name" >&2; exit 78; fi
  mkdir -p "$destination"
  cp -a "$stage/." "$destination/"
  rm -rf "$stage"
  project_synced=$((project_synced + 1))
done

imported=0
skipped=0
for source_skill in "$SOURCE_SKILLS"/*; do
  [ -d "$source_skill" ] || continue
  skill_name="${source_skill##*/}"
  [ -f "$source_skill/SKILL.md" ] || continue
  destination="$DEST_SKILLS/$skill_name"
  if [ -e "$destination" ] || [ -L "$destination" ]; then skipped=$((skipped + 1)); continue; fi
  stage="$STAGING_ROOT/$skill_name.$$"
  cp -a "$source_skill" "$stage"
  [ -f "$stage/SKILL.md" ] || exit 78
  if find "$stage" -type l | grep -q .; then printf 'symlink refused in skill: %s\n' "$skill_name" >&2; exit 78; fi
  mv "$stage" "$destination"
  imported=$((imported + 1))
done
printf 'capability-sync:project=%s imported=%s skipped=%s mode=isolated-copy\n' "$project_synced" "$imported" "$skipped"
