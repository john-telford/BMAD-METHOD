#!/usr/bin/env bash
# Copy the agentic-capacity overlay into a BMad project's _bmad/custom/.
# Usage: overlays/agentic-capacity/install.sh /path/to/project [--force]
# Existing files are skipped unless --force is given; skipped files are listed so you can merge by hand.
set -euo pipefail

src="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/custom"
project="${1:-}"
force="${2:-}"

if [[ -z "$project" || ! -d "$project/_bmad" ]]; then
  echo "usage: $0 /path/to/project [--force]  (the project must already have _bmad/; run 'bmad setup' first)" >&2
  exit 2
fi

dest="$project/_bmad/custom"
skipped=()
while IFS= read -r -d '' file; do
  rel="${file#"$src"/}"
  target="$dest/$rel"
  if [[ -e "$target" && "$force" != "--force" ]]; then
    skipped+=("$rel")
    continue
  fi
  mkdir -p "$(dirname "$target")"
  cp "$file" "$target"
  echo "installed $rel"
done < <(find "$src" -type f -print0 | sort -z)

if ((${#skipped[@]})); then
  echo "skipped (already exist; merge by hand or re-run with --force):"
  printf '  %s\n' "${skipped[@]}"
fi
