#!/bin/sh
# Remove what install.sh made. Your own files in ~/.config/hyphae are kept.
#
#   ./uninstall.sh                   ~/.local
#   sudo ./uninstall.sh /usr/local
set -eu

prefix=${1:-${PREFIX:-$HOME/.local}}
lib="$prefix/lib/hyphae"
manifest="$lib/installed.txt"

if [ ! -d "$lib" ]; then
    echo "Hyphae is not installed in $prefix"
    exit 0
fi
count=0
if [ -f "$manifest" ]; then
    while IFS= read -r path; do
        if [ -n "$path" ] && [ -f "$path" ]; then rm -f "$path"; count=$((count + 1)); fi
    done < "$manifest"
fi
rm -rf "$lib"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$prefix/share/applications" || true
echo "Removed Hyphae from $prefix ($count files and the program). Your data in ~/.config/hyphae is kept."
