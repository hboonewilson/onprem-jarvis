#!/bin/sh
# Install the onprem-jarvis plug-in into an Obsidian vault on this Mac or Linux box.
#
#   sh install.sh                 # pick from the vaults Obsidian knows
#   sh install.sh ~/path/to/vault
#
# Run it from the folder holding main.js, manifest.json and styles.css (the
# package `npm run package` builds, as Taildropped). Re-run to update; then
# reload Obsidian or toggle the plug-in off and on.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
for file in main.js manifest.json styles.css; do
  [ -f "$here/$file" ] || { echo "Missing $file next to install.sh." >&2; exit 1; }
done

if [ $# -ge 1 ]; then
  vault=$1
else
  # Obsidian lists every vault it has opened, as "path":"..." entries.
  for config in "$HOME/Library/Application Support/obsidian/obsidian.json" "$HOME/.config/obsidian/obsidian.json"; do
    [ -f "$config" ] && break
  done
  [ -f "$config" ] || { echo "No Obsidian vault list found; pass the vault path." >&2; exit 1; }
  vaults=$(grep -o '"path":"[^"]*"' "$config" | sed 's/"path":"//; s/"$//')
  [ -n "$vaults" ] || { echo "Obsidian lists no vaults; pass the vault path." >&2; exit 1; }
  echo "$vaults" | nl -w2 -s') '
  printf 'Install into which vault? [1] '
  read -r choice
  vault=$(echo "$vaults" | sed -n "${choice:-1}p")
fi

[ -d "$vault/.obsidian" ] || { echo "$vault is not an Obsidian vault (no .obsidian)." >&2; exit 1; }
target="$vault/.obsidian/plugins/onprem-jarvis-voice"
mkdir -p "$target"
cp "$here/main.js" "$here/manifest.json" "$here/styles.css" "$target/"
echo "Installed into $target."
echo "In Obsidian: Settings > Community plugins > enable onprem-jarvis, then set its Bridge URL."
