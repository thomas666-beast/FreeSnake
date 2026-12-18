#!/bin/sh
# Install the packed Hyphae program (Linux, FreeBSD, OpenBSD). Nothing is downloaded.
#
#   ./install.sh                     for you only:   ~/.local
#   sudo ./install.sh /usr/local     for everybody
#
# It makes:
#   <prefix>/lib/hyphae/                   the program (a copy of the Hyphae folder next to this script)
#   <prefix>/bin/hyphae, hyphae-radio ...  the commands
#   <prefix>/share/applications/hyphae*.desktop, <prefix>/share/icons/hicolor/.../hyphae*.png
# and lists every file in <prefix>/lib/hyphae/installed.txt for ./uninstall.sh.
# Your own files (keys, settings, logs) are in ~/.config/hyphae and are never touched.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
prefix=${1:-${PREFIX:-$HOME/.local}}
lib="$prefix/lib/hyphae"
bin="$prefix/bin"
apps="$prefix/share/applications"
icons="$prefix/share/icons/hicolor"

[ -x "$here/Hyphae/Hyphae" ] || { echo "Hyphae/Hyphae not found next to install.sh" >&2; exit 1; }

if [ -d "$lib" ]; then
    echo "Removing the old program in $lib"
    "$here/uninstall.sh" "$prefix" >/dev/null
fi

mkdir -p "$lib" "$bin" "$apps"
cp -R "$here/Hyphae/." "$lib/"
manifest="$lib/installed.txt"
: > "$manifest"

# name   key     title           comment
while IFS='|' read -r name key title comment; do
    [ -n "$name" ] || continue
    if [ "$key" = hyphae ]; then run="\"$lib/Hyphae\" \"\$@\""; class=Hyphae; else run="\"$lib/Hyphae\" --run $key \"\$@\""; class="Hyphae-$key"; fi
    printf '#!/bin/sh\nexec %s\n' "$run" > "$bin/$name"
    chmod 755 "$bin/$name"
    echo "$bin/$name" >> "$manifest"
    icon=$name
    cat > "$apps/$name.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=$title
Comment=$comment
Exec=$bin/$name
Icon=$icon
Terminal=false
Categories=Network;P2P;
StartupWMClass=$class
EOF
    echo "$apps/$name.desktop" >> "$manifest"
    for size in 16 24 32 48 64 128 256 512; do
        picture="$here/icons/$key/$size.png"
        [ -f "$picture" ] || continue
        mkdir -p "$icons/${size}x${size}/apps"
        cp "$picture" "$icons/${size}x${size}/apps/$icon.png"
        echo "$icons/${size}x${size}/apps/$icon.png" >> "$manifest"
    done
done < "$here/apps.txt"

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$apps" || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t -f "$icons" || true

echo "Installed in $lib"
case ":$PATH:" in
    *":$bin:"*) echo "Start the menu with: hyphae" ;;
    *) echo "Start the menu with: $bin/hyphae   ($bin is not in your PATH)" ;;
esac
