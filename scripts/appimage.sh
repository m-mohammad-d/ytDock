#!/usr/bin/env bash
# Build the only Linux distribution format: a YTDock AppImage.
set -euo pipefail

if [ "$(uname -s)" != "Linux" ] || [ "$(uname -m)" != "x86_64" ]; then
  echo "AppImage builds require Linux x86_64." >&2
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON="${PYTHON:-python3}"
version="$("$PYTHON" scripts/build_config.py resolve-version)"
app_name="$("$PYTHON" scripts/build_config.py app-name)"
app_id="$("$PYTHON" scripts/build_config.py app-id)"
target="dist/$("$PYTHON" scripts/build_config.py artifact-name linux "$version")"
frozen="dist/$app_name"
if [ ! -x "$frozen/$app_name" ]; then
  echo "Missing frozen application at $frozen/$app_name. Run scripts/freeze.py first." >&2
  exit 1
fi

mkdir -p build dist
temp="$(mktemp -d build/appimage.XXXXXX)"
trap 'rm -rf "$temp"' EXIT
runtime="${RUNTIME:-$temp/runtime}"
if [ ! -f "$runtime" ]; then
  curl -fsSL https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 -o "$runtime"
fi
echo "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46  $runtime" | sha256sum -c -

app="$temp/AppDir"
mkdir -p "$app"
cp -a "$frozen/." "$app/"
chmod 755 "$app/$app_name"
cp "src/ytdl_studio/resources/icon_256.png" "$app/$app_id.png"
ln -s "$app_id.png" "$app/.DirIcon"
chmod 644 "$app/$app_id.png"
"$PYTHON" scripts/build_config.py desktop-entry "$version" > "$app/$app_id.desktop"
chmod 644 "$app/$app_id.desktop"
cat > "$app/AppRun" <<APPRUN
#!/bin/sh
set -eu
APPDIR="\$(CDPATH= cd -- "\$(dirname -- "\$0")" && pwd)"
exec "\$APPDIR/$app_name" "\$@"
APPRUN
chmod 755 "$app/AppRun"

mksquashfs "$app" "$temp/data" -noappend -all-root -comp gzip -processors 4 -no-progress
cat "$runtime" "$temp/data" > "$temp/image"
chmod 755 "$temp/image"
mv "$temp/image" "$target"
echo "Built $target"
