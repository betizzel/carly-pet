#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
data=${XDG_DATA_HOME:-"$HOME/.local/share"}
root="$data/carly-pet"
entry="$data/applications/carly-pet.desktop"
if [ "${1:-}" = --uninstall ]; then
    rm -f "$entry" "$root/linux/carly_pet.py" "$root/linux/bridge.py" "$root/linux/shortcut.py" "$root/LICENSE" \
        "$root/plugin/plugin.toml" "$root/plugin/window.luau"
    for name in CarlyPet Clover Luma Pippin; do rm -f "$root/Artwork/$name.png"; done
    rmdir "$root/linux" "$root/plugin" "$root/Artwork" "$root" 2>/dev/null || :
    echo 'Removed Carly Pet. Settings and any Tern plugin were left in place.'
    exit 0
fi
if [ "$#" -ne 0 ]; then echo 'Usage: sh linux/install.sh [--uninstall]' >&2; exit 2; fi
python3 -c 'import gi, cairo, PIL; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' || {
    echo 'Install Python 3, PyGObject, GTK 3, Pillow and Pycairo first. See README.md.' >&2
    exit 1
}
mkdir -p "$root/linux" "$root/Artwork" "$root/plugin" "$data/applications"
install -m 644 linux/carly_pet.py linux/bridge.py linux/shortcut.py "$root/linux/"
install -m 644 Artwork/CarlyPet.png Artwork/Clover.png Artwork/Pippin.png Artwork/Luma.png "$root/Artwork/"
install -m 644 plugin/plugin.toml plugin/window.luau "$root/plugin/"
install -m 644 LICENSE "$root/"
python3 - "$root" "$entry" <<'PY'
from pathlib import Path
import sys
root, entry = map(Path, sys.argv[1:])
# The Desktop Entry format has its own quoting, distinct from shell quoting.
exe = str(root / 'linux/carly_pet.py').replace('%', '%%')
for char in ('\\', '"', '$', '`'):
    exe = exe.replace(char, '\\' + char)
exe = exe.replace('\\', '\\\\')
icon = str(root / 'Artwork/CarlyPet.png').replace('\\', '\\\\')
entry.write_text(f'''[Desktop Entry]
Type=Application
Name=Carly Pet
Comment=Chat with Carly in Tern from your desktop
Exec=python3 "{exe}"
Icon={icon}
Terminal=false
Categories=Utility;
''', encoding='utf-8')
PY
echo 'Installed. Open Carly Pet from your applications menu.'
