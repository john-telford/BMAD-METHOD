#!/usr/bin/env bash
# Install the learning-loop overlay into a BMad project.
# Usage: overlays/learning-loop/install.sh /path/to/project [--force]
#
#   custom/   -> _bmad/custom/     skill overrides; rules.toml is appended to an existing one
#   learning/ -> _bmad/learning/   the loop's script, coach procedure and seed state
#
# Existing files are skipped unless --force. Even with --force, answer-key.toml and
# lessons.md are never overwritten: they hold the project's accumulated learning.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
project="${1:-}"
force="${2:-}"
marker="learning-loop overlay (begin)"

if [[ -z "$project" || ! -d "$project/_bmad" ]]; then
  echo "usage: $0 /path/to/project [--force]  (the project must already have _bmad/; run 'bmad setup' first)" >&2
  exit 2
fi

skipped=()
install_tree() {
  local src="$1" dest="$2"
  while IFS= read -r -d '' file; do
    local rel="${file#"$src"/}" target="$dest/${file#"$src"/}"
    case "$rel" in
      rules.toml)
        if [[ -e "$target" ]]; then
          if grep -qF "$marker" "$target"; then
            skipped+=("${dest##*/}/$rel (learning-loop rules already present)")
          else
            cat "$file" >> "$target"
            echo "appended learning-loop rules to ${dest##*/}/$rel"
          fi
          continue
        fi
        ;;
      answer-key.toml | lessons.md)
        if [[ -e "$target" ]]; then
          skipped+=("${dest##*/}/$rel (holds project learning; never overwritten)")
          continue
        fi
        ;;
      *)
        if [[ -e "$target" && "$force" != "--force" ]]; then
          skipped+=("${dest##*/}/$rel")
          continue
        fi
        ;;
    esac
    mkdir -p "$(dirname "$target")"
    cp "$file" "$target"
    echo "installed ${dest##*/}/$rel"
  done < <(find "$src" -type f ! -name '*.pyc' -print0 | sort -z)
}

install_tree "$here/custom" "$project/_bmad/custom"
install_tree "$here/learning" "$project/_bmad/learning"

if ((${#skipped[@]})); then
  echo "skipped (merge by hand or re-run with --force):"
  printf '  %s\n' "${skipped[@]}"
fi
