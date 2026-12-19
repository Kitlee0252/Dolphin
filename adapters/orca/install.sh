#!/usr/bin/env bash
# Install Dolphin from this repo into an Orca bot home, one way: repo -> home.
#
#   adapters/orca/install.sh [--home DIR] [--check]
#
# Managed (overwritten): SOUL.md, skills/dolphin-*/, .claude/hooks/, .claude/settings.json.
# Created only when missing, never overwritten: data/ (the captain's private master store).
# Never touched: AGENTS.md, CLAUDE.md, bot.json (Orca's), MEMORY.md, memory/.
# --check renders into a scratch folder and reports drift without changing the home.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
HOME_DIR="${DOLPHIN_HOME:-$HOME/.orca/bots/bot}"
CHECK=0
while [ $# -gt 0 ]; do
  case "$1" in
    --home) HOME_DIR="$2"; shift 2 ;;
    --check) CHECK=1; shift ;;
    *) echo "usage: install.sh [--home DIR] [--check]" >&2; exit 2 ;;
  esac
done

if [ ! -f "$HOME_DIR/bot.json" ]; then
  echo "not an Orca bot home (no bot.json): $HOME_DIR" >&2
  exit 1
fi
HOME_DIR="$(cd "$HOME_DIR" && pwd -P)"
HOOKS="$HOME_DIR/.claude/hooks"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

# Render everything the home should contain into STAGE.
{
  cat "$REPO/core/SOUL.md"
  cat "$REPO/adapters/orca/SOUL.orca.md"
  printf '\n<!-- Installed from the Dolphin repo by adapters/orca/install.sh. Edit the repo, not this file. -->\n'
} > "$STAGE/SOUL.md"

mkdir -p "$STAGE/skills"
for skill in "$REPO"/core/skills/*/; do
  name="$(basename "$skill")"
  case "$name" in
    dolphin-*) ;;
    *) echo "skill folder must be named dolphin-*: core/skills/$name" >&2; exit 1 ;;
  esac
  if [ ! -f "$skill/SKILL.md" ]; then
    echo "skill without SKILL.md: core/skills/$name" >&2
    exit 1
  fi
  cp -R "${skill%/}" "$STAGE/skills/$name"
done

mkdir -p "$STAGE/.claude/hooks"
cp "$REPO/adapters/orca/hooks/guard.py" "$STAGE/.claude/hooks/guard.py"
cp "$REPO/scripts/brief_check.py" "$STAGE/.claude/hooks/brief_check.py"
sed "s#@HOOKS@#$HOOKS#g" "$REPO/adapters/orca/settings.json" > "$STAGE/.claude/settings.json"

drift() {
  local found=0
  for file in SOUL.md .claude/settings.json .claude/hooks/guard.py .claude/hooks/brief_check.py; do
    if ! cmp -s "$STAGE/$file" "$HOME_DIR/$file"; then
      echo "drift: $file"
      found=1
    fi
  done
  for skill in "$STAGE"/skills/*/; do
    name="$(basename "$skill")"
    if ! diff -rq "$skill" "$HOME_DIR/skills/$name" >/dev/null 2>&1; then
      echo "drift: skills/$name"
      found=1
    fi
  done
  for installed in "$HOME_DIR"/skills/dolphin-*/; do
    [ -d "$installed" ] || continue
    name="$(basename "$installed")"
    if [ ! -d "$STAGE/skills/$name" ]; then
      echo "drift: skills/$name is no longer in the repo"
      found=1
    fi
  done
  return $found
}

if [ "$CHECK" = 1 ]; then
  if drift; then
    echo "in sync: $HOME_DIR"
    exit 0
  fi
  exit 1
fi

# Refuse to overwrite Claude settings Dolphin did not install.
if [ -f "$HOME_DIR/.claude/settings.json" ] && [ ! -f "$HOOKS/.dolphin-installed" ]; then
  echo "refusing to replace $HOME_DIR/.claude/settings.json: it was not installed by Dolphin" >&2
  exit 1
fi

cp "$STAGE/SOUL.md" "$HOME_DIR/SOUL.md"
mkdir -p "$HOME_DIR/skills"
for installed in "$HOME_DIR"/skills/dolphin-*/; do
  [ -d "$installed" ] || continue
  rm -rf "$installed"
done
cp -R "$STAGE"/skills/. "$HOME_DIR/skills/"
mkdir -p "$HOOKS"
cp "$STAGE/.claude/hooks/guard.py" "$STAGE/.claude/hooks/brief_check.py" "$HOOKS/"
cp "$STAGE/.claude/settings.json" "$HOME_DIR/.claude/settings.json"

mkdir -p "$HOME_DIR/data/briefs"
for template in "$REPO"/core/data-skeleton/*.md; do
  target="$HOME_DIR/data/$(basename "$template")"
  [ -e "$target" ] || cp "$template" "$target"
done

commit="$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown)"
if [ -n "$(git -C "$REPO" status --porcelain 2>/dev/null)" ]; then
  commit="$commit+uncommitted"
fi
printf 'repo=%s\ncommit=%s\n' "$REPO" "$commit" > "$HOOKS/.dolphin-installed"

drift >/dev/null || { echo "install finished but the home still drifts from the repo" >&2; exit 1; }
echo "installed Dolphin ($commit) into $HOME_DIR"
