#!/usr/bin/env bash
set -euo pipefail
test "$(uname -m)" = x86_64
version=$(python -c 'import tomllib;print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')
temp=$(mktemp -d build/appimage.XXXXXX)
trap 'python -c "import shutil, sys; shutil.rmtree(sys.argv[1])" "$temp"' EXIT
runtime=${RUNTIME:-$temp/runtime}
if [ ! -f "$runtime" ]; then
  curl -fsSL https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 -o "$runtime"
fi
echo "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46  $runtime" | sha256sum -c -
app=$temp/AppDir
cp -al dist/YTDLStudio "$app"
cp src/ytdl_studio/resources/icon_256.png "$app/ytdlstudio.png"
ln -s YTDLStudio "$app/AppRun"
cat > "$app/ytdlstudio.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=YTDL Studio
Exec=YTDLStudio
Icon=ytdlstudio
Categories=AudioVideo;Network;
Terminal=false
DESKTOP
target=dist/YTDLStudio-$version-linux-x86_64.AppImage
mksquashfs "$app" "$temp/data" -noappend -all-root -comp gzip -processors 4 -no-progress
cat "$runtime" "$temp/data" > "$target"
chmod +x "$target"
